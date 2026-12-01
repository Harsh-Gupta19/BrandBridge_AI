"""Instrumented smoke run: generate-all on the pinned subset with PIPELINE_TIMERS=1.

    cd backend
    PIPELINE_TIMERS=1 DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/smoke_generate.py
        [--campaigns 3] [--out hpc/t5/reports/data/instrumentation_smoke.json]

Dry run, read-only connection, clock frozen at the pin's as_of date (checks/common.py). Writes
profiles/spans/<run_id>.jsonl and prints the run id, the span tree (ms under 1 s, s above) and the
coverage check: for every span with children, the children's wall time against its own.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "checks"))
sys.path.insert(0, str(HERE))

import instrument  # noqa: E402  (puts the repo root and backend/ on the path)
from capture import run_generate_all, safe_report  # noqa: E402
from common import REPO, app_db, load_pin, subset  # noqa: E402

from hpc.profiling import report, spans  # noqa: E402

COVERAGE_LIMIT = 0.05  # children must cover >= 95 % of a parent's wall time


def coverage(rows: list[dict]) -> list[dict]:
    """Per parent span: wall, sum of its children's wall, and the uncovered share."""
    kids: dict[str, float] = defaultdict(float)
    for r in rows:
        if r.get("parent_id"):
            kids[r["parent_id"]] += r["wall_s"]
    out = []
    for r in rows:
        if r["span_id"] in kids:
            gap = (r["wall_s"] - kids[r["span_id"]]) / r["wall_s"] if r["wall_s"] else 0.0
            out.append({"span": r["span"], "span_id": r["span_id"], "wall_s": r["wall_s"],
                        "children_s": round(kids[r["span_id"]], 6),
                        "uncovered_share": round(gap, 4), "ok": gap <= COVERAGE_LIMIT})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--campaigns", type=int, default=3)
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    if os.environ.get("PIPELINE_TIMERS") != "1":
        raise SystemExit("set PIPELINE_TIMERS=1")
    applied = instrument.apply()
    rid = spans.new_run_id("generate-smoke")
    spans.configure(run_id=rid)
    pin = load_pin()
    ids = subset(pin, args.campaigns)
    with app_db(read_only=True) as target:
        rep, _ = run_generate_all(ids, pin["as_of_date"], keep=False)
    spans.flush()
    metas, rows = report.load_run(rid, REPO / "profiles" / "spans")
    cov = coverage(rows)
    result = {"run_id": rid, "target": target, "as_of_date": pin["as_of_date"],
              "wrapped": len(applied.wrapped), "missing": applied.missing,
              "spans": len(rows), "run": safe_report(rep), "coverage": cov,
              "coverage_ok": all(c["ok"] for c in cov)}
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(report.format_tree(rows, cpu_low_precision=any(m.get("cpu_low_precision")
                                                         for m in metas)))
    print(json.dumps({k: v for k, v in result.items() if k not in ("run", "coverage")},
                     indent=2, default=str))
    for c in cov:
        print(f"coverage {c['span']:<28} wall {spans.format_duration(c['wall_s']):>9}  "
              f"children {spans.format_duration(c['children_s']):>9}  "
              f"uncovered {c['uncovered_share']:.1%}  {'ok' if c['ok'] else 'OVER 5%'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
