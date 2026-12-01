"""Build ``vllm_t4.ipynb`` (HPC Topic 2, P8): a self-contained Kaggle notebook.

    backend/.venv/bin/python hpc/t2/notebooks/build_vllm_t4.py

The notebook carries ``bench.py``, ``kaggle_helpers.py`` and the synthetic prompt sets inside
itself (no Kaggle dataset to upload, no repository access, no real data). Rebuild it after
changing any of them.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
T2 = HERE.parent
OUT = HERE / "vllm_t4.ipynb"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(True)}


def writefile(name: str, path: Path) -> dict:
    return code(f"%%writefile {name}\n" + path.read_text(encoding="utf-8"))


INTRO = """
# BrandBridge · HPC Topic 2 · P8 — our own LLM inference with vLLM on Kaggle T4

**What this notebook does:** serves an open model (Qwen2.5) with **vLLM** on Kaggle's GPUs and
measures it with the same `bench.py` we use on the laptop, while logging the GPU
(`nvidia-smi` every second) and vLLM's own server-side metrics (`/metrics` every 5 s).

| Item | Experiment | What we learn |
|---|---|---|
| **A1** | Hugging Face `transformers`, one request at a time, + `torch.profiler` | the baseline without a serving engine |
| **A2** | vLLM, Qwen2.5-3B fp16, concurrency 1 → 32 | **continuous batching**: throughput vs latency |
| **A7** | guided JSON (`response_format: json_schema`) vs JSON asked for in the prompt | valid on the first try? |
| **A4** | the same with `--enable-prefix-caching` — **off by default: crashes on the T4** (below) | does a shared system prompt make TTFT faster? |
| **A5** | `--gpu-memory-utilization` 0.6 / 0.75 / 0.9 at concurrency 32 | KV-cache size → how many requests fit |
| **A3** | Qwen2.5-1.5B fp16 and 7B-AWQ (int4) | model size and quantization vs speed |
| TP2 | 3B across both T4s (`-tp 2`) — off by default | tensor parallelism on PCIe GPUs |

**Before you run:** Settings → Accelerator **GPU T4 x2**, Internet **on**. Then *Run all*.

**Switches (next cell):** run 3 (30 Nov) already measured A1, A2 (RAG prompts), A5 and A3, so
only the parts that failed there are on: **A2 chain prompts** and **A7** (about 30–40 minutes).
Switch everything on for a full run (about 1.5–2 hours).

*What went wrong in run 3:*
- **Chain prompts timed out.** Their JSON schemas use `maxLength` / `format`, which vLLM's default
  guided-decoding backend (xgrammar) cannot do, so vLLM handed them to *outlines*: ~90 s per
  request, past the 120 s timeout once queued. Now every server uses
  `--guided-decoding-backend guidance` (llguidance), which supports them.
- **Prefix caching crashed the engine** on its first request (`LLVM ERROR: Unsupported rounding
  mode for conversion` while compiling vLLM's Triton `prefix_prefill` kernel for the T4's
  compute capability 7.5). That is a limit of this GPU + vLLM 0.9.2, so A4 is off; A7, which
  shared its server, now gets its own.
- Every sweep now stops after a concurrency level where more than half the requests failed, so
  a broken setting costs one level, not hours.

**Safety:** the prompts are synthetic (invented products and brands, no creator data); no API
keys are needed; the server listens on 127.0.0.1 only. Keep the notebook **private**.

**At the end:** download `/kaggle/working/t2_run_<date>.zip` (Output tab) and put it in
`hpc/t2/kaggle_runs/` in the repository; `report.py` / the learning report pick it up from there.

*Pinned:* `vllm==0.9.2` — the T4 (compute capability 7.5) cannot run vLLM's newer V1 engine;
0.9.2 falls back to the V0 engine automatically. `--dtype half` because the T4 has no bfloat16.
vLLM ≤ 0.9.2 needs Python < 3.13 and Kaggle's image has 3.13, so vLLM gets **its own Python 3.12
environment** (made with `uv` in `/tmp`, outside the Output folder). The notebook itself, `bench.py`
and the Hugging Face baseline keep using Kaggle's Python and torch.
"""

CONFIG = """
import datetime
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

RUN_DATE = datetime.datetime.now(datetime.UTC).strftime("%Y%m%d_%H%M")
WORK = Path("/kaggle/working") if Path("/kaggle/working").exists() else Path.cwd()
RUN_DIR = WORK / f"t2_run_{RUN_DATE}"
RUN_DIR.mkdir(parents=True, exist_ok=True)

