"""Load the project documents (final report PDF + project FAQ) for the public project
assistant into documents / document_chunks.

Each file becomes one documents row with:
    document_type = OTHER, owner_type = PROJECT, owner_id = PROJECT_OWNER_ID (a fixed
    made-up UUID; owner_id has no foreign key), brand_profile_id / product_id / campaign_id
    = NULL, visibility = INTERNAL, uploaded_by = --uploaded-by (a real users.id).
Brand and creator scopes can never see these rows (no brand, no product, no campaign); only
ProjectScope (PROJECT_DOC_IDS) can.

Idempotent: a file whose sha256 is already stored for owner_type PROJECT is not inserted
again (the (brand_profile_id, checksum) unique constraint does not apply when the brand is
NULL, so this script checks itself). ``--replace`` deletes older PROJECT documents with the
same title (a new version of the report) after the new one is READY.

Chunks on the report's "Contents", "List of figures" and "List of tables" pages are deleted
after ingestion: they are lists of headings with page numbers that would match almost every
keyword query.

Run from backend/ (the E5 encoder is used when SEARCH_MODEL_PATH is set; vectors are stored
even though the Azure API retrieves keyword-only):

    python -m scripts.load_project_docs --db rag-work --uploaded-by <users.id> --dry-run
    python -m scripts.load_project_docs --db rag-work --uploaded-by <users.id>
    python -m scripts.load_project_docs --db supabase --confirm-supabase --uploaded-by <users.id>

Default files: <BB_DATA>/project_docs/BrandBridge_AI_Final_Project_Report.pdf (the PDF is not
committed) and docs/project_assistant/BrandBridge_Project_FAQ.md in the repo (override with
--report / --faq).
Prints the document ids to put in PROJECT_DOC_IDS.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path
from uuid import UUID, uuid4

from scripts._db import DATABASES, use_database, use_supabase

PROJECT_OWNER_TYPE = "PROJECT"
PROJECT_OWNER_ID = UUID("00000000-0000-0000-0000-00000000b2b2")
REPORT_TITLE = "BrandBridge AI — Final project report"
FAQ_TITLE = "BrandBridge AI — Project FAQ"
LIST_PAGE_HEADINGS = re.compile(r"^\s*(Contents|List of figures|List of tables)\s*$",
                                re.IGNORECASE | re.MULTILINE)


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Load the project report and FAQ into RAG tables.")
    p.add_argument("--db", required=True, choices=[*sorted(DATABASES), "supabase"])
    p.add_argument("--confirm-supabase", action="store_true")
    p.add_argument("--uploaded-by", type=UUID, required=True,
                   help="users.id of a team account (documents.uploaded_by has a foreign key)")
    p.add_argument("--report", type=Path, help="report PDF (default: BB_DATA/project_docs/…)")
    p.add_argument("--faq", type=Path, help="FAQ markdown (default: docs/project_assistant/…)")
    p.add_argument("--replace", action="store_true",
                   help="delete older PROJECT documents with the same title once the new one is READY")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def _list_pages(pdf: Path) -> set[int]:
    """1-based page numbers whose text starts a Contents / List of figures / tables page,
    plus the continuation pages up to the next page that doesn't look like a list."""
    from pypdf import PdfReader

    pages: set[int] = set()
    in_list = False
    for number, page in enumerate(PdfReader(pdf).pages, start=1):
        text = page.extract_text() or ""
        head = "\n".join(text.splitlines()[:4])
        dotted = len(re.findall(r"\.{5,}\s*\d+\s*$", text, re.MULTILINE))
        if LIST_PAGE_HEADINGS.search(head):
            in_list = True
        elif in_list and dotted < 5:
            in_list = False
        if in_list:
            pages.add(number)
        if number > 20:  # the lists are at the front
            break
    return pages


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _args()
    if args.db == "supabase":
        if not (args.dry_run or args.confirm_supabase):
            print("--db supabase writes the shared database: add --confirm-supabase (or --dry-run).")
            return 2
        target = use_supabase()
    else:
        target = use_database(args.db)

    from pypdf import PdfReader
    from sqlalchemy import delete, select

    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.models.document import Document
    from app.models.document_chunk import DocumentChunk
    from app.models.user import User
    from app.services.knowledge import PENDING, READY, KnowledgeService, default_encoder

    root = Path(settings.bb_data) / "project_docs"
    repo_docs = Path(__file__).resolve().parents[2] / "docs" / "project_assistant"
    report = args.report or root / "BrandBridge_AI_Final_Project_Report.pdf"
    faq = args.faq or repo_docs / "BrandBridge_Project_FAQ.md"
    files = [(report, REPORT_TITLE, "application/pdf"), (faq, FAQ_TITLE, "text/markdown")]
    for path, _, _ in files:
        if not path.is_file():
            print(f"missing file: {path}")
            return 2

    db = SessionLocal()
    if db.get(User, args.uploaded_by) is None:
        print("--uploaded-by is not a users.id in this database")
        return 2
    print(f"database={target} {'DRY RUN' if args.dry_run else ''}".rstrip())

    service = KnowledgeService(db, default_encoder())
    ready_ids: list[UUID] = []
    for path, title, mime in files:
        data = path.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        found = db.execute(select(Document).where(
            Document.owner_type == PROJECT_OWNER_TYPE, Document.checksum == checksum)
        ).scalars().first()
        if found is not None and found.ingest_status == READY:
            print(f"{path.name}: already stored and READY id={found.id}")
            ready_ids.append(found.id)
            continue
        if args.dry_run:
            print(f"{path.name}: would {'re-ingest' if found else 'insert and ingest'} "
                  f"(sha256 {checksum[:12]}…)")
            continue
        document = found or Document(
            id=uuid4(), owner_type=PROJECT_OWNER_TYPE, owner_id=PROJECT_OWNER_ID,
            brand_profile_id=None, product_id=None, campaign_id=None,
            document_type="OTHER", visibility="INTERNAL", title=title,
            filename=path.name[:255], storage_uri=path.resolve().as_uri(), mime_type=mime,
            checksum=checksum,
            page_count=len(PdfReader(path).pages) if mime == "application/pdf" else 1,
            uploaded_by=args.uploaded_by, ingest_status=PENDING, language="en",
        )
        if found is None:
            service.register([document])
        result = service.ingest(document.id)
        print(f"{path.name}: {result.status} chunks={result.chunks} embedded={result.embedded} "
              f"pending={result.pending} error={result.error}")
        if result.status != READY:
            return 1
        if mime == "application/pdf":
            skip = sorted(_list_pages(path))
            if skip:
                removed = db.execute(delete(DocumentChunk).where(
                    DocumentChunk.document_id == document.id,
                    DocumentChunk.page_from >= min(skip), DocumentChunk.page_to <= max(skip))
                ).rowcount
                db.commit()
                print(f"  removed {removed} chunks on list pages {skip[0]}–{skip[-1]}")
        ready_ids.append(document.id)
        if args.replace:
            old = db.execute(select(Document.id).where(
                Document.owner_type == PROJECT_OWNER_TYPE, Document.title == title,
                Document.id != document.id)).scalars().all()
            if old:
                db.execute(delete(DocumentChunk).where(DocumentChunk.document_id.in_(old)))
                db.execute(delete(Document).where(Document.id.in_(old)))
                db.commit()
                print(f"  replaced {len(old)} older version(s) of '{title}'")

    if ready_ids:
        print("\nPROJECT_DOC_IDS=" + ",".join(str(i) for i in ready_ids))
        counts = {str(i): len(db.execute(select(DocumentChunk.id).where(
            DocumentChunk.document_id == i)).all()) for i in ready_ids}
        print(f"chunks per document: {counts}")
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
