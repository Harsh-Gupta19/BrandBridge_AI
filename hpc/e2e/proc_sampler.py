"""System CPU and peak memory while one timed step runs (1 s samples).

    python proc_sampler.py run OUT.json      # until OUT.json.stop exists, then writes OUT.json

CPU: psutil.cpu_percent over the whole machine (4 logical threads), as Topic 5's cpu_sampler.
Memory: every python process that did not exist when sampling started (the step and its
workers); peak of their summed RSS and the largest single RSS. Postgres runs in Docker and is
not included.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import psutil

LOGICAL = 4


def run(out: Path) -> None:
    stop = out.with_name(out.name + ".stop")
    stop.unlink(missing_ok=True)  # a stale stop file from an earlier run
    me = os.getpid()
    old = {p.pid for p in psutil.process_iter()}
    psutil.cpu_percent(interval=None)
    t0 = time.time()
    cpu, peak_sum, peak_one = [], 0.0, 0.0
    while not stop.exists() and time.time() - t0 < 12 * 3600:
        cpu.append(psutil.cpu_percent(interval=1))
        total = 0.0
        for p in psutil.process_iter(["name", "memory_info"]):
            if p.pid in old or p.pid == me or not (p.info["name"] or "").lower().startswith("python"):
                continue
            rss = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 2**20
            total += rss
            peak_one = max(peak_one, rss)
        peak_sum = max(peak_sum, total)
    wall = time.time() - t0
    mean = sum(cpu) / len(cpu) if cpu else 0.0
    out.write_text(json.dumps({
        "sampled_s": round(wall, 1), "samples": len(cpu), "cpu_mean_pct": round(mean, 2),
        "cpu_max_pct": max(cpu, default=0.0), "logical_threads": LOGICAL,
        "peak_rss_sum_mb": round(peak_sum, 1), "peak_rss_single_mb": round(peak_one, 1)},
        indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] != "run":
        raise SystemExit("usage: proc_sampler.py run OUT.json")
    run(Path(sys.argv[2]))
