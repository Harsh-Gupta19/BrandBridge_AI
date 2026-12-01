"""Is a Topic 8 run valid evidence? Exit 0 if yes, 1 if not (reason on stdout).

    python3 hpc/t8/scripts/check_run.py hpc/t8/runs/<run_id> [...]

A run is valid when it finished (meta.json), its load lasted the planned time (steps.json, within
10 %), and the per-second Locust history has no gap over 5 s. A gap means the Mac slept or froze:
the load generator's clock stops during sleep, so requests in flight pause and the step timing
stretches, and none of that run's latencies can be trusted. Standard library only.
"""

from __future__ import annotations

import csv
import itertools
import json
import sys
from pathlib import Path

MAX_GAP_S = 5
TOLERANCE = 0.10


def check(run: Path) -> tuple[bool, str]:
    if not (run / "meta.json").exists():
        return False, "unfinished (no meta.json)"
    hist = run / "locust_stats_history.csv"
    if not hist.exists() or not (run / "steps.json").exists():
        return False, "no Locust history or step plan"
    planned = sum(s for s, _ in json.loads((run / "steps.json").read_text())["plan"])
    with hist.open() as fh:
        ts = sorted({int(r["Timestamp"]) for r in csv.DictReader(fh) if r.get("Timestamp")})
    if len(ts) < 2:
        return False, "empty history"
    gaps = [(b - a, a) for a, b in itertools.pairwise(ts) if b - a > MAX_GAP_S]
    if gaps:
        worst = max(gaps)
        return False, f"{len(gaps)} gap(s) > {MAX_GAP_S} s, worst {worst[0]} s (sleep/freeze)"
    span = ts[-1] - ts[0]
    if abs(span - planned) > TOLERANCE * planned + 5:
        return False, f"load lasted {span} s, planned {planned} s"
    return True, f"ok ({span} s of load, planned {planned} s)"


def main(paths: list[str]) -> int:
    bad = 0
    for p in paths:
        ok, why = check(Path(p))
        bad += not ok
        print(f"{'VALID  ' if ok else 'INVALID'} {Path(p).name}: {why}")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    raise SystemExit(main(sys.argv[1:]))
