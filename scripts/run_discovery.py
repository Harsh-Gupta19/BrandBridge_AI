"""Discovery stages 1 and 2 for one campaign: exclusions, then the top-N candidates by the
stored campaign vector. Prints the pool; writes only eligibility_exclusions (unless --dry-run).

    python scripts/run_discovery.py --campaign <uuid>
    python scripts/run_discovery.py --title "Black Friday Sale – Pickles" --top-n 20 --dry-run

Uses DATABASE_URL from the root .env (point it at the work database for research data).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from uuid import UUID

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

import app.models  # noqa: E402, F401
from app.database.session import SessionLocal  # noqa: E402
from app.models.campaign import Campaign  # noqa: E402
from app.models.creator_profile import CreatorProfile  # noqa: E402
from app.services.discovery import DiscoveryError, DiscoveryService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--campaign", type=UUID, default=None)
    parser.add_argument("--title", default=None, help="ILIKE match on the campaign title")
    parser.add_argument("--top-n", type=int, default=None)
    parser.add_argument("--show", type=int, default=15, help="rows to print")
    parser.add_argument("--dry-run", action="store_true", help="do not write exclusions")
    parser.add_argument(
        "--generate", action="store_true", help="run stages 3-6 too and persist match_scores"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    with SessionLocal() as db:
        campaign_id = args.campaign
        if campaign_id is None:
            if not args.title:
                print("ERROR give --campaign or --title")
                return 2
            campaign_id = db.execute(
                select(Campaign.id).where(Campaign.title.ilike(f"%{args.title}%")).limit(1)
            ).scalar()
            if campaign_id is None:
                print(f"ERROR no campaign titled like {args.title!r}")
                return 1
        service = DiscoveryService(db)
        if args.generate:
            try:
                out = service.generate_for_campaign(campaign_id, top_k=args.show)
            except DiscoveryError as exc:
                print(f"ERROR {exc}")
                return 1
            p = out.pipeline
            print(
                f"campaign {out.campaign_id}: eligible {p.eligible}, excluded {p.excluded}, "
                f"review {p.review_required}, retrieved {p.retrieved}, scored {p.scored}, "
                f"returned {p.returned}; {p.feature_version} / {p.model_version} / "
                f"{p.representation_version} / {p.campaign_representation_version}; "
                f"profile {p.scoring_profile}, rerank {p.rerank_applied}, {p.latency_ms} ms"
            )
            print(
                f"{'rank':>4}  {'Sr':>5}  {'Sb':>5}  {'Sc':>5}  {'sem':>5}  {'ml':>5}  status           creator"
            )
            for item in out.items:
                s = item.scores
                print(
                    f"{item.rank:>4}  {s.reciprocal:5.3f}  {s.brand_side:5.3f}  {s.creator_side:5.3f}  "
                    f"{s.semantic:5.3f}  {s.structured:5.3f}  {item.eligibility_status:<15}  "
                    f"{item.creator.display_name}"
                )
            return 0
        try:
            pool = service.retrieve_candidates(
                campaign_id, top_n=args.top_n, persist_exclusions=not args.dry_run
            )
        except DiscoveryError as exc:
            print(f"ERROR {exc}")
            return 1
        names = dict(
            db.execute(
                select(CreatorProfile.id, CreatorProfile.display_name).where(
                    CreatorProfile.id.in_(pool.creator_ids)
                )
            ).all()
        )
        print(
            f"campaign {pool.campaign_id}: {len(pool.candidates)} candidates of "
            f"{pool.searched} searched; {pool.excluded} excluded by {pool.rule_version}; "
            f"{pool.review} carry a REVIEW flag; vectors {pool.campaign_representation_version} "
            f"vs {pool.representation_version}"
        )
        print(f"{'rank':>4}  {'cosine':>6}  status           creator")
        for c in pool.candidates[: args.show]:
            print(
                f"{c.rank:>4}  {c.semantic_score:6.3f}  {c.eligibility_status.value:<15}  "
                f"{names.get(c.creator_id, c.creator_id)}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
