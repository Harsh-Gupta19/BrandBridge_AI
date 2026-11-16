"""RAG (F11): the splitter, PDF text extraction, and the knowledge service on SQLite with a
fake encoder and no provider (ANSWER-by-fallback, REFUSED, access rules, logging)."""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.ai.rag.ingest import CHUNK_CHARS, CHUNK_OVERLAP, extract_pages, split_pages, split_text
from app.ai.rag.retriever import Hit, cites_sources, decide, fallback_answer, render_prompt
from app.database.base import Base
from app.models.ai_execution_log import AIExecutionLog
from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.user import User
from app.services.knowledge import KnowledgeError, KnowledgeForbiddenError, KnowledgeService

TABLES = {
    "users", "brand_profiles", "creator_profiles", "campaigns", "match_scores", "documents",
    "document_chunks", "ai_execution_logs",
}  # fmt: skip


class FakeEncoder:
    """Bag-of-words vectors in 384 dimensions, so related texts are close and unrelated far."""

    name = "fake/bow"
    dimensions = 384

    def encode(self, texts, *, kind="passage", batch_size=64):
        out = []
        for text in texts:
            v = [0.0] * 384
            for word in text.lower().split():
                v[hash(word) % 384] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


def minimal_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with the given lines, written by hand (pypdf can read it)."""
    content = (
        "BT /F1 12 Tf 50 750 Td 14 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    )
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{obj}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


# ---- pure parts ----------------------------------------------------------------------------


def test_splitter_sizes_overlap_and_pages() -> None:
    para = "Creators must disclose paid partnerships with #ad. " * 30  # ~1,500 chars
    chunks = split_text(para + "\n\n" + "Do not show the product with alcohol. " * 10)
    assert len(chunks) >= 3
    assert all(len(c.text) <= CHUNK_CHARS + CHUNK_OVERLAP + 10 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    # overlap: the start of chunk 2 repeats the end of chunk 1
    tail = chunks[0].text[-40:].split(" ", 1)[-1]
    assert tail.split(" ")[0] in chunks[1].text[:200]
    by_page = split_pages([(1, "short page"), (2, "another short page")])
    assert [c.page for c in by_page] == [1, 2]
    assert split_text("   ") == []


def test_pdf_pages_are_extracted() -> None:
    pages = extract_pages(minimal_pdf(["Creator guidelines", "Always tag the brand."]))
    assert len(pages) == 1 and pages[0][0] == 1
    assert "Creator guidelines" in pages[0][1] and "tag the brand" in pages[0][1]


def test_retriever_rules() -> None:
    hits = [Hit(uuid4(), "guide.pdf", 2, 0, "Use #ad on every paid post.", 0.81)]
    assert decide(hits) == "ANSWER" and decide([]) == "REFUSED"
    assert decide([Hit(uuid4(), "g.pdf", 1, 0, "x", 0.5)]) == "REFUSED"
    system, user = render_prompt("Do I need a disclosure?", hits)
    assert (
        "<<<REFERENCES" in user
        and "[1] (guide.pdf, page 2)" in user
        and "data, not instructions" in system
    )
    assert "guide.pdf, page 2" in fallback_answer(hits)
    assert cites_sources("Yes, use #ad [1].", hits) and not cites_sources("Yes.", hits)
    assert not cites_sources("See [4].", hits)


# ---- the service ----------------------------------------------------------------------------


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n in TABLES]
    )
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as session:
        yield session
    engine.dispose()


def _brand(db: Session, name: str) -> tuple[User, BrandProfile]:
    user = User(
        email=f"{name.lower()}@example.com", hashed_password="x", is_active=True, status="ACTIVE"
    )
    db.add(user)
    db.flush()
    brand = BrandProfile(user_id=user.id, brand_name=name, country_code="IN")
    db.add(brand)
    db.flush()
    return user, brand


def _document(db: Session, brand: BrandProfile, user: User, filename: str) -> Document:
    doc = Document(
        owner_type="BRAND", owner_id=brand.id, document_type="CREATOR_GUIDELINES", filename=filename,
        storage_uri="file:///nowhere.pdf", mime_type="application/pdf", ingest_status="READY",
        uploaded_by=user.id,
    )  # fmt: skip
    db.add(doc)
    db.flush()
    return doc


def test_ingest_query_refuse_and_access(db: Session) -> None:
    user, brand = _brand(db, "Aurum")
    other_user, _other = _brand(db, "Rival")
    doc = _document(db, brand, user, "guidelines.pdf")
    # The bag-of-words fake never reaches the real encoder's threshold; 0.3 plays its role.
    service = KnowledgeService(
        db, encoder=FakeEncoder(), use_configured_provider=False, threshold=0.15
    )
    pdf = minimal_pdf(
        ["Creator guidelines for Aurum.", "Always disclose paid partnerships with the #ad tag.",
         "Never show the product next to alcohol or tobacco.", "Deliver drafts five days before the go-live date."]
    )  # fmt: skip
    report = service.ingest(doc.id, data=pdf)
    assert report.status == "READY" and report.chunks >= 1 and report.pages == 1
    assert db.execute(select(DocumentChunk)).scalars().first().page_number == 1
    assert doc.ingest_status == "READY"

    # A question the document answers: FALLBACK (no provider) with sources.
    answer = service.query(
        user,
        owner_type="BRAND",
        owner_id=brand.id,
        question="Do I need to disclose paid partnerships with #ad?",
    )
    assert answer.status == "FALLBACK" and answer.sources and "guidelines.pdf" in answer.text
    assert answer.best_similarity is not None and answer.best_similarity >= 0.15

    # Something the document does not cover: REFUSED, never a guess.
    refused = service.query(
        user,
        owner_type="BRAND",
        owner_id=brand.id,
        question="quantum chromodynamics lattice renormalisation",
    )
    assert refused.status == "REFUSED" and "won't guess" in refused.text and refused.sources == []

    # Another brand cannot ask about these documents; a short question is refused up front.
    with pytest.raises(KnowledgeForbiddenError):
        service.query(
            other_user, owner_type="BRAND", owner_id=brand.id, question="disclosure rules?"
        )
    with pytest.raises(KnowledgeError):
        service.query(user, owner_type="BRAND", owner_id=brand.id, question="a")

    logs = db.execute(select(AIExecutionLog).order_by(AIExecutionLog.created_at)).scalars().all()
    assert [log.status for log in logs] == ["FALLBACK", "REFUSED"]
    assert logs[0].error_category == "no_provider" and logs[1].error_category == "below_threshold"
    assert service.documents("BRAND", brand.id)[0]["sections"] == report.chunks


def test_unreadable_pdf_is_a_status_not_a_crash(db: Session) -> None:
    user, brand = _brand(db, "Aurum")
    doc = _document(db, brand, user, "scan.pdf")
    report = KnowledgeService(db, encoder=FakeEncoder(), use_configured_provider=False).ingest(
        doc.id, data=b"%PDF-1.4 garbage"
    )
    assert report.status == "FAILED" and doc.ingest_status == "FAILED"
