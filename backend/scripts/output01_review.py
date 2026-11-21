"""Output01 review loop (adapted from Mohit's scripts/output01_review.py).

    cd backend
    python -m scripts.output01_review export --model-id <output01 model_versions.id> \
        --csv ../.local/review/output01_2026-11-21.csv [--below 0.6] [--limit 100]
    python -m scripts.output01_review import --csv ../.local/review/output01_2026-11-21.csv \
        --reviewer-id <users.id>

Uses DATABASE_URL (the app setting). Export writes low-confidence current Output01 rows that
nobody has labelled, with the caption revision (input_hash) the reviewer sees. Fill the
correction_* columns (ids from GET /api/v1/taxonomy; lists as JSON or ';'-separated) and import:
each correction becomes a REVIEWER human label for exactly that caption revision; rows whose
caption changed since the export are refused.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from uuid import UUID

import app.models  # noqa: F401  (registers every mapper)
from app.database.session import SessionLocal
from app.services.content_review import ContentReviewService


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["export", "import"])
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--model-id", type=UUID)
    parser.add_argument("--reviewer-id", type=UUID)
    parser.add_argument("--below", type=float, default=0.6)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    with SessionLocal() as db:
        service = ContentReviewService(db)
        if args.command == "export":
            if not args.model_id:
                parser.error("--model-id is required for export")
            result = service.export(args.model_id, args.csv, below=args.below, limit=args.limit)
        else:
            if not args.reviewer_id:
                parser.error("--reviewer-id is required for import")
            result = service.import_corrections(args.csv, args.reviewer_id)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
