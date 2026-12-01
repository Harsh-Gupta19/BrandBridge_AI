"""Helpers for the Kaggle vLLM notebook (HPC Topic 2, P8). Standard library only (plus torch /
transformers inside ``hf_baseline``), so they run on Kaggle and are tested on a laptop.

The notebook ``vllm_t4.ipynb`` writes this file next to ``bench.py`` and imports it.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# ---- servers --------------------------------------------------------------------------------


def wait_http(url: str, timeout: float, server: subprocess.Popen | None = None) -> bool:
    """Poll ``url`` until it answers 200 (or ``timeout`` seconds pass, or the server dies)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if server is not None and server.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            pass
        time.sleep(2)
    return False


class Server:
    """A model server in its own process group, its output in a log file."""

    def __init__(self, cmd: list[str], log_path: Path, health_url: str,
                 env: dict[str, str] | None = None) -> None:
        self.cmd, self.log_path, self.health_url = cmd, Path(log_path), health_url
        self.env = {**os.environ, **(env or {})}
        self.process: subprocess.Popen | None = None
        self.ready_s: float | None = None

    def start(self, timeout: float = 1200) -> Server:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = self.log_path.open("w")
        started = time.time()
        self.process = subprocess.Popen(self.cmd, stdout=log, stderr=subprocess.STDOUT,
                                        env=self.env, start_new_session=True)
        if not wait_http(self.health_url, timeout, self.process):
            tail = self.log_tail(40)
            self.stop()
            raise RuntimeError(f"server did not become ready; last log lines:\n{tail}")
        self.ready_s = round(time.time() - started, 1)
        return self

    def log_text(self) -> str:
        return self.log_path.read_text(errors="replace") if self.log_path.exists() else ""

    def log_tail(self, lines: int = 20) -> str:
        return "\n".join(self.log_text().splitlines()[-lines:])

    def stop(self, timeout: float = 60) -> None:
        if self.process is None or self.process.poll() is not None:
            return
        os.killpg(self.process.pid, signal.SIGINT)  # vLLM shuts down cleanly on SIGINT
        try:
            self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(10)

    def __enter__(self) -> Server:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


def vllm_cmd(model: str, *, python: str = "python", port: int = 8000, served_name: str = "local",
             dtype: str = "half",
             max_model_len: int = 4096, gpu_memory_utilization: float = 0.90,
             prefix_caching: bool = False, quantization: str | None = None,
             tensor_parallel: int = 1, enforce_eager: bool = False,
             guided_backend: str | None = None,
             extra: list[str] | None = None) -> list[str]:
    """The vLLM OpenAI-compatible server command for one experiment. ``python`` is the
    interpreter that has vLLM (on Kaggle: a separate Python 3.12 environment)."""
    cmd = [python, "-m", "vllm.entrypoints.openai.api_server", "--model", model,
           "--served-model-name", served_name, "--host", "127.0.0.1", "--port", str(port),
           "--dtype", dtype, "--max-model-len", str(max_model_len),
           "--gpu-memory-utilization", str(gpu_memory_utilization)]
    if prefix_caching:  # off by default on the V0 engine the T4 uses
        cmd.append("--enable-prefix-caching")
    if quantization:
        cmd += ["--quantization", quantization]
    if tensor_parallel > 1:
        # T4s have no NVLink / P2P: vLLM's custom all-reduce is not usable on them
        cmd += ["--tensor-parallel-size", str(tensor_parallel), "--disable-custom-all-reduce"]
    if enforce_eager:
        cmd.append("--enforce-eager")
    if guided_backend:
        # "auto" hands any schema xgrammar cannot do (maxLength, format, …) to outlines, which
        # took ~90 s per request on the T4 (run of 30 Nov); llguidance ("guidance") does them.
        cmd += ["--guided-decoding-backend", guided_backend]
    return cmd + list(extra or [])


KV_BLOCKS = re.compile(r"#\s*(?:GPU|cuda) blocks:\s*(\d+)", re.IGNORECASE)
MAX_CONCURRENCY = re.compile(r"Maximum concurrency for [\d,]+ tokens per request:\s*([\d.]+)x")


