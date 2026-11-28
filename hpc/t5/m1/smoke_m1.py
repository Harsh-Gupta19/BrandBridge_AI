"""M1 smoke: generate-all (dry run) on the 3-campaign subset with T5_* flags, plus counters.

    cd backend
    PIPELINE_TIMERS=1 DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/m1/smoke_m1.py \
        --label smoke_m1a_after [--flag T5_BRIEF_ONCE=1] [--flag T5_FACTS_ONCE=1]

Runs hpc/t5/smoke_generate.py (read-only connection, frozen as_of date, span tree printed) with
the flags set before the app is imported, and counts per campaign: read_intents calls (M1a),
creator_facts calls and SQL statements (M1b), and the scored pairs. Writes
hpc/t5/reports/data/<label>.json (counts, run id, span tree) and the tree to <label>_tree.txt.
Smoke only: one run, 3 campaigns, no repeat.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
from pathlib import Path

T5 = Path(__file__).resolve().parents[1]
DATA = T5 / "reports" / "data"
ALLOWED = ("T5_BRIEF_ONCE", "T5_FACTS_ONCE")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    p.add_argument("--flag", action="append", default=[])
    p.add_argument("--campaigns", type=int, default=3)
    a = p.parse_args()
    for kv in a.flag:
        name, _, value = kv.partition("=")
        if name not in ALLOWED:
            raise SystemExit(f"unknown flag {name}")
        os.environ[name] = value
    sys.path[:0] = [str(T5), str(T5 / "checks")]
    import smoke_generate  # noqa: E402  (puts backend/ and the repo root on the path)

    from app.services import eligibility_v4, pair_engine  # noqa: E402

    counts = {"read_intents": 0, "creator_facts": 0}
    real_read, real_facts = pair_engine.read_intents, eligibility_v4.EligibilityV4Service.creator_facts

    def read_intents(*args, **kwargs):
        counts["read_intents"] += 1
        return real_read(*args, **kwargs)

    def creator_facts(self, *args, **kwargs):
        counts["creator_facts"] += 1
        return real_facts(self, *args, **kwargs)

    pair_engine.read_intents = read_intents
    eligibility_v4.EligibilityV4Service.creator_facts = creator_facts
    out_json = DATA / f"{a.label}_smoke.json"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        smoke_generate.main(["--campaigns", str(a.campaigns), "--out", str(out_json)])
    text = buf.getvalue()
    smoke = json.loads(out_json.read_text(encoding="utf-8"))
    from hpc.profiling import report  # noqa: E402

    _, rows = report.load_run(smoke["run_id"], T5.parents[1] / "profiles" / "spans")
    gens = [r for r in rows if r["span"] == "match.generate"]
    pairs = sum(int((r.get("attrs") or {}).get("rules_n") or 0) for r in rows
                if r["span"] == "match.score")
    tree = text.split("\n{", 1)[0]
    result = {
        "label": a.label, "flags": a.flag, "run_id": smoke["run_id"], "campaigns": len(gens),
        "pairs": pairs, "read_intents_calls": counts["read_intents"],
        "read_intents_per_campaign": counts["read_intents"] / max(len(gens), 1),
        "creator_facts_calls": counts["creator_facts"],
        "sql_statements_per_campaign": [r["sql_n"] for r in gens],
        "generate_wall_s": [r["wall_s"] for r in gens],
        "total_wall_s": next((r["wall_s"] for r in rows if r["span"] == "discovery.generate_all"),
                             None),
        "stages": {name: sum(r["wall_s"] for r in rows if r["span"] == name)
                   for name in ("match.load_facts", "match.rules", "match.features",
                                "match.score", "match.write", "match.write_creator_tops")},
        "peak_rss_mb": max((r["rss_mb"] for r in rows if r.get("rss_mb") is not None),
                           default=None),
        "coverage_ok": smoke.get("coverage_ok"),
    }
    (DATA / f"{a.label}.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    (DATA / f"{a.label}_tree.txt").write_text(tree + "\n", encoding="utf-8")
    print(tree)
    print(json.dumps({k: v for k, v in result.items() if k != "stages"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
