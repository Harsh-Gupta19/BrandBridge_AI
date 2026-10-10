"""Import a saved Bluesky payload using the root .env database configuration."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--creator-id", type=UUID, required=True)
    parser.add_argument(
        "--payload",
        type=Path,
        required=True,
        help="JSON path, relative to the project root or absolute.",
    )
    args = parser.parse_args()
    path = args.payload if args.payload.is_absolute() else BACKEND_ROOT.parent / args.payload
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object.")
    except (OSError, ValueError):
        parser.error("Payload must be a readable JSON object.")
    sys.path.insert(0, str(BACKEND_ROOT))
    from sqlalchemy.exc import SQLAlchemyError

    import app.models  # noqa: F401
    from app.adapters.bluesky.social_data_adapter import persist_bluesky_combined
    from app.database.session import SessionLocal

    try:
        with SessionLocal() as db:
            result = persist_bluesky_combined(db, creator_id=args.creator_id, payload=payload)
    except ValueError as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    except SQLAlchemyError:
        parser.exit(1, "Database import failed. Check DATABASE_URL and migrations.\n")
    print("Import committed:")
    print(json.dumps(asdict(result), default=str, indent=2))


if __name__ == "__main__":
    main()