def kv_cache_facts(log_text: str) -> dict[str, float | None]:
    """KV-cache blocks and vLLM's own "maximum concurrency" estimate from the server log."""
    blocks = KV_BLOCKS.findall(log_text)
    conc = MAX_CONCURRENCY.findall(log_text)
    return {"gpu_blocks": int(blocks[-1]) if blocks else None,
            "max_concurrency_estimate": float(conc[-1]) if conc else None}


# ---- background loggers -------------------------------------------------------------------------


class GpuLogger:
    """``nvidia-smi`` once a second into a CSV (utilisation, memory, power per GPU)."""

    QUERY = "timestamp,index,utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu"

    def __init__(self, path: Path, interval_s: int = 1) -> None:
        self.path, self.interval_s = Path(path), interval_s
        self.process: subprocess.Popen | None = None

    def start(self) -> GpuLogger:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a")
        self.process = subprocess.Popen(
            ["nvidia-smi", f"--query-gpu={self.QUERY}", "--format=csv",
             "-l", str(self.interval_s)], stdout=handle, stderr=subprocess.DEVNULL)
        return self

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(10)


class MetricsScraper(threading.Thread):
    """Reads the server's Prometheus ``/metrics`` every ``interval_s`` seconds and appends every
    ``vllm:`` line (TTFT, TPOT, e2e, queue, prefill, decode histograms; KV-cache usage;
    running / waiting; prefix-cache hits; preemptions) to a JSONL file, tagged with ``phase``."""

    def __init__(self, url: str, path: Path, interval_s: float = 5) -> None:
        super().__init__(daemon=True)
        self.url, self.path, self.interval_s = url, Path(path), interval_s
        self.phase = "idle"
        self._stop = threading.Event()

    def scrape_once(self) -> int:
        try:
            with urllib.request.urlopen(self.url, timeout=5) as response:
                text = response.read().decode()
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            return 0
        lines = [line for line in text.splitlines() if line.startswith("vllm:")]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as handle:
            handle.write(json.dumps({"t": time.time(), "phase": self.phase,
                                     "lines": lines}) + "\n")
        return len(lines)

    def run(self) -> None:
        while not self._stop.is_set():
            self.scrape_once()
            self._stop.wait(self.interval_s)

    def stop(self) -> None:
        self._stop.set()


def parse_metrics(lines: list[str]) -> dict[str, float]:
    """``name{labels} value`` lines → {name{labels}: value} (Prometheus text format)."""
    out: dict[str, float] = {}
    for line in lines:
        key, _, value = line.rpartition(" ")
        try:
            out[key] = float(value)
        except ValueError:
            continue
    return out


def histogram_mean(metrics: dict[str, float], name: str) -> float | None:
    """Mean of a Prometheus histogram (``_sum`` ÷ ``_count``, all label sets added)."""
    total = sum(v for k, v in metrics.items() if k.split("{")[0] == f"{name}_sum")
    count = sum(v for k, v in metrics.items() if k.split("{")[0] == f"{name}_count")
    return total / count if count else None


def metric_value(metrics: dict[str, float], name: str) -> float | None:
    values = [v for k, v in metrics.items() if k.split("{")[0] == name]
    return sum(values) if values else None


# ---- requests and JSON validity -----------------------------------------------------------------


