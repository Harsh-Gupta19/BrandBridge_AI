"""AI sample guideline loader (R8 part A): the checks re-run on the files on disk, the rows it
writes (GUIDELINE, SHARED_WITH_CREATORS, AI_SAMPLE metadata, a vector on every chunk), load ->
reload (same counts) -> delete (back to before), the typed phrases, and that a brand's own
documents are never touched. SQLite, fake encoder, no network, no AI."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import numpy as np
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.models.user import User
from app.services.knowledge import KnowledgeService
from scripts.guidelines_ai import generate as gen
from scripts.guidelines_ai import load
from scripts.guidelines_ai import phrasings as ph
from scripts.guidelines_ai import validate as v
from scripts.guidelines_ai.cards import card_sha256, write_cards
from tests.unit.test_guideline_generate import good_output, plain_card


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(_type, _compiler, **_kw) -> str:
    return "JSON"


class FakeEncoder:
    revision = "fake-rev-1"

    def count_tokens(self, text: str) -> int:
        return math.ceil(len(text.split()) * 1.3)

    def passages(self, texts: list[str]) -> np.ndarray:
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        for i, text in enumerate(texts):
            vectors[i, sum(map(ord, text)) % 384] = 1.0
        return vectors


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


def _card(i: int) -> dict:
    card = plain_card(format="short_prose")
    # hex letters: SQLite would store an all-digit UUID as a number
    card["policy"]["brand"]["id"] = f"aaaaaaaa-0000-4000-8000-{i:012d}"
    card["policy"]["brand"]["name"] += f" {chr(64 + i)}"  # brand names are unique
    return card


def _write_doc(base, card: dict, status: str = "passed") -> dict:
    """A document exactly as the pipeline records it (file, manifest entry)."""
    view = v.plan_view(card)
    out = ph.add_code_sections(view, good_output(view))
    markdown = v.render(view, out)
    b = card["policy"]["brand"]["id"]
    (base / "docs").mkdir(parents=True, exist_ok=True)
    (base / "docs" / f"{b}.md").write_bytes(markdown.encode("utf-8"))
    return {"brand_id": b, "status": status, "pipeline": gen.PIPELINE, "file": f"docs/{b}.md",
            "sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
            "card_sha256": card_sha256(view), "final_units": v.units(view, out),
            "dropped_sections": [], "model": "writer-model@test",
            "verifier_model": "verifier-model@test", "verifier_prompt": "guideline_verifier_v4",
            "prompt_version": gen.PROMPT_VERSION}


def _data_dir(tmp_path, n: int = 3, rejected: int = 1):
    base = tmp_path / "guidelines_ai_v1"
    cards = [_card(i) for i in range(1, n + rejected + 1)]
    write_cards(cards, base)
    entries = [_write_doc(base, c) for c in cards[:n]]
    entries += [{"brand_id": c["policy"]["brand"]["id"], "status": "rejected",
                 "pipeline": gen.PIPELINE, "file": ""} for c in cards[n:]]
    (base / "docs_manifest.jsonl").write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return base, cards


def _brands(db: Session, cards: list[dict]) -> dict[str, tuple[str, UUID]]:
    published = {}
    for card in cards:
        b = card["policy"]["brand"]
        user = User(id=uuid4(), email=f"{uuid4().hex[:8]}@brand.example", hashed_password="x")
        db.add_all([user, BrandProfile(id=UUID(b["id"]), user_id=user.id,
                                       brand_name=b["name"])])
        published[b["id"]] = (b["name"], user.id)
    db.commit()
    return published


def _own_guideline(db: Session, brand_id: str, user_id: UUID) -> Document:
    """A brand's real uploaded guideline: must survive every load and delete."""
    doc = Document(id=uuid4(), owner_type="BRAND", owner_id=UUID(brand_id),
                   brand_profile_id=UUID(brand_id), document_type="GUIDELINE",
                   visibility="INTERNAL", title="Our rules", filename="rules.pdf",
                   storage_uri="file:///rules.pdf", checksum=uuid4().hex, uploaded_by=user_id,
                   ingest_status="READY")
    db.add(doc)
    db.flush()
    db.add(DocumentChunk(document_id=doc.id, chunk_index=0, chunk_text="Our rules",
                         chunk_metadata={}))
    db.commit()
    return doc


