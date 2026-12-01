"""How many pairs would need a per-pair path if R4, R5, R9, R12 (and clusters) were vectorised.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/m1/fallback_shares.py

Over the 46 pinned campaigns (read-only, frozen as_of): creators with bundles (R5 package
search), with language shares when content models are active (R4 share sum), with competitor
posts loaded for the campaign (R9), with signed deals or negotiations carrying exclusivity days
(R12), and whether content models are active (clusters). Counts only. Writes
reports/data/fallback_shares.json.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from uuid import UUID

T5 = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(T5 / "checks"), str(T5)]
import instrument  # noqa: E402,F401
from common import app_db, frozen_date, load_pin, subset  # noqa: E402

DATA = T5 / "reports" / "data"


def main() -> int:
    pin = load_pin()
    with app_db(read_only=True), frozen_date(pin["as_of_date"]):
        from app.database.session import SessionLocal
        from app.services.pair_scoring import PairScoringService

        db = SessionLocal()
        service = PairScoringService(db)
        service.use_run_facts_cache()
        today = date.fromisoformat(pin["as_of_date"])
        pairs = bundles = shares = posts = exclusivity = 0
        models_active = None
        for cid in subset(pin, 46):
            campaign = service._eligibility.campaign_facts([UUID(cid)], today=today)[UUID(cid)]
            creators = service._eligibility.creator_facts([campaign])
            models_active = campaign.content_models_active
            for c in creators:
                pairs += 1
                bundles += bool(c.bundles)
                shares += bool(c.language_shares) and campaign.content_models_active
                posts += bool(c.posts) and bool(campaign.competitors)
                exclusivity += any(int(x.exclusivity_days or 0) > 0
                                   for x in [*c.deals, *c.negotiations])
        db.close()
    out = {"campaigns": 46, "pairs": pairs, "content_models_active": models_active,
           "R5_bundles": bundles, "R4_language_shares_models_on": shares,
           "R9_competitor_posts": posts, "R12_exclusivity_deals_or_negotiations": exclusivity,
           "shares": {k: round(v / pairs, 4) for k, v in (
               ("R5_bundles", bundles), ("R4_language_shares_models_on", shares),
               ("R9_competitor_posts", posts), ("R12_exclusivity", exclusivity))}}
    (DATA / "fallback_shares.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