VLLM_VERSION = "0.9.2"
TRANSFORMERS_PIN = "transformers>=4.53.2,<4.54"  # see the install cell
MODEL_3B = "Qwen/Qwen2.5-3B-Instruct"
MODEL_1P5B = "Qwen/Qwen2.5-1.5B-Instruct"
MODEL_7B_AWQ = "Qwen/Qwen2.5-7B-Instruct-AWQ"

CONCURRENCY = "1,4,8,16,32"   # A2 / A4 sweep
N_PER_LEVEL = 48              # requests per concurrency level (lower = faster run)
GUIDED_BACKEND = "guidance"   # llguidance: does maxLength / format (see the top of the notebook)
STOP_ERROR_RATE = 0.5         # a sweep stops after a level with more than half failed
RUN = {                       # switch experiments on / off (True everywhere = the full run)
    "A1_hf_baseline": False,  # done in runs 2 and 3 (15.4 / 15.0 tok/s)
    "A2_rag": False,          # done in run 3
    "A2_chain": True,         # failed in run 3 (outlines fallback): re-run
    "A7_guided_json": True,   # not reached in run 3: run
    "A4_prefix_cache": False, # crashes on the T4 (vLLM 0.9.2's Triton kernel, run 3)
    "A5_kv_memory": False,    # done in run 3
    "A3_models": False,       # done in run 3
    "TP2_two_gpus": False,    # stretch goal
}
PORT = 8000
BASE_URL = f"http://127.0.0.1:{PORT}/v1"
print("results go to", RUN_DIR)
"""

ENV_CHECK = """
!nvidia-smi
!nvidia-smi --query-gpu=index,name,compute_cap,memory.total,driver_version --format=csv
print(sys.version)
"""

INSTALL = """
# vLLM 0.9.2 supports Python < 3.13; Kaggle's kernel is 3.13. So the vLLM server gets its own
# Python 3.12 environment: uv downloads a standalone Python 3.12 and installs vLLM with the
# torch it was built for (a few minutes, a few GB, in /tmp so it is not part of the Output).
!pip install -q uv httpx
!uv venv --python 3.12 /tmp/vllm-env
# transformers is pinned: vLLM 0.9.2 was built against 4.53, and 4.54+ registers "aimv2"
# itself, so vLLM's server crashed on import ("'aimv2' is already used", run of 29 Nov).
!uv pip install --python /tmp/vllm-env/bin/python "vllm=={VLLM_VERSION}" "{TRANSFORMERS_PIN}"
VLLM_PY = "/tmp/vllm-env/bin/python"
# Import the SERVER module (not just vllm): a broken environment stops the run here, in
# minute 2, with the error, instead of every experiment failing later. (!commands don't stop a
# cell on failure; subprocess.run(check=True) does.)
# llguidance is the guided-decoding backend we use (GUIDED_BACKEND), so it is checked too.
subprocess.run([VLLM_PY, "-c", "import sys, torch, transformers, vllm, llguidance, "
                "vllm.entrypoints.openai.api_server; print('vllm', vllm.__version__, "
                "'| transformers', transformers.__version__, '| torch', torch.__version__, "
                "'| python', sys.version.split()[0], '| cuda ok', torch.cuda.is_available())"],
               check=True)
"""

VERSIONS = """
import importlib.metadata as md

from huggingface_hub import model_info

installed = {d.metadata["Name"].lower() for d in md.distributions()}
kernel = {p: md.version(p) for p in ("torch", "transformers", "httpx") if p in installed}
probe = ("import importlib.metadata as m, json, sys; print(json.dumps({'python': sys.version.split()[0], "
         "**{p: m.version(p) for p in ('vllm', 'torch', 'transformers', 'xformers', "
         "'llguidance')}}))")
server = json.loads(subprocess.run([VLLM_PY, "-c", probe], capture_output=True, text=True,
                                   check=True).stdout)
versions = {"kernel (bench, A1)": kernel, "vllm-env (server)": server}
gpus = subprocess.run(["nvidia-smi", "--query-gpu=index,name,compute_cap,memory.total,driver_version",
                       "--format=csv,noheader"], capture_output=True, text=True).stdout.strip().splitlines()
revisions = {}
for model in (MODEL_3B, MODEL_1P5B, MODEL_7B_AWQ):
    try:
        revisions[model] = model_info(model).sha
    except Exception as exc:  # offline or gated: record why
        revisions[model] = f"unknown ({type(exc).__name__})"
env = {"run_date": RUN_DATE, "python": sys.version, "platform": platform.platform(),
       "packages": versions, "gpus": gpus, "model_revisions": revisions}
