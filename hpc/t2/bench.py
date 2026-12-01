"""Load / replay client (HPC Topic 2, P6): send a .jsonl of requests at several concurrency
levels and record what the *client* sees.

Two targets:

- ``--target openai``: an OpenAI-compatible ``/v1/chat/completions`` (the mock LLM, vLLM on
  Kaggle, Groq). Each line is a chat body (``messages``, ``response_format``, ``max_tokens``…);
  requests are **streamed**, so we get ``ttft_ms`` (first content or tool-call chunk) and
  ``e2e_ms``, and the tokens from the final usage chunk.
- ``--target api``: our local FastAPI. Each line is ``{"method", "path", "json"}``. Replies are
  not streamed, so only ``e2e_ms``; the ``X-Step-Trace-Id`` header is kept, which joins the
  client's timing to the server's step trace (``report.py``).

Per concurrency level, one row is appended to ``hpc/results.csv``:
``item, setting, target, concurrency, n, ok, errors, p50, p95, p99, ttft_p50, ttft_p95, tpot_ms,
tok_s, req_s, git_sha, timestamp`` (milliseconds; ``tok_s`` = output tokens per second over the
level's wall time). Every single request is also written to ``hpc/t2/bench_runs/*.jsonl``.

Safety: only loopback URLs unless ``--allow-remote`` (Kaggle tunnel, Groq with dev data). Keys
come from environment variables (``BENCH_API_KEY`` for OpenAI-compatible, ``BENCH_TOKEN`` for
the API's bearer token) and are never printed or written.

    backend/.venv/bin/python hpc/t2/bench.py --file hpc/t2/prompts/rag_prompts.jsonl \\
        --base-url http://127.0.0.1:8001/v1 --item A0 --setting mock-300ms \\
        --concurrency 1,4,8,16 --n 40
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import ipaddress
import json
import os
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "hpc" / "results.csv"
RUNS = ROOT / "hpc" / "t2" / "bench_runs"
FIELDS = ["item", "setting", "target", "concurrency", "n", "ok", "errors", "p50", "p95", "p99",
          "ttft_p50", "ttft_p95", "tpot_ms", "tok_s", "req_s", "git_sha", "timestamp"]
TRACE_HEADER = "x-step-trace-id"


@dataclass
class Sample:
    index: int
    concurrency: int
    ok: bool
    status: int | None
    error: str | None
    started_ms: float
    e2e_ms: float
    ttft_ms: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    trace_id: str | None = None

    @property
    def tpot_ms(self) -> float | None:
        if self.ttft_ms is None or not self.tokens_out or self.tokens_out < 2:
            return None
        return (self.e2e_ms - self.ttft_ms) / (self.tokens_out - 1)


def percentile(values: list[float], q: float) -> float | None:
    """Linear interpolation between the closest ranks (like numpy's default)."""
    data = sorted(v for v in values if v is not None)
    if not data:
        return None
    pos = (len(data) - 1) * q / 100
    low = int(pos)
    high = min(low + 1, len(data) - 1)
    return data[low] + (data[high] - data[low]) * (pos - low)


def check_url(url: str, allow_remote: bool) -> None:
    host = urlparse(url).hostname or ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback and not allow_remote:
        raise SystemExit(f"Refusing a non-loopback URL ({host}); pass --allow-remote on purpose.")


def git_sha() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True,
                             capture_output=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                               cwd=ROOT, text=True, capture_output=True).stdout.strip()
        return f"{sha}-dirty" if dirty else sha
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def load(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    if not rows:
        raise SystemExit(f"{path} has no requests")
    return rows


# ---- one request ------------------------------------------------------------------------------


async def openai_request(client: httpx.AsyncClient, url: str, row: dict[str, Any], model: str,
                         index: int, concurrency: int, t0: float) -> Sample:
    body = {k: v for k, v in row.items() if k != "item"}
    body.update({"model": model, "stream": True, "stream_options": {"include_usage": True}})
    started = time.perf_counter()
    ttft = None
    usage: dict[str, Any] = {}
    try:
        async with client.stream("POST", url, json=body) as response:
            if response.status_code >= 400:
                await response.aread()
                return Sample(index, concurrency, False, response.status_code,
                              f"http_{response.status_code}", (started - t0) * 1000,
                              (time.perf_counter() - started) * 1000)
            async for line in response.aiter_lines():
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                chunk = json.loads(line[6:])
                if chunk.get("usage"):
                    usage = chunk["usage"]
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if ttft is None and (delta.get("content") or delta.get("tool_calls")):
                        ttft = (time.perf_counter() - started) * 1000
        return Sample(index, concurrency, True, response.status_code, None,
                      (started - t0) * 1000, (time.perf_counter() - started) * 1000, ttft,
                      usage.get("prompt_tokens"), usage.get("completion_tokens"))
    except httpx.HTTPError as exc:
        return Sample(index, concurrency, False, None, type(exc).__name__,
                      (started - t0) * 1000, (time.perf_counter() - started) * 1000)


async def api_request(client: httpx.AsyncClient, base: str, row: dict[str, Any], index: int,
                      concurrency: int, t0: float) -> Sample:
    started = time.perf_counter()
    try:
        response = await client.request(row.get("method", "POST"), base + row["path"],
                                        json=row.get("json"))
        e2e = (time.perf_counter() - started) * 1000
        ok = response.status_code < 400
        return Sample(index, concurrency, ok, response.status_code,
                      None if ok else f"http_{response.status_code}", (started - t0) * 1000,
                      e2e, trace_id=response.headers.get(TRACE_HEADER))
    except httpx.HTTPError as exc:
        return Sample(index, concurrency, False, None, type(exc).__name__,
                      (started - t0) * 1000, (time.perf_counter() - started) * 1000)


# ---- one concurrency level ----------------------------------------------------------------------


async def run_level(args: argparse.Namespace, rows: list[dict[str, Any]],
                    concurrency: int) -> tuple[list[Sample], float]:
    headers = {}
    if args.target == "openai" and os.environ.get("BENCH_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['BENCH_API_KEY']}"
    if args.target == "api" and os.environ.get(args.token_env):
        headers["Authorization"] = f"Bearer {os.environ[args.token_env]}"
    headers.update(dict(h.split(":", 1) for h in args.header or []))
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    timeout = httpx.Timeout(args.timeout)
    gate = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(headers=headers, limits=limits, timeout=timeout) as client:
        async def one(i: int, t0: float) -> Sample:
            row = rows[i % len(rows)]
            async with gate:
                if args.target == "openai":
                    return await openai_request(client, args.base_url.rstrip("/")
                                                + "/chat/completions", row, args.model, i,
                                                concurrency, t0)
                return await api_request(client, args.base_url.rstrip("/"), row, i,
                                         concurrency, t0)

        for i in range(args.warmup):  # not measured: connections, caches, cold imports
            await one(i, time.perf_counter())
        t0 = time.perf_counter()
        samples = await asyncio.gather(*(one(i, t0) for i in range(args.n)))
        return list(samples), time.perf_counter() - t0


def summarise(args: argparse.Namespace, samples: list[Sample], wall_s: float,
              concurrency: int, sha: str) -> dict[str, Any]:
    ok = [s for s in samples if s.ok]
    e2e = [s.e2e_ms for s in ok]
    ttft = [s.ttft_ms for s in ok if s.ttft_ms is not None]
    tpot = [s.tpot_ms for s in ok if s.tpot_ms is not None]
    tokens = sum(s.tokens_out or 0 for s in ok)

    def r(value: float | None, digits: int = 1) -> float | str:
        return "" if value is None else round(value, digits)

    return {"item": args.item, "setting": args.setting, "target": args.target,
            "concurrency": concurrency, "n": len(samples), "ok": len(ok),
            "errors": len(samples) - len(ok), "p50": r(percentile(e2e, 50)),
            "p95": r(percentile(e2e, 95)), "p99": r(percentile(e2e, 99)),
            "ttft_p50": r(percentile(ttft, 50)), "ttft_p95": r(percentile(ttft, 95)),
            "tpot_ms": r(percentile(tpot, 50), 2),
            "tok_s": r(tokens / wall_s if wall_s and tokens else None),
            "req_s": r(len(ok) / wall_s if wall_s else None, 2), "git_sha": sha,
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds")}


def append_row(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--target", choices=("openai", "api"), default="openai")
    parser.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    parser.add_argument("--model", default="mock-llm")
    parser.add_argument("--concurrency", default="1,4,8,16")
    parser.add_argument("--n", type=int, default=0, help="requests per level (default: file)")
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--stop-error-rate", type=float, default=0,
                        help="skip the remaining levels after a level whose error share is above "
                             "this (0 = never); a broken setup then costs one level, not hours")
    parser.add_argument("--item", default="adhoc", help="plan item, e.g. A0, A2, O2")
    parser.add_argument("--setting", default="", help="what was varied, e.g. mock-300ms")
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--runs-dir", type=Path, default=RUNS)
    parser.add_argument("--token-env", default="BENCH_TOKEN")
    parser.add_argument("--header", action="append", help="extra header 'Name: value'")
    parser.add_argument("--allow-remote", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> list[dict[str, Any]]:
    args = parse_args(argv)
    check_url(args.base_url, args.allow_remote)
    rows = load(args.file)
    args.n = args.n or len(rows)
    levels = [int(x) for x in str(args.concurrency).split(",") if x.strip()]
    sha = git_sha()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    args.runs_dir.mkdir(parents=True, exist_ok=True)
    detail = args.runs_dir / f"{args.item}-{args.setting or 'run'}-{stamp}.jsonl"
    summaries = []
    print(f"{'conc':>4} {'n':>4} {'err':>3} {'p50':>8} {'p95':>8} {'p99':>8} {'ttft50':>7} "
          f"{'tpot':>6} {'tok/s':>7} {'req/s':>6}")
    for level in levels:
        samples, wall_s = asyncio.run(run_level(args, rows, level))
        with detail.open("a", encoding="utf-8") as handle:
            for s in samples:
                handle.write(json.dumps({**asdict(s), "item": args.item,
                                         "setting": args.setting}) + "\n")
        summary = summarise(args, samples, wall_s, level, sha)
        append_row(args.results, summary)
        summaries.append(summary)
        print(f"{level:>4} {summary['n']:>4} {summary['errors']:>3} {summary['p50']:>8} "
              f"{summary['p95']:>8} {summary['p99']:>8} {summary['ttft_p50']:>7} "
              f"{summary['tpot_ms']:>6} {summary['tok_s']:>7} {summary['req_s']:>6}")
        if args.stop_error_rate and summary["errors"] > args.stop_error_rate * summary["n"]:
            print(f"stopping: {summary['errors']}/{summary['n']} errors at concurrency {level} "
                  f"(over --stop-error-rate {args.stop_error_rate}); levels left out: "
                  f"{levels[levels.index(level) + 1:]}")
            break
    print(f"rows appended to {args.results}; per-request samples in {detail}")
    return summaries


if __name__ == "__main__":
    main()
