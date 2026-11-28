"""same_exclusions: every rule outcome of every pair, and each campaign's summary exclusion list.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/same_exclusions.py dump
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/same_exclusions.py compare

From the same dry run as same_scores (pinned subset, pin's as_of date):
  rule rows     (campaign, creator, rule_code) -> outcome (PASS/REVIEW/FAIL/SKIPPED) and a
                sha256 of the detail text (reason + threshold snapshot; the text can name handles)
  summary rows  (campaign, "*", "summary.exclusions") -> sha256 of the exclusion list that
                _write_campaign stores in match_campaign_summaries.exclusions, built with the
                same app helper (match_storage.exclusion_list over each pair's flagged rules)
  count rows    (campaign, "*", "count.<rule>.<outcome>") -> the number of creators
Tolerance: exact. Read-only connection.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture import run_generate_all, safe_report
from common import Spec, app_db, creator_key, load_pin, run_cli, sha256_text, subset

SPEC = Spec(name="same_exclusions", keys=("campaign_id", "creator_key", "rule_code"),
            gates="any rule / eligibility change (M1 rules, M2 fact loading), the exclusions page")


def exclusion_rows(campaign_sets) -> list[dict]:
    from app.services import match_storage as storage

    rows = []
    for scored in campaign_sets:
        campaign = str(scored.run.campaign_id)
        counts: Counter = Counter()
        for creator_id, result in scored.run.pairs.items():
            key = creator_key(creator_id)
            for o in result.outcomes:
                rows.append({"campaign_id": campaign, "creator_key": key, "rule_code": o.code,
                             "outcome": o.outcome.value, "detail_sha": sha256_text(o.detail)})
                counts[(o.code, o.outcome.value)] += 1
        flagged = {creator_id: [(o.code, o.outcome.value) for o in result.flagged()]
                   for creator_id, result in scored.run.pairs.items()}
        listed = json.dumps(storage.exclusion_list(flagged), sort_keys=True, default=str)
        rows.append({"campaign_id": campaign, "creator_key": "*",
                     "rule_code": "summary.exclusions", "outcome": "LIST",
                     "detail_sha": sha256_text(listed)})
        for (code, outcome), n in sorted(counts.items()):
            rows.append({"campaign_id": campaign, "creator_key": "*",
                         "rule_code": f"count.{code}.{outcome}", "outcome": str(n),
                         "detail_sha": ""})
    return rows


def build(args):
    """Dry-run generate-all on the pinned subset; one row per pair and rule."""
    import pandas as pd

    pin = load_pin(args.pin)
    ids = subset(pin, args.campaigns)
    with app_db(read_only=True) as target:
        report, cap = run_generate_all(ids, pin["as_of_date"])
    if report.get("not_live"):
        raise SystemExit(f"pinned campaigns not live at {pin['as_of_date']}: {report['not_live']}")
    df = pd.DataFrame(exclusion_rows(cap.campaign_sets))
    return df, {"target": target, "as_of_date": pin["as_of_date"], "campaigns": ids,
                "run": safe_report(report)}


if __name__ == "__main__":
    sys.exit(run_cli(SPEC, build))
