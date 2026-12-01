"""Sample one process (the API) every --interval seconds into a CSV: CPU %, RSS, threads,
context switches. Stands in for cAdvisor when the test bed runs without Docker.

    python hpc/t8/scripts/sampler.py --pid 1234 --out runs/<run>/process.csv

Stops when the process exits or on Ctrl-C. CPU % is of one core (100 = one core busy), so a
1-core B1 saturates at 100.
"""

from __future__ import annotations

import argparse
import csv
import signal
import sys
import time
from pathlib import Path

import psutil

FIELDS = [
    "t", "cpu_pct", "user_s", "system_s", "rss_mb", "threads",
    "ctx_voluntary", "ctx_involuntary", "children",
]


def _snapshot(proc: psutil.Process, seen: dict[int, psutil.Process]) -> dict:
    """The API process plus its children (uvicorn --workers N forks). ``seen`` keeps one
    psutil.Process per pid across samples: cpu_percent measures since the previous call on the
    same object, so a fresh object for a child would always read 0 (E4 multi-worker runs)."""
    procs = [seen.setdefault(c.pid, c) for c in [proc, *proc.children(recursive=True)]]
    cpu = user = system = rss = 0.0
    threads = vol = invol = 0
    for p in procs:
        try:
            with p.oneshot():
                cpu += p.cpu_percent(None)
                times = p.cpu_times()
                user += times.user
                system += times.system
                rss += p.memory_info().rss
                threads += p.num_threads()
                ctx = p.num_ctx_switches()
                vol += ctx.voluntary
                invol += ctx.involuntary
        except psutil.NoSuchProcess:
            continue
    return {
        "cpu_pct": round(cpu, 1), "user_s": round(user, 3), "system_s": round(system, 3),
        "rss_mb": round(rss / 1048576, 1), "threads": threads,
        "ctx_voluntary": vol, "ctx_involuntary": invol, "children": len(procs) - 1,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args()

    proc = psutil.Process(args.pid)
    seen: dict[int, psutil.Process] = {}
    for p in [proc, *proc.children(recursive=True)]:
        seen[p.pid] = p
        p.cpu_percent(None)  # prime: the first reading is always 0
    stop = {"now": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(now=True))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    with args.out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        while not stop["now"] and proc.is_running():
            time.sleep(args.interval)
            try:
                row = _snapshot(proc, seen)
            except psutil.NoSuchProcess:
                break
            writer.writerow({"t": round(time.time() - start, 1), **row})
            fh.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