(RUN_DIR / "environment.json").write_text(json.dumps(env, indent=2))
print(json.dumps(env, indent=2))
"""

PROMPTS = """
# The synthetic prompt sets (made by hpc/t2/make_prompts.py from the app's real prompt
# builders; invented products and brands only).
PROMPT_FILES = json.loads(__PROMPTS__)  # JSON text: true/false/null stay JSON
Path("prompts").mkdir(exist_ok=True)
for name, rows in PROMPT_FILES.items():
    Path("prompts", name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\\n" for r in rows))
    print(name, len(rows), "requests")
"""

SETUP = """
import importlib
import urllib.request as urllib_request

import kaggle_helpers as kh

importlib.reload(kh)

gpu_log = kh.GpuLogger(RUN_DIR / "nvidia_smi.csv").start()
EXPERIMENTS = RUN_DIR / "experiments.jsonl"
SUMMARY_METRICS = {
    "ttft_s": "vllm:time_to_first_token_seconds", "tpot_s": "vllm:time_per_output_token_seconds",
    "e2e_s": "vllm:e2e_request_latency_seconds", "queue_s": "vllm:request_queue_time_seconds",
    "prefill_s": "vllm:request_prefill_time_seconds", "decode_s": "vllm:request_decode_time_seconds",
}


def run_bench(prompt_file, item, setting, concurrency=CONCURRENCY, n=N_PER_LEVEL):
    cmd = [sys.executable, "bench.py", "--file", f"prompts/{prompt_file}", "--base-url", BASE_URL,
           "--model", "local", "--concurrency", str(concurrency), "--n", str(n), "--warmup", "2",
           "--item", item, "--setting", setting, "--results", str(RUN_DIR / "results.csv"),
           "--runs-dir", str(RUN_DIR / "bench_runs"), "--stop-error-rate", str(STOP_ERROR_RATE)]
    print(f"\\n== {item} · {setting} · {prompt_file}")
    subprocess.run(cmd, check=True)


def experiment(name, model, runs, **server):
    \"\"\"Start a vLLM server, run ``runs(scraper)``, record server facts and metrics, stop.\"\"\"
    cmd = kh.vllm_cmd(model, python=VLLM_PY, port=PORT, guided_backend=GUIDED_BACKEND, **server)
    log = RUN_DIR / "server_logs" / f"{name}.log"
    srv = kh.Server(cmd, log, f"http://127.0.0.1:{PORT}/health")
    scraper = kh.MetricsScraper(f"http://127.0.0.1:{PORT}/metrics", RUN_DIR / "vllm_metrics.jsonl")
    record = {"name": name, "model": model, "cmd": cmd, "started": time.time()}
    try:
        print(f"starting {name}: {' '.join(cmd)}")
        srv.start()
        record["ready_s"] = srv.ready_s
        record.update(kh.kv_cache_facts(srv.log_text()))
        print(f"ready in {srv.ready_s} s · KV cache: {kh.kv_cache_facts(srv.log_text())}")
        scraper.phase = name
        scraper.start()
        runs(scraper)
        scraper.scrape_once()
        with urllib_request.urlopen(f"http://127.0.0.1:{PORT}/metrics") as r:
            lines = [x for x in r.read().decode().splitlines() if x.startswith("vllm:")]
        metrics = kh.parse_metrics(lines)
        record["server_means"] = {k: kh.histogram_mean(metrics, v) for k, v in SUMMARY_METRICS.items()}
        record["preemptions"] = kh.metric_value(metrics, "vllm:num_preemptions_total")
        record["prefix_cache_hit_rate"] = kh.metric_value(metrics, "vllm:gpu_prefix_cache_hit_rate")
        record["prefix_cache_hits"] = kh.metric_value(metrics, "vllm:prefix_cache_hits_total")
        record["prefix_cache_queries"] = kh.metric_value(metrics, "vllm:prefix_cache_queries_total")
        record["ok"] = True
    except Exception as exc:
        record["ok"], record["error"] = False, f"{type(exc).__name__}: {exc}"[:2000]
        print("FAILED:", record["error"])
    finally:
        scraper.stop()
        srv.stop()
        record["finished"] = time.time()
        with EXPERIMENTS.open("a") as handle:
            handle.write(json.dumps(record) + "\\n")
    print(json.dumps({k: v for k, v in record.items() if k != "cmd"}, indent=1, default=str)[:1500])
    return record
"""

A1 = """
# A1 · Hugging Face transformers, batch 1, serial — in its own process, so the GPU memory is
# fully released before vLLM starts.
if RUN["A1_hf_baseline"]:
    script = f'''
import json, kaggle_helpers as kh
rows = [json.loads(l) for l in open("prompts/rag_prompts.jsonl")][:8]
s = kh.hf_baseline("{MODEL_3B}", rows, __import__("pathlib").Path("{RUN_DIR}"), max_new_tokens=128)
print(json.dumps({{k: v for k, v in s.items() if k != "samples"}}, indent=1))
'''
    subprocess.run([sys.executable, "-c", script], check=True)
    import bench
    a1 = json.loads((RUN_DIR / "a1_hf_baseline.json").read_text())
    ok = a1["samples"]
    row = {"item": "A1", "setting": "hf-transformers-fp16-bs1", "target": "hf", "concurrency": 1,
           "n": len(ok), "ok": len(ok), "errors": 0,
           "p50": round(bench.percentile([s["e2e_ms"] for s in ok], 50), 1),
           "p95": round(bench.percentile([s["e2e_ms"] for s in ok], 95), 1),
           "p99": round(bench.percentile([s["e2e_ms"] for s in ok], 99), 1),
           "ttft_p50": round(bench.percentile([s["ttft_ms"] for s in ok], 50), 1),
           "ttft_p95": round(bench.percentile([s["ttft_ms"] for s in ok], 95), 1),
           "tpot_ms": round(bench.percentile([s["tpot_ms"] for s in ok], 50), 2),
           "tok_s": round(a1["tok_s"], 1),
           "req_s": round(len(ok) / (sum(s["e2e_ms"] for s in ok) / 1000), 2),
           "git_sha": "kaggle",
           "timestamp": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")}
    bench.append_row(RUN_DIR / "results.csv", row)
    print(row)
    print("Chrome trace:", RUN_DIR / "a1_hf_torch_profiler_trace.json",
          "(open in https://ui.perfetto.dev — runs in your browser)")
"""

A2 = """
# A2 · continuous batching: the same 3B model, concurrency 1 → 32, prefix caching off.
# The chain prompts use guided JSON (response_format json_schema) through GUIDED_BACKEND.
def a2_runs(scraper):
    if RUN["A2_rag"]:
        run_bench("rag_prompts.jsonl", "A2", "3b-fp16")
    if RUN["A2_chain"]:
        run_bench("chain_prompts.jsonl", "A2", f"3b-fp16-chain-{GUIDED_BACKEND}")

if RUN["A2_rag"] or RUN["A2_chain"]:
    experiment("A2_3b_fp16", MODEL_3B, a2_runs)
"""

A7 = """
# A7 · guided JSON vs JSON asked for in the prompt: every prompt once each way, one at a time.
def guided_vs_free(scraper):
    rows = [json.loads(line) for f in ("rag_prompts.jsonl", "chain_prompts.jsonl")
            for line in open(f"prompts/{f}")]
    out = []
    for row in rows:
        schema = row["response_format"]["json_schema"]["schema"]
        guided = {k: v for k, v in row.items() if k != "item"} | {"model": "local"}
        free = kh.free_json_body(row) | {"model": "local"}
        for mode, body in (("guided", guided), ("free", free)):
            reply = kh.chat(BASE_URL, body)
            out.append({"item": row["item"], "mode": mode, **kh.json_check(reply["text"], schema),
                        "latency_ms": reply["latency_ms"], "finish_reason": reply.get("finish_reason"),
                        "tokens_out": reply["usage"].get("completion_tokens")})
    (RUN_DIR / "a7_guided_json.jsonl").write_text("".join(json.dumps(r) + "\\n" for r in out))
    summary = {}
    for mode in ("guided", "free"):
        part = [r for r in out if r["mode"] == mode]
        summary[mode] = {"n": len(part), "valid_first_try": sum(r["valid"] for r in part) / len(part),
                         "parses": sum(r["parses"] for r in part) / len(part),
                         "mean_latency_ms": sum(r["latency_ms"] for r in part) / len(part)}
    (RUN_DIR / "a7_summary.json").write_text(json.dumps(summary, indent=2))
    print("A7:", json.dumps(summary, indent=1))

if RUN["A7_guided_json"]:
    experiment("A7_3b_fp16_guided", MODEL_3B, guided_vs_free)
"""

A4 = """
# A4 · prefix caching on (the RAG and chain prompts share long system prompts). Off by default:
# on the T4 the engine died on the first request in run 3 (Triton prefix_prefill kernel).
def a4_runs(scraper):
    run_bench("rag_prompts.jsonl", "A4", "3b-fp16-prefix-cache")
    run_bench("chain_prompts.jsonl", "A4", f"3b-fp16-prefix-cache-chain-{GUIDED_BACKEND}")

if RUN["A4_prefix_cache"]:
    experiment("A4_3b_fp16_prefix", MODEL_3B, a4_runs, prefix_caching=True)
"""

A5 = """
# A5 · KV-cache memory: less memory for the KV cache = fewer blocks = fewer requests at once.
# (0.90 is the A2 run.) Compare gpu_blocks, max_concurrency_estimate, preemptions and p95.
if RUN["A5_kv_memory"]:
    for util in (0.60, 0.75):
        experiment(f"A5_3b_mem{int(util * 100)}", MODEL_3B,
                   lambda s, util=util: run_bench("rag_prompts.jsonl", "A5", f"3b-fp16-mem{util}",
                                              concurrency="32", n=96),
                   gpu_memory_utilization=util)
"""

A3 = """
# A3 · smaller model (1.5B fp16) and bigger-but-quantized model (7B AWQ int4).
if RUN["A3_models"]:
    experiment("A3_1p5b_fp16", MODEL_1P5B,
               lambda s: run_bench("rag_prompts.jsonl", "A3", "1.5b-fp16", concurrency="1,8,32"))
    experiment("A3_7b_awq", MODEL_7B_AWQ,
               lambda s: run_bench("rag_prompts.jsonl", "A3", "7b-awq", concurrency="1,8,32"),
               quantization="awq")
"""

TP2 = """
# TP2 (stretch) · the 3B model split across both T4s. They talk over PCIe (no NVLink), so the
# all-reduce after every layer costs time: expect little or no gain for a model that fits one GPU.
if RUN["TP2_two_gpus"]:
    experiment("TP2_3b_fp16", MODEL_3B,
               lambda s: run_bench("rag_prompts.jsonl", "TP2", "3b-fp16-tp2", concurrency="1,8,32"),
               tensor_parallel=2)
"""

SUMMARY = """
import shutil

import pandas as pd

gpu_log.stop()
results = pd.read_csv(RUN_DIR / "results.csv")
display(results[["item", "setting", "concurrency", "n", "errors", "p50", "p95", "ttft_p50",
                 "tpot_ms", "tok_s", "req_s"]])
for line in (RUN_DIR / "experiments.jsonl").read_text().splitlines():
    r = json.loads(line)
    print(r["name"], "ok" if r.get("ok") else "FAILED", "· ready", r.get("ready_s"), "s · blocks",
          r.get("gpu_blocks"), "· max conc", r.get("max_concurrency_estimate"),
          "· preemptions", r.get("preemptions"))
archive = shutil.make_archive(str(RUN_DIR), "zip", RUN_DIR)
print("download this file from the Output tab:", archive)
"""


def build() -> Path:
    prompts = {name: [json.loads(line) for line in
                      (T2 / "prompts" / name).read_text(encoding="utf-8").splitlines() if line]
               for name in ("rag_prompts.jsonl", "chain_prompts.jsonl")}
    cells = [
        md(INTRO), md("## 1 · Settings"), code(CONFIG),
        md("## 2 · GPU check and install"), code(ENV_CHECK), code(INSTALL), code(VERSIONS),
        md("## 3 · Our tools: `bench.py` (P6), the helpers, the synthetic prompts"),
        writefile("bench.py", T2 / "bench.py"),
        writefile("kaggle_helpers.py", HERE / "kaggle_helpers.py"),
        code(PROMPTS.replace("__PROMPTS__", repr(json.dumps(prompts, ensure_ascii=False)))),
        md("## 4 · Loggers and the experiment runner\n\n`nvidia-smi` every second → "
           "`nvidia_smi.csv`; `/metrics` every 5 s → `vllm_metrics.jsonl`; one line per "
           "experiment → `experiments.jsonl`; `bench.py` rows → `results.csv`."),
        code(SETUP),
        md("## 5 · A1 — Hugging Face baseline (no serving engine)"), code(A1),
        md("## 6 · A2 — continuous batching"), code(A2),
        md("## 7 · A7 — guided JSON vs JSON in the prompt"), code(A7),
        md("## 7b · A4 — prefix caching (off: crashes on the T4)"), code(A4),
        md("## 8 · A5 — KV-cache memory"), code(A5),
        md("## 9 · A3 — model size and quantization"), code(A3),
        md("## 10 · TP2 — two GPUs (stretch)"), code(TP2),
        md("## 11 · Summary and download"), code(SUMMARY),
    ]
    notebook = {"cells": cells, "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
        "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True,
                   "isGpuEnabled": True}},
        "nbformat": 4, "nbformat_minor": 5}
    OUT.write_text(json.dumps(notebook, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"{path.relative_to(T2.parent.parent)}: {path.stat().st_size // 1024} KB")
