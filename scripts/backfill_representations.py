"""Build product and campaign vectors for rows that exist already (Build Manual v1.2, F5b).

    python scripts/backfill_representations.py --kind product              # active products
    python scripts/backfill_representations.py --kind campaign             # PUBLISHED campaigns
    python scripts/backfill_representations.py --kind all --status READY   # another status
    python scripts/backfill_representations.py --campaign <uuid> --force   # one, re-embedded

Needs the encoder (`pip install -r backend/requirements-ml.txt`), so run it in the ML container.
Uses DATABASE_URL from the root .env. Commits after every row, so a stopped run keeps what it
built; re-running is cheap, a row whose text and model are unchanged is skipped. Old rows are
never deleted (scores pin them).
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from uuid import UUID

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401  (registers every mapper)
from app.ai.embeddings.encoder import EncoderUnavailableError, get_encoder  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.enums import CampaignStatus  # noqa: E402
from app.services.campaign_representation import RepresentationBuilder  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--kind", choices=["product", "campaign", "all"], default="campaign")
    parser.add_argument(
        "--status",
        default=CampaignStatus.PUBLISHED.value,
        help="campaign status to build (default PUBLISHED); 'any' for every campaign",
    )
    parser.add_argument("--campaign", action="append", type=UUID, default=[], help="campaign id")
    parser.add_argument("--product", action="append", type=UUID, default=[], help="product id")
    parser.add_argument("--force", action="store_true", help="re-embed current rows too")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    try:
        encoder = get_encoder()
    except EncoderUnavailableError as exc:
        print(f"ERROR {exc}")
        return 1
    print(f"encoder {encoder.name} ({encoder.dimensions} dimensions)")
    status = None if args.status == "any" else CampaignStatus(args.status)

    with SessionLocal() as db:
        builder = RepresentationBuilder(db, encoder)
        started = time.perf_counter()
        if args.kind in {"product", "all"} or args.product:
            report = builder.rebuild_products(args.product or None, force=args.force)
            print(f"products: {report.summary}")
        if args.kind in {"campaign", "all"} or args.campaign:
            report = builder.rebuild_campaigns(
                args.campaign or None, status=status, force=args.force
            )
            print(f"campaigns: {report.summary}")
        print(f"done in {time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
