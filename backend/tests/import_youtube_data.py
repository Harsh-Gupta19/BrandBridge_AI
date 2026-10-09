"""Import saved YouTube data through the backend adapter."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--creator-id", type=UUID, required=True, help="Existing creator profile UUID."
    )
    parser.add_argument(
        "--payload",
        type=Path,
        required=True,
        help="Combined YouTube JSON file; relative paths start at the project root.",
    )
    args = parser.parse_args()
    payload_path = args.payload
    if not payload_path.is_absolute():
        payload_path = PROJECT_ROOT / payload_path
    try:
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        parser.error("Payload must be a readable, valid JSON file.")
    if not isinstance(payload, dict):
        parser.error("Payload must be a JSON object.")

    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))

    from sqlalchemy.exc import SQLAlchemyError

    import app.models  # noqa: F401
    from app.adapters.youtube.social_data_adapter import persist_youtube_combined
    from app.database.session import SessionLocal

    try:
        with SessionLocal() as db:
            result = persist_youtube_combined(
                db, creator_id=args.creator_id, payload=payload
            )
    except ValueError as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    except SQLAlchemyError:
        parser.exit(1, "Database operation failed. Check DATABASE_URL and migrations.\n")

    print("Import committed:")
    print(json.dumps(asdict(result), default=str, indent=2))


if __name__ == "__main__":
    main()
