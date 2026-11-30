"""AI sample guidelines in Ask (R8, B2) without a database: the flag decides whether both
retrieval paths leave AI_SAMPLE chunks out, the public answer labels a cited sample (model,
extractive fallback, search-only) and never a NOT_COVERED answer, the brand's own document list
never shows a sample. Postgres behaviour: tests/integration/test_rag_samples_pg.py."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.ai.rag import samples
from app.ai.rag.scope import BrandScope, CreatorScope, GlobalScope
from app.core.config import settings
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.chunk_search_repo import NOT_A_SAMPLE, ChunkRow, ChunkSearchRepository
from app.services import knowledge_api
from app.services.knowledge_answer import KnowledgeAnswer


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


# ---- the label ----------------------------------------------------------------------------------


def test_the_label_names_the_brand_once_and_nothing_without_one():
    assert samples.disclaimer(["Aurum"]) == (
        "Based on a sample guideline written by BrandBridge AI. Not issued by Aurum.")
    assert samples.disclaimer(["Aurum", "Aurum", "Bolt", "Cove"]).endswith(
        "Not issued by Aurum, Bolt or Cove.")
    assert samples.disclaimer([]) is None and samples.disclaimer(["", " "]) is None


def test_the_flag_is_off_by_default():
    assert type(settings).model_fields["rag_sample_guidelines_enabled"].default is False
    for scope in (BrandScope(uuid4()), CreatorScope(uuid4()), GlobalScope()):
        assert scope.include_ai_samples is False


# ---- retrieval: both paths ----------------------------------------------------------------------


class RecordingSession:
    """Records the SQL the repository runs; every query returns no rows."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    def execute(self, statement, params=None):
        self.sql.append(str(statement))
        return SimpleNamespace(all=lambda: [])


def _queries(scope) -> dict[str, str]:
    db = RecordingSession()
    repo = ChunkSearchRepository(db)
    repo.vector_candidates([0.0] * 384, scope, 5)
    vector = db.sql[-1]
    repo.keyword_candidates("payment or days", scope, 5)
    return {"vector": vector, "keyword": db.sql[-1]}


@pytest.mark.parametrize("scope", [BrandScope(uuid4()), CreatorScope(uuid4()), GlobalScope()],
                         ids=["brand", "creator", "global"])
def test_flag_off_both_paths_leave_out_ai_samples(scope):
    for path, sql in _queries(scope).items():
        assert NOT_A_SAMPLE in sql, path


@pytest.mark.parametrize("scope", [BrandScope(uuid4(), include_ai_samples=True),
                                   CreatorScope(uuid4(), include_ai_samples=True)],
                         ids=["brand", "creator"])
def test_flag_on_both_paths_may_return_ai_samples(scope):
    for path, sql in _queries(scope).items():
        assert NOT_A_SAMPLE not in sql, path


def test_the_api_builds_its_scope_from_the_flag(monkeypatch):
    api = knowledge_api.KnowledgeApiService(None, encoder=object())
    brand, creator = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())
    monkeypatch.setattr(api._brands, "get_by_user", lambda _u: brand)
    monkeypatch.setattr(api._creators, "get_by_user", lambda _u: creator)
    user = SimpleNamespace(id=uuid4())
    for on in (False, True):
        monkeypatch.setattr(settings, "rag_sample_guidelines_enabled", on)
        assert api._scope(user, UserRole.BRAND) == BrandScope(brand.id, include_ai_samples=on)
        assert api._scope(user, UserRole.CREATOR) == CreatorScope(creator.id,
                                                                  include_ai_samples=on)


# ---- the answer cache ---------------------------------------------------------------------------


def test_the_cache_key_carries_the_flag_and_the_pinned_brand_and_is_unchanged_when_off():
    from app.services.knowledge_answer import KnowledgeAnswerService, TTLCache

    svc = KnowledgeAnswerService(None, None, model_label="m", cache=TTLCache(60))
    brand, other = uuid4(), uuid4()
    off = svc.cache_key("q?", BrandScope(brand), [])
    on = svc.cache_key("q?", BrandScope(brand, include_ai_samples=True), [])
    pinned = svc.cache_key("q?", CreatorScope(brand, include_ai_samples=True,
                                              sample_brand_id=other), [])
    assert len({off, on, pinned}) == 3
    # flag off: the key is today's, whatever sample_brand_id says (it only applies when on)
    assert svc.cache_key("q?", BrandScope(brand, sample_brand_id=other), []) == off


