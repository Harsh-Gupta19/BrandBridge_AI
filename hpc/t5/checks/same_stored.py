"""same_stored: what generate-all --apply writes is unchanged.

    cd backend
    DATABASE_URL=<.../bb_t5_checks> .venv/Scripts/python ../hpc/t5/checks/same_stored.py dump
    DATABASE_URL=<.../bb_t5_checks> .venv/Scripts/python ../hpc/t5/checks/same_stored.py compare

Runs generate-all --apply --yes-local on the pinned subset at the pin's as_of date, then reads
(READ ONLY) what it stored for those campaigns:
  match_scores BRAND_TO_CREATOR   the campaign's top 200 ELIGIBLE rows
  match_scores CREATOR_TO_BRAND   each creator's top-3 rows (on the subset's campaigns)
  match_campaign_summaries        counts (JSON), top-20 Sr, the exclusion list
Scores compare at 5 dp (Numeric(6,5), so exact); components / evidence / exclusions JSON compare
as sha256 of canonical JSON with the run-specific keys (run_id, computed_at) removed; the row id,
run_id and computed_at are not compared (new on every run).

Writes only to a CLONE of the throwaway (bb_t5_checks*, made by `make_checks_db.sh`), so the
throwaway keeps manifest 49291dad. Refused on any other database.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture import run_generate_all, safe_report
from common import Spec, app_db, creator_key, guarded_url, load_pin, run_cli, sha256_text, subset
from guard import assert_safe_db

SPEC = Spec(name="same_stored", keys=("campaign_id", "creator_key", "direction"),
            floats=("sb", "sc", "sr", "structured", "semantic"), tol=5e-6,
            gates="M3 (writes: COPY, summary), anything that changes stored rows")
CHECKS_DB_PREFIX = "/bb_t5_checks"
VOLATILE = {"run_id", "computed_at"}


def canonical(value) -> str:
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in VOLATILE}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v
    return sha256_text(json.dumps(strip(value), sort_keys=True, default=str))


def _f(x):
    return None if x is None else round(float(x), 5)


def stored_rows(url: str, campaign_ids: list[str]) -> list[dict]:
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    rows = []
    with engine.connect() as conn:
        conn.execute(sa.text("SET TRANSACTION READ ONLY"))
        scores = conn.execute(sa.text("""
            SELECT campaign_id::text, creator_id::text, direction, eligibility_status::text,
                   brand_side_score, creator_side_score, reciprocal_score, structured_score,
                   semantic_score, final_rank, feature_version, model_version,
                   representation_version, scoring_profile, components, evidence
            FROM match_scores WHERE campaign_id::text = ANY(:ids)"""),
            {"ids": campaign_ids}).all()
        for s in scores:
            rows.append({"campaign_id": s[0], "creator_key": creator_key(s[1]),
                         "direction": s[2], "eligibility_status": s[3], "sb": _f(s[4]),
                         "sc": _f(s[5]), "sr": _f(s[6]), "structured": _f(s[7]),
                         "semantic": _f(s[8]), "final_rank": s[9],
                         "versions": f"{s[10]}|{s[11]}|{s[12]}|{s[13]}",
                         "components_sha": canonical(s[14]), "evidence_sha": canonical(s[15]),
                         "evidence_n": len(s[15] or []), "summary": None})
        summaries = conn.execute(sa.text("""
            SELECT campaign_id::text, counts, top_scores, exclusions
            FROM match_campaign_summaries WHERE campaign_id::text = ANY(:ids)"""),
            {"ids": campaign_ids}).all()
        for s in summaries:
            rows.append({"campaign_id": s[0], "creator_key": "*", "direction": "SUMMARY",
                         "summary": json.dumps({"counts": s[1],
                                                "top_scores": [_f(x) for x in s[2] or []]},
                                               sort_keys=True),
                         # the exclusion list (FAIL/REVIEW pairs by rule), as a digest
                         "components_sha": canonical(s[3]), "evidence_sha": "",
                         "evidence_n": 0})
        conn.rollback()
    engine.dispose()
    return rows


def build(args):
    """generate-all --apply on the pinned subset (checks clone only), then read the stored rows."""
    import pandas as pd

    url = guarded_url()
    _, _, path = assert_safe_db(url)
    if not path.startswith(CHECKS_DB_PREFIX):
        raise SystemExit(f"same_stored writes; it runs only on a {CHECKS_DB_PREFIX}* clone, "
                         f"not {path}")
    pin = load_pin(args.pin)
    ids = subset(pin, args.campaigns)
    with app_db(url, read_only=False) as target:
        report, _ = run_generate_all(ids, pin["as_of_date"], apply=True, keep=False)
    if report.get("not_live"):
        raise SystemExit(f"pinned campaigns not live at {pin['as_of_date']}: {report['not_live']}")
    df = pd.DataFrame(stored_rows(url, ids))
    df["final_rank"] = df["final_rank"].astype("Int64")
    counts = df["direction"].value_counts().to_dict()
    return df, {"target": target, "as_of_date": pin["as_of_date"], "campaigns": ids,
                "rows_by_direction": counts, "run": safe_report(report)}


if __name__ == "__main__":
    sys.exit(run_cli(SPEC, build))