def chat(base_url: str, body: dict[str, Any], timeout: float = 300) -> dict[str, Any]:
    """One non-streamed chat completion: text (content or tool arguments), latency, usage."""
    data = json.dumps(body).encode()
    request = urllib.request.Request(f"{base_url.rstrip('/')}/chat/completions", data=data,
                                     headers={"Content-Type": "application/json"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            reply = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "latency_ms": (time.perf_counter() - started)
                * 1000, "text": "", "usage": {}}
    message = reply["choices"][0]["message"]
    text = message.get("content") or ""
    if not text and message.get("tool_calls"):
        text = message["tool_calls"][0]["function"]["arguments"]
    return {"ok": True, "status": 200, "latency_ms": (time.perf_counter() - started) * 1000,
            "text": text, "usage": reply.get("usage") or {},
            "finish_reason": reply["choices"][0].get("finish_reason")}


def json_check(text: str, schema: dict[str, Any]) -> dict[str, bool]:
    """Is the reply JSON (``parses``) and does it have every required top-level key of the schema
    (``valid``)? A light check: enough to count "valid on the first try" (A7)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):  # a model that wraps JSON in a code fence
        cleaned = cleaned.strip("`").removeprefix("json").strip()
    try:
        parsed = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        return {"parses": False, "valid": False}
    required = schema.get("required") or []
    valid = isinstance(parsed, dict) and all(key in parsed for key in required)
    return {"parses": True, "valid": valid}


def free_json_body(body: dict[str, Any]) -> dict[str, Any]:
    """The same request without guided decoding: the schema goes into the prompt instead."""
    schema = body["response_format"]["json_schema"]["schema"]
    messages = [dict(m) for m in body["messages"]]
    messages[0]["content"] += ("\n\nReply with only a JSON object matching this JSON schema:\n"
                               + json.dumps(schema))
    return {k: v for k, v in body.items() if k not in ("response_format", "item")} | {
        "messages": messages}


# ---- A1: Hugging Face transformers baseline -------------------------------------------------


def hf_baseline(model_id: str, prompts: list[dict[str, Any]], out_dir: Path, *,
                max_new_tokens: int = 128, device: str = "cuda:0",
                profile_tokens: int = 32) -> dict[str, Any]:
    """Serial, batch-1 generation with ``transformers`` (fp16): TTFT, TPOT, tokens/s and peak
    VRAM per prompt, plus one ``torch.profiler`` trace (CPU + CUDA) exported for Chrome
    (chrome://tracing or https://ui.perfetto.dev, which runs in the browser)."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(model_id, torch_dtype=torch.float16).to(device)
    model.eval()
    torch.cuda.reset_peak_memory_stats(device)

    def encode(row: dict[str, Any]):
        text = tokenizer.apply_chat_template(row["messages"], tokenize=False,
                                             add_generation_prompt=True)
        return tokenizer(text, return_tensors="pt").to(device)

    samples = []
    for row in prompts:
        inputs = encode(row)
        streamer = TextIteratorStreamer(tokenizer, skip_prompt=True, skip_special_tokens=True)
        result: dict[str, Any] = {}

        def run(inputs=inputs, streamer=streamer, result=result, model=model) -> None:
            with torch.inference_mode():
                result["ids"] = model.generate(**inputs, max_new_tokens=max_new_tokens,
                                               do_sample=False, streamer=streamer)

        started = time.perf_counter()
        worker = threading.Thread(target=run)
        worker.start()
        first = None
        for piece in streamer:
            if first is None and piece:
                first = time.perf_counter()
        worker.join()
        torch.cuda.synchronize(device)
        e2e = time.perf_counter() - started
        new_tokens = int(result["ids"].shape[-1] - inputs["input_ids"].shape[-1])
        ttft = (first - started) if first else e2e
        samples.append({"tokens_in": int(inputs["input_ids"].shape[-1]),
                        "tokens_out": new_tokens, "ttft_ms": ttft * 1000, "e2e_ms": e2e * 1000,
                        "tpot_ms": (e2e - ttft) / max(1, new_tokens - 1) * 1000})

    from torch.profiler import ProfilerActivity, profile
    inputs = encode(prompts[0])
    with profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA]) as prof:
        with torch.inference_mode():
            model.generate(**inputs, max_new_tokens=profile_tokens, do_sample=False)
    prof.export_chrome_trace(str(out_dir / "a1_hf_torch_profiler_trace.json"))
    for key in ("device_time_total", "cuda_time_total", "cpu_time_total"):
        try:
            table = prof.key_averages().table(sort_by=key, row_limit=25)
            break
        except (AttributeError, KeyError, ValueError):
            continue
    (out_dir / "a1_hf_torch_profiler_top.txt").write_text(table)

    summary = {"model": model_id, "device": device, "samples": samples,
               "peak_vram_mb": torch.cuda.max_memory_allocated(device) / 2**20,
               "tok_s": sum(s["tokens_out"] for s in samples)
               / (sum(s["e2e_ms"] for s in samples) / 1000)}
    (out_dir / "a1_hf_baseline.json").write_text(json.dumps(summary, indent=2))
    del model
    torch.cuda.empty_cache()
    return summary