# ---- the public answer --------------------------------------------------------------------------


SHEET, SAMPLE = uuid4(), uuid4()


def _row(chunk_id: UUID, *, sample: bool) -> ChunkRow:
    return ChunkRow(chunk_id, uuid4(), 0, "Aurum - sample guideline (AI-written)" if sample
                    else "Aurum Millet Bar", "Payment", 1, 1,
                    "Aurum — Payment: You will be paid within 15 days once the content is live.",
                    provenance=samples.PROVENANCE if sample else None, brand_name="Aurum")


def _citation(chunk_id: UUID) -> dict:
    return {"chunk_id": str(chunk_id), "document_id": str(uuid4()), "title": "t",
            "section_title": "Payment", "page_from": 1, "page_to": 1}


def _public(result: KnowledgeAnswer):
    api = knowledge_api.KnowledgeApiService(None, encoder=object())
    rows = {SHEET: _row(SHEET, sample=False), SAMPLE: _row(SAMPLE, sample=True)}
    api._chunks = SimpleNamespace(chunks=lambda ids: {i: rows[i] for i in ids})
    return api._public(result)


@pytest.mark.parametrize("fallback", ["none", "extractive", "search_only"])
def test_a_cited_sample_is_labelled_on_every_answer_path(fallback):
    out = _public(KnowledgeAnswer(status="ANSWERED", answer="Paid within 15 days.",
                                  citations=[_citation(SAMPLE), _citation(SHEET)], route=None,
                                  fallback=fallback, language="en"))
    assert out.disclaimer == ("Based on a sample guideline written by BrandBridge AI. "
                              "Not issued by Aurum.")
    assert [c.source_kind for c in out.citations] == ["AI_SAMPLE_GUIDELINE", "DOCUMENT"]
    assert out.answer == "Paid within 15 days."  # the text and grounding are untouched


def test_no_label_without_a_cited_sample_or_on_not_covered():
    plain = _public(KnowledgeAnswer(status="ANSWERED", answer="₹249.",
                                    citations=[_citation(SHEET)], route=None,
                                    fallback="none", language="en"))
    assert plain.disclaimer is None and plain.citations[0].source_kind == "DOCUMENT"
    for fallback in ("none", "extractive"):
        not_covered = _public(KnowledgeAnswer(status="NOT_COVERED", answer="—", citations=[],
                                              route=None, fallback=fallback, language="en"))
        assert not_covered.disclaimer is None and not_covered.citations == []


# ---- the brand's own documents ------------------------------------------------------------------


@pytest.fixture()
def db() -> Iterator[Session]:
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


def _document(db: Session, brand: BrandProfile, user: User, *, sample: bool) -> Document:
    doc = Document(id=uuid4(), owner_type="BRAND", owner_id=brand.id, brand_profile_id=brand.id,
                   document_type="GUIDELINE", visibility="SHARED_WITH_CREATORS",
                   title="t", filename=f"{samples.FILENAME_PREFIX}{brand.id}.md" if sample
                   else "rules.pdf", storage_uri="file:///x", checksum=uuid4().hex,
                   uploaded_by=user.id, ingest_status="READY")
    db.add(doc)
    db.flush()
    db.add(DocumentChunk(document_id=doc.id, chunk_index=0, chunk_text="x",
                         chunk_metadata={"provenance": samples.PROVENANCE} if sample else {}))
    db.commit()
    return doc


def test_a_brand_never_sees_a_sample_in_its_own_document_list(db):
    user = User(id=uuid4(), email=f"{uuid4().hex[:8]}@brand.example", hashed_password="x")
    brand = BrandProfile(id=uuid4(), user_id=user.id, brand_name="Aurum")
    db.add_all([user, brand])
    db.commit()
    own = _document(db, brand, user, sample=False)
    _document(db, brand, user, sample=True)
    assert [d.id for d in BrandRepository(db).list_documents(brand.id)] == [own.id]
