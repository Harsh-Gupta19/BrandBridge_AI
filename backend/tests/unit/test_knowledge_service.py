"""KnowledgeService + DocumentRepository on SQLite with a fake encoder (no model, no
network): happy path, unchanged chunks reuse their vectors, NoTextLayer -> FAILED, encoder
unavailable -> NULL embeddings + READY, then embed_pending fills them.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.ai.embeddings.search_encoder import EncoderUnavailable
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.user import User
from app.repositories.document_repo import DocumentRepository
from app.services.knowledge import (
    FAILED,
    NO_TEXT_LAYER,
    READY,
    KnowledgeService,
    detect_language,
    file_path,
)
from tests.support.rag_pdf import make_pdf


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


class FakeEncoder:
    revision = "fake-rev-1"

    def __init__(self, *, available: bool = True):
        self.available = available
        self.embedded: list[str] = []

    def count_tokens(self, text: str) -> int:
        return math.ceil(len(text.split()) * 1.3)

    def passages(self, texts: list[str]) -> np.ndarray:
        if not self.available:
            raise EncoderUnavailable("no model")
        self.embedded.extend(texts)
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        for i, text in enumerate(texts):
            vectors[i, sum(map(ord, text)) % 384] = 1.0
        return vectors


SECTIONS = [
    ["Overview", *(f"Sentence {i} says the millet bar keeps its crunch in humid weather "
                   f"and travels well on long commutes." for i in range(30))],
    ["Storage:", "Keep the bars in a cool, dry place away from direct sunlight at all times.",
     "2. Usage", "Eat one bar before a workout or as an evening snack with tea."],
]


@pytest.fixture()
def db(tmp_path) -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f"))

    names = {"users", "brand_profiles", "brand_products", "campaigns", "documents",
             "document_chunks"}
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items()
                                             if n in names])
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


def _document(db: Session, tmp_path: Path, pages: list[list[str]] | None = None,
              *, data: bytes | None = None) -> Document:
    user = User(id=uuid4(), email=f"{uuid4().hex[:8]}@aurum.in", hashed_password="x")
    brand = BrandProfile(id=uuid4(), user_id=user.id, brand_name=f"Aurum {uuid4().hex[:6]}")
    db.add_all([user, brand])
    db.flush()
    path = tmp_path / f"{uuid4()}.pdf"
    path.write_bytes(data if data is not None else make_pdf(pages or SECTIONS))
    document = Document(
        id=uuid4(), owner_type="BRAND", owner_id=brand.id, brand_profile_id=brand.id,
        document_type="PRODUCT_SHEET", visibility="SHARED_WITH_CREATORS",
        title="Aurum Millet Bar", filename=path.name, storage_uri=path.as_uri(),
        mime_type="application/pdf", checksum=uuid4().hex, uploaded_by=user.id,
        ingest_status="PENDING",
    )
    DocumentRepository(db).add(document)
    db.commit()
    return document


def _chunks(db: Session, document: Document) -> list[DocumentChunk]:
    db.expire_all()
    stmt = (select(DocumentChunk).where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.chunk_index))
    return list(db.execute(stmt).scalars())


def test_ingest_happy_path_stores_chunks_vectors_and_ready(db, tmp_path):
    document = _document(db, tmp_path)
    encoder = FakeEncoder()
    result = KnowledgeService(db, encoder).ingest(document.id)

    assert result.status == READY and result.chunks > 1
    assert result.embedded == result.chunks and result.pending == 0
    db.refresh(document)
    assert document.ingest_status == READY and document.ingest_error is None
    assert document.page_count == 2 and document.language == "en"
    chunks = _chunks(db, document)
    assert len(chunks) == result.chunks
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    for c in chunks:
        assert c.embedding is not None and len(c.embedding) == 384
        assert c.encoder_revision == "fake-rev-1" and c.embedding_role == "passage"
        assert c.page_number == c.page_from and c.page_to >= c.page_from
        assert c.text_sha256 and c.token_count <= 380
        assert c.chunk_text.startswith("Aurum Millet Bar")
    assert chunks[0].section_title == "Overview"
    # "Storage" + "2. Usage" are short, so they merge into the previous section's last chunk.
    last = chunks[-1]
    assert "Keep the bars in a cool, dry place" in last.chunk_text and last.page_to == 2


def test_reingest_reuses_vectors_of_unchanged_chunks(db, tmp_path):
    document = _document(db, tmp_path)
    encoder = FakeEncoder()
    service = KnowledgeService(db, encoder)
    first = service.ingest(document.id)
    before = {c.text_sha256: list(c.embedding) for c in _chunks(db, document)}

    encoder.embedded.clear()
    second = service.ingest(document.id)
    assert second.status == READY and second.chunks == first.chunks
    assert encoder.embedded == []  # nothing re-embedded
    assert second.embedded == 0 and second.reused == first.chunks
    after = {c.text_sha256: list(c.embedding) for c in _chunks(db, document)}
    assert after == before

    # Change one section: only its chunks are embedded again.
    changed = [SECTIONS[0], ["Storage:", "Keep the bars in the fridge after opening.",
                             "2. Usage", "Eat one bar before a workout or as an evening "
                             "snack with tea."]]
    Path(file_path(document.storage_uri)).write_bytes(make_pdf(changed))
    third = service.ingest(document.id)
    assert 0 < third.embedded < third.chunks and third.reused == third.chunks - third.embedded


def test_no_text_layer_marks_the_document_failed(db, tmp_path):
    document = _document(db, tmp_path, data=make_pdf([[], []]))
    result = KnowledgeService(db, FakeEncoder()).ingest(document.id)
    assert result.status == FAILED and result.error == NO_TEXT_LAYER
    db.refresh(document)
    assert document.ingest_status == FAILED and document.ingest_error == NO_TEXT_LAYER
    assert _chunks(db, document) == []


def test_other_errors_fail_with_a_short_message(db, tmp_path):
    document = _document(db, tmp_path)
    Path(file_path(document.storage_uri)).unlink()  # the stored file went missing
    result = KnowledgeService(db, FakeEncoder()).ingest(document.id)
    assert result.status == FAILED
    assert result.error == "ingestion failed (FileNotFoundError)"


def test_encoder_unavailable_stores_null_embeddings_ready_then_embed_pending(db, tmp_path):
    document = _document(db, tmp_path)
    result = KnowledgeService(db, FakeEncoder(available=False)).ingest(document.id)
    assert result.status == READY and result.pending == result.chunks > 0
    chunks = _chunks(db, document)
    assert all(c.embedding is None for c in chunks)
    assert all(c.chunk_metadata == {"embedding": "pending"} for c in chunks)

    filled = KnowledgeService(db, FakeEncoder()).embed_pending(limit=1000)
    assert filled == len(chunks)
    chunks = _chunks(db, document)
    assert all(c.embedding is not None and c.encoder_revision == "fake-rev-1" for c in chunks)
    assert all("embedding" not in c.chunk_metadata for c in chunks)


def test_no_encoder_at_all_estimates_tokens_and_leaves_vectors_pending(db, tmp_path):
    document = _document(db, tmp_path)
    result = KnowledgeService(db, None).ingest(document.id)
    assert result.status == READY and result.pending == result.chunks
    assert all(c.chunk_metadata == {"embedding": "pending", "token_count": "estimated"}
               for c in _chunks(db, document))


def test_repository_status_and_checksum_lookup(db, tmp_path):
    document = _document(db, tmp_path)
    repo = DocumentRepository(db)
    repo.set_status(document.id, FAILED, "no text layer")
    db.commit()
    db.refresh(document)
    assert (document.ingest_status, document.ingest_error) == (FAILED, "no text layer")
    assert repo.find_by_checksum(document.brand_profile_id, document.checksum).id == document.id
    assert repo.find_by_checksum(document.brand_profile_id, "other") is None
    assert [d.id for d in repo.list_for_brand(document.brand_profile_id)] == [document.id]
    assert repo.ids_with_status([FAILED]) == [document.id]


def test_language_heuristic():
    assert detect_language("Keep the bars dry.") == "en"
    assert detect_language("बार को सूखी जगह पर रखें और धूप से बचाएं") == "hi"
    assert detect_language("Bar ko sukhi jagah pe rakho") == "en"  # Hinglish in Latin script
    assert detect_language("12345") is None


# ---- Data Studio guideline import (fixture only; no real export yet) ------------------

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "rag" / "data_studio_export.json"


def _aurum(db: Session) -> BrandProfile:
    user = User(id=uuid4(), email="team@aurumfoods.in", hashed_password="x")
    brand = BrandProfile(id=uuid4(), user_id=user.id, brand_name="Aurum Foods")
    db.add_all([user, brand])
    db.commit()
    return brand


def test_import_guidelines_from_the_two_entry_fixture(db, tmp_path):
    import json

    from scripts.import_guidelines import import_export

    brand = _aurum(db)
    export = json.loads(FIXTURE.read_text(encoding="utf-8"))
    out = tmp_path / "rag_eval" / "guideline_questions.json"
    report = import_export(db, export, uploads_dir=tmp_path / "uploads", out_path=out,
                           encoder=FakeEncoder())

    assert (report.guidelines, report.created, report.reused) == (2, 1, 0)
    assert report.unmatched == ["fx-guide-2: Brand Not In The Database"]  # never created
    assert dict(report.ingested) == {READY: 1}
    document = db.execute(select(Document)).scalar_one()
    assert (document.brand_profile_id, document.uploaded_by) == (brand.id, brand.user_id)
    assert (document.document_type, document.visibility, document.mime_type) == (
        "GUIDELINE", "INTERNAL", "text/plain")
    assert document.title == "Aurum creator guidelines" and document.ingest_status == READY
    stored = file_path(document.storage_uri)
    assert stored == tmp_path / "uploads" / "guidelines" / f"{document.id}.txt"
    assert "Label every paid post with #ad" in stored.read_text(encoding="utf-8")
    sections = {c.section_title for c in _chunks(db, document)}
    assert "Disclosure" in sections or "Aurum creator guidelines" in sections

    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["guideline_questions"] == [
        {"question": "How must paid posts be disclosed?",
         "expected_answer": "With #ad and the Paid partnership label.",
         "document_id": str(document.id), "brand": "  aurum foods ", "author": "Fixture Author",
         "guideline_id": "fx-guide-1"},
        {"question": "Can creators use filters?", "expected_answer": "NOT_COVERED",
         "document_id": str(document.id), "brand": "  aurum foods ", "author": "Fixture Author",
         "guideline_id": "fx-guide-1"},
        {"question": "Is this brand matched?", "expected_answer": "No.", "document_id": None,
         "brand": "Brand Not In The Database", "author": "Fixture Author",
         "guideline_id": "fx-guide-2"},
    ]
    assert written["rag_questions"] == export["rag_questions"]  # copied unchanged

    again = import_export(db, export, uploads_dir=tmp_path / "uploads", out_path=out,
                          encoder=FakeEncoder())
    assert (again.created, again.reused, dict(again.ingested)) == (0, 1, {})
    assert db.execute(select(func.count()).select_from(Document)).scalar_one() == 1


def test_import_skips_sample_records_and_dry_run_writes_nothing(db, tmp_path):
    import json

    from scripts.import_guidelines import import_export

    _aurum(db)
    export = json.loads(FIXTURE.read_text(encoding="utf-8"))
    export["guidelines"][0]["sample"] = True
    out = tmp_path / "questions.json"
    report = import_export(db, export, uploads_dir=tmp_path / "uploads", out_path=out,
                           encoder=FakeEncoder(), dry_run=True)
    assert report.samples_skipped == 1 and report.guidelines == 1 and report.created == 0
    assert not out.exists() and not (tmp_path / "uploads").exists()
    assert db.execute(select(func.count()).select_from(Document)).scalar_one() == 0
