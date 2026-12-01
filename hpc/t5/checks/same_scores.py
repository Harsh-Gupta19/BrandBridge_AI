"""same_scores: EVERY pair a dry run scores (not only the stored rows) is unchanged.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/same_scores.py dump
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/same_scores.py compare [--tamper]

One row per (campaign, creator, direction) of the pinned subset at the pin's as_of date:
status, eligibility_status, Sb, Sc, Sr (5 dp, as match_scores stores them) and rank.
  BRAND_TO_CREATOR rank = position in the campaign's full ranking (rank_key), excluded = null
  CREATOR_TO_BRAND rank = position among the subset's campaigns for that creator, in the
                          Opportunities order (discovery.creator_top_key), excluded = null
Tolerance: Sb/Sc/Sr equal at 5 dp (|diff| <= 5e-6 after rounding, i.e. identical stored
values); everything else exact. Read-only connection; the generate-all run is a dry run.
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture import run_generate_all, safe_report
from common import Spec, app_db, creator_key, load_pin, run_cli, subset

SPEC = Spec(name="same_scores", keys=("campaign_id", "creator_key", "direction"),
            floats=("sb", "sc", "sr"), tol=5e-6,
            gates="M1 (scoring), M2 (loading facts), any change to generate")


def _r5(x):
    return None if x is None else round(float(x), 5)


def pair_rows(campaign_sets) -> list[dict]:
    from app.services.discovery import creator_top_key

    rows, by_creator = [], defaultdict(list)
    for scored in campaign_sets:
        ranks = {r.creator_id: i for i, r in enumerate(scored.ranked, 1)}
        for r in scored.results:
            base = {"campaign_id": str(r.campaign_id), "creator_key": creator_key(r.creator_id),
                    "status": r.status, "eligibility_status": str(r.eligibility_status),
                    "scored": bool(r.scored), "sb": _r5(r.brand_side_score),
                    "sc": _r5(r.creator_side_score), "sr": _r5(r.reciprocal_score)}
            rows.append({**base, "direction": "BRAND_TO_CREATOR", "rank": ranks.get(r.creator_id)})
            if r.scored:
                by_creator[r.creator_id].append(r)
            rows.append({**base, "direction": "CREATOR_TO_BRAND", "rank": None})
    c2b = {}
    for creator_id, results in by_creator.items():
        ordered = sorted(results, key=lambda r: creator_top_key(("new", r, [])))
        for i, r in enumerate(ordered, 1):
            c2b[(str(r.campaign_id), creator_key(creator_id))] = i
    for row in rows:
        if row["direction"] == "CREATOR_TO_BRAND":
            row["rank"] = c2b.get((row["campaign_id"], row["creator_key"]))
    return rows


def build(args):
    """Dry-run generate-all on the pinned subset; one row per pair and direction."""
    import pandas as pd

    pin = load_pin(args.pin)
    ids = subset(pin, args.campaigns)
    with app_db(read_only=True) as target:
        report, cap = run_generate_all(ids, pin["as_of_date"])
    if report.get("not_live"):
        raise SystemExit(f"pinned campaigns not live at {pin['as_of_date']}: {report['not_live']}")
    df = pd.DataFrame(pair_rows(cap.campaign_sets))
    df["rank"] = df["rank"].astype("Int64")
    return df, {"target": target, "as_of_date": pin["as_of_date"], "campaigns": ids,
                "pairs": int(len(df) / 2), "run": safe_report(report)}


def tolerance_spec(tol: float) -> Spec:
    """T5_CHECK_TOL (P2a, rebuilt search indexes only; default off = as above): Sb and Sr are
    computed from the search vectors (pair_engine.py: content_fit in the brand-side sum, line 462;
    reciprocal, line 464), so they compare within ``tol``; Sc (no vector input), status and rank
    stay exact, so any rank change fails. --tamper moves one score by 1e-3 in this mode."""
    return Spec(name=SPEC.name, keys=SPEC.keys, floats=("sb", "sr"), tol=tol,
                gates="P2a: rebuilt search index (batched vectors) only",
                meta={"tamper_delta": 1e-3})


if __name__ == "__main__":
    TOL = os.environ.get("T5_CHECK_TOL", "").strip()
    sys.exit(run_cli(tolerance_spec(float(TOL)) if TOL else SPEC, build))
