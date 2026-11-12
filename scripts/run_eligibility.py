"""Run the deterministic eligibility rules for campaigns and write eligibility_exclusions.

    python scripts/run_eligibility.py --campaign <uuid> [--campaign <uuid> ...]
    python scripts/run_eligibility.py --published            # every PUBLISHED campaign
    python scripts/run_eligibility.py --published --dry-run  # evaluate, write nothing

Uses DATABASE_URL from the root .env (the shared Supabase database), so run it from the
backend virtualenv. Only campaigns whose requirements a person confirmed are evaluated.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import UUID

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

import app.models  # noqa: E402, F401  (registers every mapper)
from app.database.session import SessionLocal  # noqa: E402
from app.models.campaign import Campaign  # noqa: E402
from app.models.enums import CampaignStatus  # noqa: E402
from app.services.eligibility import EligibilityError, EligibilityService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--campaign", action="append", type=UUID, default=[], help="campaign id")
    parser.add_argument("--published", action="store_true", help="every PUBLISHED campaign")
    parser.add_argument("--dry-run", action="store_true", help="evaluate without writing")
    args = parser.parse_args()
    if not args.campaign and not args.published:
        parser.error("give --campaign <uuid> or --published")

    with SessionLocal() as db:
        ids = list(args.campaign)
        if args.published:
            ids += list(
                db.scalars(
                    select(Campaign.id)
                    .where(Campaign.status == CampaignStatus.PUBLISHED)
                    .order_by(Campaign.published_at)
                )
            )
        service = EligibilityService(db)
        failures = 0
        for campaign_id in ids:
            title = db.get(Campaign, campaign_id)
            label = f"{campaign_id} {title.title[:40]!r}" if title else str(campaign_id)
            try:
                result = service.run_for_campaign(campaign_id, persist=not args.dry_run)
            except EligibilityError as exc:
                failures += 1
                print(f"SKIP {label}: {exc}")
                continue
            rules = ", ".join(f"{k}={v}" for k, v in sorted(result.counts_by_rule().items()))
            print(
                f"{'DRY ' if args.dry_run else ''}{label}: {len(result.passing)} pass, "
                f"{len(result.review_required)} review, {len(result.excluded)} excluded "
                f"[{rules}]"
            )
        print(f"{len(ids) - failures} campaign(s) evaluated, {failures} skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
