"""Chunk and embed uploaded documents that have no chunks yet (RAG backfill, F11).

    python scripts/ingest_documents.py              # every READY / PENDING document
    python scripts/ingest_documents.py --document <uuid> --force

Needs the encoder (ML container). Uses DATABASE_URL from the root .env. Commits per document.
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
from app.ai.embeddings.encoder import EncoderUnavailableError, get_encoder  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.repositories.knowledge_repo import KnowledgeRepository  # noqa: E402
from app.services.knowledge import KnowledgeService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--document", action="append", type=UUID, default=[])
    parser.add_argument("--force", action="store_true", help="re-ingest documents with chunks")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        encoder = get_encoder()
    except EncoderUnavailableError as exc:
        print(f"ERROR {exc}")
        return 1
    with SessionLocal() as db:
        repo = KnowledgeRepository(db)
        service = KnowledgeService(db, encoder=encoder, use_configured_provider=False)
        stmt = select(Document).order_by(Document.created_at)
        if args.document:
            stmt = stmt.where(Document.id.in_(args.document))
        else:
            stmt = stmt.where(Document.ingest_status.in_(["READY", "PENDING", "PROCESSING"]))
        done = skipped = failed = 0
        for document in db.execute(stmt).scalars().all():
            if not args.force and repo.chunk_count(document.id):
                skipped += 1
                continue
            try:
                report = service.ingest(document.id)
            except Exception as exc:  # noqa: BLE001 - keep going, report at the end
                db.rollback()
                failed += 1
                print(f"FAILED {document.id} {document.filename}: {exc}")
                continue
            if report.status == "READY":
                done += 1
                print(f"ok {document.filename}: {report.pages} pages, {report.chunks} chunks")
            else:
                failed += 1
                print(f"{report.status} {document.filename}: {report.error}")
        print(f"ingested {done}, skipped {skipped} (already chunked), failed {failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
