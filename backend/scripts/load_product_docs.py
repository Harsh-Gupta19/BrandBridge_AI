"""Load the synthetic product sheets into documents/document_chunks (RAG F2).

Reads ``<BB_DATA>/product_docs/manifest.json``. For each entry whose brand and product exist
in the database, creates a PRODUCT_SHEET document (SHARED_WITH_CREATORS, PENDING) unless the
brand already has that file (same sha256), then ingests PENDING/FAILED documents. Resumable:
READY documents are skipped unless --reingest (which re-chunks and reuses unchanged vectors).

``--db rag-work`` (local) or, from F7, ``--db supabase`` (the shared database from the root
.env; a real run also needs ``--confirm-supabase``). Either way only PRODUCT_SHEET documents
from the manifest are written, SHARED_WITH_CREATORS, owned by a brand and product that
already exist; brands, products and guideline / evaluation documents are never created.
Chunks are embedded locally, so the vectors are stored even where the API runs keyword-only.
Run from backend/:

    python -m scripts.load_product_docs --db rag-work --dry-run
    python -m scripts.load_product_docs --db rag-work --limit 20
    python -m scripts.load_product_docs --db rag-work
    python -m scripts.load_product_docs --db rag-work --brand <brand_profile_id> --reingest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path
from uuid import UUID, uuid4

from scripts._db import DATABASES, use_database, use_supabase

PROGRESS_EVERY = 25


BATCH_STATS: dict = {}  # the last run's batch counters (T5_INGEST_BATCH), for the T5 harness


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load product sheet PDFs into the RAG tables.")
    parser.add_argument("--db", required=True, choices=[*sorted(DATABASES), "supabase"],
                        help="database to write (required)")
    parser.add_argument("--confirm-supabase", action="store_true",
                        help="required with --db supabase unless --dry-run")
    parser.add_argument("--limit", type=int, help="only the first N manifest entries")
    parser.add_argument("--brand", type=UUID, help="only this brand_profile_id")
    parser.add_argument("--dry-run", action="store_true", help="no writes, just counts")
    parser.add_argument("--reingest", action="store_true",
                        help="also ingest READY documents again (unchanged vectors reused)")
    return parser.parse_args()


def _fmt_seconds(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}m{secs:02d}s"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _args()
    if args.db == "supabase":
        if not (args.dry_run or args.confirm_supabase):
            print("--db supabase writes the shared database: add --confirm-supabase "
                  "(or use --dry-run).")
            return 2
        target = use_supabase()  # before any app import: settings read DATABASE_URL
    else:
        target = use_database(args.db)

    from pypdf import PdfReader
    from sqlalchemy import func, select, text

    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.models.brand_product import BrandProduct
    from app.models.brand_profile import BrandProfile
    from app.models.document import Document
    from app.models.document_chunk import DocumentChunk
    from app.services.knowledge import FAILED, PENDING, READY, KnowledgeService, default_encoder

    root = Path(settings.bb_data)
    manifest = root / "product_docs" / "manifest.json"
    entries = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    entries.sort(key=lambda e: e["pdf_path"])
    if args.brand:
        entries = [e for e in entries if e["brand_profile_id"] == str(args.brand)]
    if args.limit is not None:
        entries = entries[: args.limit]
    print(f"database={target} manifest entries={len(entries)} "
          f"{'DRY RUN' if args.dry_run else ''}".rstrip())

    db = SessionLocal()
    brand_ids = {UUID(e["brand_profile_id"]) for e in entries}
    users = dict(db.execute(select(BrandProfile.id, BrandProfile.user_id)
                            .where(BrandProfile.id.in_(brand_ids))).all())
    products = {(brand, pid) for pid, brand in db.execute(
        select(BrandProduct.id, BrandProduct.brand_id).where(BrandProduct.brand_id.in_(brand_ids)))}
    existing = {(d.brand_profile_id, d.checksum): d for d in db.execute(
        select(Document).where(Document.brand_profile_id.in_(brand_ids))).scalars()}

    skipped: Counter[str] = Counter()
    skipped_examples: dict[str, list[str]] = {}
    new_documents: list[Document] = []
    wanted: list[UUID] = []
    for entry in entries:
        brand, product = UUID(entry["brand_profile_id"]), UUID(entry["product_id"])
        path = root / entry["pdf_path"]
        reason = None
        if brand not in users:
            reason = "brand not in database"
        elif (brand, product) not in products:
            reason = "product not in database"
        elif not path.is_file():
            reason = "PDF file missing"
        if reason:
            skipped[reason] += 1
            skipped_examples.setdefault(reason, []).append(entry["pdf_path"])
            continue
        data = path.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        found = existing.get((brand, checksum))
        if found is not None:
            wanted.append(found.id)
            continue
        document = Document(
            id=uuid4(), owner_type="BRAND", owner_id=brand, brand_profile_id=brand,
            product_id=product, document_type="PRODUCT_SHEET",
            visibility="SHARED_WITH_CREATORS", title=entry["product_name"][:255],
            filename=path.name[:255], storage_uri=path.resolve().as_uri(),
            mime_type="application/pdf", checksum=checksum,
            page_count=len(PdfReader(path).pages), uploaded_by=users[brand],
            ingest_status=PENDING,
        )
        existing[(brand, checksum)] = document
        new_documents.append(document)
        wanted.append(document.id)

    statuses = {PENDING, FAILED} | ({READY} if args.reingest else set())
    current = dict(db.execute(select(Document.id, Document.ingest_status)
                              .where(Document.id.in_(wanted))).all())
    to_ingest = [i for i in wanted
                 if current.get(i, PENDING) in statuses]  # new rows are PENDING
    print(f"new documents={len(new_documents)} already stored={len(wanted) - len(new_documents)} "
          f"to ingest={len(to_ingest)} skipped={sum(skipped.values())}")
    for reason, count in skipped.items():
        print(f"  skipped: {reason}: {count} (e.g. {skipped_examples[reason][:3]})")
    if args.dry_run:
        by_status = Counter(current.values())
        print(f"dry run: stored documents by status {dict(by_status)}; nothing written")
        db.close()
        return 0

    service = KnowledgeService(db, default_encoder())
    if new_documents:
        service.register(new_documents)

    started = time.perf_counter()
    outcomes: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    chunks = embedded = reused = pending = 0
    # T5_INGEST_BATCH / T5_INGEST_BULKWRITE: groups of T5_INGEST_GROUP documents through
    # ingest_many (one embedding pass per group; one commit per group with bulk writes).
    grouped = settings.t5_ingest_batch or settings.t5_ingest_bulkwrite
    size = max(1, settings.t5_ingest_group) if grouped else 1
    global BATCH_STATS
    BATCH_STATS = service.batch_stats
    results = (r for start in range(0, len(to_ingest), size)
               for r in (service.ingest_many(to_ingest[start:start + size]) if grouped
                         else [service.ingest(to_ingest[start])]))
    for done, result in enumerate(results, start=1):
        outcomes[result.status] += 1
        if result.error:
            failures[result.error] += 1
        chunks += result.chunks
        embedded += result.embedded
        reused += result.reused
        pending += result.pending
        if done % PROGRESS_EVERY == 0 or done == len(to_ingest):
            elapsed = time.perf_counter() - started
            eta = elapsed / done * (len(to_ingest) - done)
            print(f"  {done}/{len(to_ingest)} documents, {chunks} chunks, "
                  f"elapsed {_fmt_seconds(elapsed)}, ETA {_fmt_seconds(eta)}", flush=True)
    elapsed = time.perf_counter() - started

    null_embeddings = db.execute(select(func.count()).select_from(DocumentChunk)
                                 .where(DocumentChunk.embedding.is_(None))).scalar_one()
    size = db.execute(text("select pg_size_pretty(pg_total_relation_size('document_chunks'))")
                      ).scalar_one()
    totals = dict(db.execute(select(Document.ingest_status, func.count())
                             .group_by(Document.ingest_status)).all())
    db.close()

    print("\n==== summary")
    print(f"created documents={len(new_documents)} ingested={len(to_ingest)} "
          f"READY={outcomes[READY]} FAILED={outcomes[FAILED]}")
    for reason, count in failures.items():
        print(f"  failed: {reason}: {count}")
    print(f"skipped entries={sum(skipped.values())}"
          + "".join(f"; {r}: {c}" for r, c in skipped.items()))
    print(f"chunks written={chunks} embedded={embedded} reused={reused} pending={pending}")
    print(f"NULL embeddings in document_chunks={null_embeddings}")
    rate = embedded / elapsed if elapsed and embedded else 0
    print(f"time={_fmt_seconds(elapsed)} chunks/second (embedded)={rate:.1f}")
    print(f"documents by status (whole table)={totals}")
    print(f"pg_total_relation_size(document_chunks)={size}")
    return 1 if outcomes[FAILED] else 0


if __name__ == "__main__":
    sys.exit(main())