def _loadable(base, published):
    return load.candidates(base, {b: n for b, (n, _u) in published.items()})


# ---- checks on the files on disk ---------------------------------------------------------------


def test_accepted_documents_of_published_brands_pass_every_check(tmp_path):
    base, cards = _data_dir(tmp_path, n=3, rejected=1)
    published = {c["policy"]["brand"]["id"]: c["policy"]["brand"]["name"] for c in cards[1:]}
    loadable, recon = load.candidates(base, published)
    assert [c.brand_id for c in loadable] == [cards[1]["policy"]["brand"]["id"],
                                              cards[2]["policy"]["brand"]["id"]]
    assert recon["counts"] == {"not published: accepted": 1, "published: loadable": 2,
                               "published: rejected by the pipeline": 1}
    assert recon["failing_checks"] == {}


def test_an_edited_file_or_card_is_not_loaded(tmp_path):
    base, cards = _data_dir(tmp_path, n=2, rejected=0)
    ids = [c["policy"]["brand"]["id"] for c in cards]
    path = base / "docs" / f"{ids[0]}.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nCall Priya on 98765.\n",
                    encoding="utf-8")
    card_file = base / "cards" / f"{ids[1]}.json"
    card_file.write_text(card_file.read_text(encoding="utf-8").replace(
        cards[1]["policy"]["brand"]["name"], "Renamed"), encoding="utf-8")
    loadable, recon = load.candidates(base, {i: "x" for i in ids})
    assert loadable == []
    first = recon["failing_checks"][ids[0]]
    assert "file changed since it was checked (sha256)" in first
    assert "file differs from the checked units" in first
    assert any(r.startswith("numbers not on the card") for r in first)
    assert any(r.startswith("person names") for r in first)
    assert "card file changed since the cards were built" in recon["failing_checks"][ids[1]]


def test_file_checks_need_the_label_line_and_nothing_off_the_card(tmp_path):
    base, cards = _data_dir(tmp_path, n=1, rejected=0)
    markdown = (base / "docs" / f"{cards[0]['policy']['brand']['id']}.md").read_text(
        encoding="utf-8")
    assert load.file_checks(cards[0], markdown) == []
    assert "label line missing or changed" in load.file_checks(
        cards[0], markdown.split("\n", 1)[1])
    assert load.file_checks(cards[0], markdown + "\nSee https://x.test or Dr. Mehta.\n") == [
        "person names: ['Dr. Mehta']", "URL or e-mail other than the card's address"]


def test_an_older_pipeline_or_a_renamed_brand_is_not_loaded(tmp_path):
    base, cards = _data_dir(tmp_path, n=2, rejected=0)
    ids = [c["policy"]["brand"]["id"] for c in cards]
    entries = [json.loads(x) for x in (base / "docs_manifest.jsonl").read_text(
        encoding="utf-8").splitlines()]
    entries[0]["pipeline"] = "codesections_v3"
    (base / "docs_manifest.jsonl").write_text("\n".join(map(json.dumps, entries)),
                                              encoding="utf-8")
    loadable, recon = load.candidates(base, {ids[0]: "x", ids[1]: "Another name"})
    assert loadable == []
    assert recon["failing_checks"][ids[0]][0].startswith("pipeline codesections_v3")
    assert recon["failing_checks"][ids[1]] == ["brand renamed since the card was built"]


# ---- rows ------------------------------------------------------------------------------------------


def test_chunking_matches_product_sheets():
    params = inspect.signature(KnowledgeService.__init__).parameters
    assert (params["max_tokens"].default, params["overlap"].default) == (load.MAX_TOKENS,
                                                                        load.OVERLAP)


