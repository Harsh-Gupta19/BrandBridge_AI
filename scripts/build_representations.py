"""Embed creators with sentence-transformers and write creator_representations.

    python scripts/build_representations.py                      # every creator
    python scripts/build_representations.py --creator <uuid> ... # some creators
    python scripts/build_representations.py --limit 50           # a quick trial
    python scripts/build_representations.py --force              # re-embed even if current

Needs `pip install -r backend/requirements-ml.txt` (sentence-transformers downloads the
EMBEDDING_MODEL_NAME model, default intfloat/multilingual-e5-small, ~470 MB, on first use).
Uses DATABASE_URL from the root .env. Commits after every batch, so a stopped run keeps what
it embedded. Re-running is cheap: a creator whose text and model are unchanged is skipped.
"""

from __future__ import annotations

import argparse
import logging
import os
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
from app.core.config import settings  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.repositories.creator_repo import CreatorRepository  # noqa: E402
from app.services.language_id import load_fasttext  # noqa: E402
from app.services.representation import RepresentationService  # noqa: E402

# Where models are cached: the Hugging Face cache (HF_HOME in the ML container) or ~/.cache.
MODEL_CACHE = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "brandbridge"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--creator", action="append", type=UUID, default=[], help="creator id")
    parser.add_argument("--limit", type=int, default=None, help="only the first N creators")
    parser.add_argument("--batch-size", type=int, default=settings.embedding_batch_size)
    parser.add_argument("--force", action="store_true", help="re-embed current rows too")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    try:
        encoder = get_encoder()
    except EncoderUnavailableError as exc:
        print(f"ERROR {exc}")
        return 1
    print(f"encoder {encoder.name} ({encoder.dimensions} dimensions)")
    language_model = load_fasttext(MODEL_CACHE)
    print(f"language id: {'fastText lid.176' if language_model else 'script rules only'}")

    with SessionLocal() as db:
        ids: list[UUID] | None = list(args.creator) or None
        if ids is None and args.limit:
            ids = [p.id for p in CreatorRepository(db).list_profiles(None)[: args.limit]]
        started = time.perf_counter()
        report = RepresentationService(db, encoder, language_model).rebuild(
            ids, batch_size=args.batch_size, force=args.force
        )
        print(f"{report.summary} in {time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
