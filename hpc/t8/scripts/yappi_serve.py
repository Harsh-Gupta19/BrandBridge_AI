"""Run the API under yappi (all threads) for a Topic 8 profiling run. Needs no sudo.

    (cwd backend) .venv/bin/python ../hpc/t8/scripts/yappi_serve.py --port 8810 --clock cpu \
        --out ../hpc/t8/runs/<run_id>/profiles

The profiler is idle at start: SIGUSR1 clears and starts it (run.py sends it when the load
starts, so imports and model loading are not in the profile), SIGUSR2 stops it and writes
  yappi_<clock>.pstat     pstats file (snakeviz / python -m pstats)
  yappi_<clock>.callgrind for qcachegrind / gprof2dot
  yappi_<clock>_top.txt   top functions by total and own time, all code and our code only
  yappi_<clock>_threads.txt  time per thread
``--clock cpu`` shows where CPU is burnt; ``--clock wall`` also counts waiting (SQL, sleeps,
LLM, locks). One uvicorn worker only (the profiler lives in this process).
"""

from __future__ import annotations

import argparse
import io
import os
import pstats
import signal
import sys
import threading
from pathlib import Path

import uvicorn
import yappi

OUR_CODE = os.sep + "app" + os.sep


def _top(stats: yappi.YFuncStats, path: Path, clock: str) -> None:
    root = str(Path(__file__).resolve().parents[3]) + os.sep
    site = os.sep + "site-packages" + os.sep
    rows = []
    for s in stats:
        name = s.full_name.replace(root, "")
        if site in name:
            name = "~/" + name.split(site, 1)[1]
        rows.append((s.ttot, s.tsub, s.ncall, name))
    total = max((r[0] for r in rows), default=0) or 1.0
    lines = [f"yappi {clock} clock - times in seconds over the profiled window", ""]
    for title, key, only_ours in (
        ("Top 40 by total time (incl. callees), all code", 0, False),
        ("Top 40 by own time (excl. callees), all code", 1, False),
        ("Top 40 by total time, app code only", 0, True),
        ("Top 40 by own time, app code only", 1, True),
    ):
        sel = [r for r in rows if not only_ours or OUR_CODE in r[3]]
        sel.sort(key=lambda r: -r[key])
        lines += [title, f"{'ttot':>9} {'tsub':>9} {'ncall':>8}  share  function"]
        for ttot, tsub, ncall, name in sel[:40]:
            lines.append(f"{ttot:9.3f} {tsub:9.3f} {ncall:8d} {100 * ttot / total:5.1f}%  {name}")
        lines.append("")
    path.write_text("\n".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--clock", choices=["cpu", "wall", "stacks"], default="cpu",
                    help="stacks = in-process stack sampler (flame graphs, see stack_sampler.py)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    if a.clock == "stacks":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from stack_sampler import StackSampler

        sampler = StackSampler(rate_hz=100)

        def s_start(_sig, _frame):
            with lock:
                sampler.start()
                (out / "yappi_started").write_text("1")

        def s_stop(_sig, _frame):
            with lock:
                sampler.stop()
                info = sampler.write(out)
                (out / "stacks_info.txt").write_text(repr(info) + "\n")
                (out / "yappi_done").write_text("1")

        signal.signal(signal.SIGUSR1, s_start)
        signal.signal(signal.SIGUSR2, s_stop)
        sys.path.insert(0, os.getcwd())
        uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=a.port, workers=1,
                                      access_log=False, log_level="info")).run()
        return 0
    yappi.set_clock_type(a.clock)

    def start(_sig, _frame):
        with lock:
            yappi.stop()
            yappi.clear_stats()
            yappi.start(builtins=False, profile_threads=True)
            (out / "yappi_started").write_text("1")

    def stop(_sig, _frame):
        with lock:
            yappi.stop()
            stats = yappi.get_func_stats()
            stats.save(str(out / f"yappi_{a.clock}.pstat"), type="pstat")
            stats.save(str(out / f"yappi_{a.clock}.callgrind"), type="callgrind")
            _top(stats, out / f"yappi_{a.clock}_top.txt", a.clock)
            buf = io.StringIO()
            yappi.get_thread_stats().print_all(out=buf)
            (out / f"yappi_{a.clock}_threads.txt").write_text(buf.getvalue())
            # Plain-pstats view too, sorted by cumulative time.
            buf = io.StringIO()
            pstats.Stats(str(out / f"yappi_{a.clock}.pstat"), stream=buf).sort_stats(
                "cumulative").print_stats(60)
            (out / f"yappi_{a.clock}_pstats.txt").write_text(buf.getvalue())
            (out / "yappi_done").write_text("1")

    signal.signal(signal.SIGUSR1, start)
    signal.signal(signal.SIGUSR2, stop)
    sys.path.insert(0, os.getcwd())
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=a.port, workers=1,
                            access_log=False, log_level="info")
    uvicorn.Server(config).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
