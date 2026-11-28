"""Cost of one span: disabled (PIPELINE_TIMERS unset) and enabled, per call, on this machine.

    hpc/t5/.venv/Scripts/python hpc/profiling/bench_overhead.py [--repeats 30] [--number 20000]
        [--results hpc/t5/results.csv | --no-csv]

Each repeat times `number` calls with time.perf_counter and divides; p50/p95 are over repeats.
Cases: an empty `with span(...)` and an @spanned function, minus the same body without timers;
the enabled case writes its JSONL into a temporary folder (deleted afterwards). Appends one C1 row
per case (wall_s = p50 per call in seconds, 6+ significant digits in the setting text).
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hpc.profiling import report, spans
from hpc.profiling.spans import span, spanned


def _per_call(fn, number: int) -> float:
    t0 = time.perf_counter()
    for _ in range(number):
        fn()
    return (time.perf_counter() - t0) / number


def measure(repeats: int, number: int) -> dict[str, list[float]]:
    def bare():
        pass

    def with_span():
        with span("bench.empty", k=1):
            pass

    @spanned("bench.fn")
    def decorated():
        return None

    def plain():
        return None

    out: dict[str, list[float]] = {"disabled_with_span": [], "disabled_spanned": [],
                                   "enabled_with_span": []}
    spans.configure(enabled=False)
    for _ in range(repeats):
        base = _per_call(bare, number)
        out["disabled_with_span"].append(_per_call(with_span, number) - base)
        out["disabled_spanned"].append(_per_call(decorated, number) - _per_call(plain, number))
    tmp = Path(tempfile.mkdtemp(prefix="t5_bench_"))
    try:
        spans.configure(enabled=True, out_dir=tmp, run_id=spans.new_run_id("bench"),
                        profile_span=None)
        n_on = max(number // 20, 100)
        for _ in range(repeats):
            # A root span per call flushes to disk; time nested spans under one open root.
            with span("bench.root"):
                base = _per_call(bare, n_on)
                out["enabled_with_span"].append(_per_call(with_span, n_on) - base)
            spans.flush()
    finally:
        spans.configure(enabled=False)
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repeats", type=int, default=30)
    p.add_argument("--number", type=int, default=20000)
    p.add_argument("--results", type=Path, default=report.REPO_ROOT / "hpc" / "t5" / "results.csv")
    p.add_argument("--no-csv", action="store_true")
    args = p.parse_args(argv)
    meta = spans.run_metadata("bench")
    rid = spans.new_run_id("P2-overhead")
    results = measure(args.repeats, args.number)
    rows = []
    print(f"{'case':<22} {'p50 / call':>12} {'p95 / call':>12} {'min':>10}   ({args.repeats} repeats)")
    for case, values in results.items():
        p50, p95 = report.percentile(values, 50), report.percentile(values, 95)
        print(f"{case:<22} {p50 * 1e6:>9.3f} us {p95 * 1e6:>9.3f} us {min(values) * 1e6:>7.3f} us")
        n = args.number if case.startswith("disabled") else max(args.number // 20, 100)
        rows.append({
            "item": f"P2_span_overhead_{case}",
            "setting": f"per call, {n} calls x {args.repeats} repeats, minus empty loop; "
                       f"p50={p50 * 1e6:.3f}us p95={p95 * 1e6:.3f}us",
            "repeat": args.repeats, "wall_s": f"{p50:.9f}", "cpu_s": "", "max_rss_mb": "",
            "p50_s": f"{p50:.9f}", "p95_s": f"{p95:.9f}", "git_sha": report._git_sha(),
            "manifest_sha": "", "lock_hash": meta["env_lock_hash"], "image_digest": "",
            "cpu_model": meta["cpu_model"],
            "cores": meta["cores_physical"] or meta["cores_logical"],
            "limits": "host 2c/4t 15.9GiB, Windows 10, no limits, laptop on AC (not pinned)",
            "flags": "micro_benchmark;no_db" + (";git_dirty" if report._git_dirty() else "") + (";enabled_includes_rss_psutil" if
                                                 case.startswith("enabled") else ""),
            "run_id": rid, "ts_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
    if not args.no_csv:
        report.append_results(args.results, rows)
        print(f"results.csv: +{len(rows)} rows (run {rid})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