def test_rows_are_shared_guidelines_with_ai_sample_metadata(db, tmp_path):
    base, cards = _data_dir(tmp_path, n=1, rejected=0)
    published = _brands(db, cards)
    loadable, _ = _loadable(base, published)
    plan = load.plan_load(db, loadable, published, FakeEncoder())
    (doc,) = plan.documents
    assert (doc.document_type, doc.visibility, doc.ingest_status) == (
        "GUIDELINE", "SHARED_WITH_CREATORS", "READY")
    assert doc.product_id is None and doc.campaign_id is None
    assert doc.filename.startswith(load.FILENAME_PREFIX) and doc.mime_type == "text/markdown"
    assert doc.title == f"{cards[0]['policy']['brand']['name']} - sample guideline (AI-written)"
    assert doc.uploaded_by == published[cards[0]["policy"]["brand"]["id"]][1]
    assert len(plan.chunks) >= 2
    for c in plan.chunks:
        assert c.embedding is not None and len(c.embedding) == 384
        assert c.encoder_revision == "fake-rev-1" and c.embedding_role == "passage"
        assert c.chunk_text.startswith(doc.title)
        meta = c.chunk_metadata
        assert meta["provenance"] == "AI_SAMPLE" and meta["pipeline"] == gen.PIPELINE
        assert meta["writer_model"] == "writer-model@test"
        assert meta["verifier_model"] == "verifier-model@test"
        assert meta["answer_label"] == load.ANSWER_LABEL
    assert "Sample guideline written by BrandBridge AI" in plan.chunks[0].chunk_text


# ---- load -> reload -> delete ------------------------------------------------------------------


def test_load_reload_delete_round_trip_leaves_other_documents_alone(db, tmp_path):
    base, cards = _data_dir(tmp_path, n=3, rejected=0)
    published = _brands(db, cards)
    first_brand = cards[0]["policy"]["brand"]["id"]
    own = _own_guideline(db, first_brand, published[first_brand][1])
    before = load.counts(db)
    assert before["ai_sample_documents"] == 0

    loadable, _ = _loadable(base, published)
    plan = load.plan_load(db, loadable, published, FakeEncoder())
    result = load.apply_load(db, plan)
    assert result["inserted_documents"] == 3 and result["replaced_documents"] == 0
    loaded = load.counts(db)
    assert loaded["ai_sample_documents"] == 3
    assert loaded["ai_sample_chunks"] == len(plan.chunks)
    assert loaded["ai_sample_null_embeddings"] == 0
    assert loaded["documents"] == before["documents"] + 3

    again = load.plan_load(db, loadable, published, FakeEncoder())
    assert len(again.replace_ids) == 3
    load.apply_load(db, again)
    assert load.counts(db) == loaded  # same counts, no duplicates

    one = load.plan_load(db, loadable[:1], published, FakeEncoder())  # only that brand
    assert len(one.replace_ids) == 1
    load.apply_load(db, one)
    assert load.counts(db) == loaded

    assert load.apply_delete(db) == {"deleted_documents": 3,
                                     "deleted_chunks": loaded["ai_sample_chunks"]}
    assert load.counts(db) == before
    assert db.get(Document, own.id) is not None
    assert db.execute(select(func.count()).select_from(DocumentChunk)
                      .where(DocumentChunk.document_id == own.id)).scalar_one() == 1


def test_a_lookalike_document_without_ai_sample_chunks_stops_everything(db, tmp_path):
    base, cards = _data_dir(tmp_path, n=1, rejected=0)
    published = _brands(db, cards)
    b = cards[0]["policy"]["brand"]["id"]
    doc = _own_guideline(db, b, published[b][1])
    doc.filename = f"{load.FILENAME_PREFIX}{b}.md"
    db.commit()
    with pytest.raises(load.NotOnlyAiSamples):
        load.apply_delete(db)
    assert db.get(Document, doc.id) is not None


# ---- CLI --------------------------------------------------------------------------------------------


def test_confirm_needs_the_exact_phrase():
    assert load.confirm(load.LOAD_PHRASE, lambda _p: "load sample guidelines")
    assert not load.confirm(load.LOAD_PHRASE, lambda _p: "yes")
    assert not load.confirm(load.DELETE_PHRASE, lambda _p: "load sample guidelines")

    def eof(_prompt):
        raise EOFError

    assert not load.confirm(load.DELETE_PHRASE, eof)


def test_a_local_url_must_be_localhost(monkeypatch):
    from scripts._db import DatabaseChoiceError

    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert load.use_local_url("postgresql+psycopg://postgres@127.0.0.1:5/db") == \
        "local 127.0.0.1:5/db"
    with pytest.raises(DatabaseChoiceError):
        load.use_local_url("postgresql+psycopg://u:p@db.example.supabase.co:5432/postgres")


def test_dry_run_is_the_default():
    args = load._args([])
    assert not args.apply and not args.delete_ai_samples
