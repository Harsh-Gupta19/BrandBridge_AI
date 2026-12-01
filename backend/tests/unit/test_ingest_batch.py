"""Topic 5 P13: the linear chunker (T5_INGEST_LINEAR_CHUNK) gives the same chunks, and the
grouped ingest (T5_INGEST_BATCH / T5_INGEST_BULKWRITE) the same documents and chunk rows."""

import numpy as np
import pytest

from app.ai.rag.chunk import chunk
from app.ai.rag.extract import ExtractedDoc, extract_pdf
from app.core.config import settings
from app.services.knowledge import FAILED, READY, KnowledgeService
from tests.unit.test_knowledge_service import (  # noqa: F401  (db fixture)
    SECTIONS,
    FakeEncoder,
    _chunks,
    _document,
    db,
    make_pdf,
)


class BatchFakeEncoder(FakeEncoder):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls: list[int] = []

    def passages(self, texts, batch_size=32):
        self.calls.append(len(texts))
        return super().passages(texts)


LONG = [["Overview", *(f"Sentence {i} explains how the millet bar stays crunchy and why it "
                       f"suits long commutes, gym bags and evening tea." for i in range(240))],
        *SECTIONS[1:]]


@pytest.mark.parametrize("pages", [SECTIONS, LONG])
def test_linear_chunker_gives_the_same_chunks_tokenising_less_text(pages):
    doc = extract_pdf(make_pdf(pages), "Aurum Millet Bar")
    chars = {"n": 0}

    def count(text):
        chars["n"] += len(text)
        return FakeEncoder().count_tokens(text)

    exact = chunk(doc, count, 300, 50)
    exact_chars, chars["n"] = chars["n"], 0
    linear = chunk(doc, count, 300, 50, linear=True)
    assert linear == exact
    assert chars["n"] < exact_chars / 2  # each sentence tokenised about once


def test_linear_chunker_scales_linearly_on_a_longer_document():
    doc = extract_pdf(make_pdf(LONG), "Aurum Millet Bar")
    four = ExtractedDoc(doc.title, doc.pages * 4, doc.source)
    chars = {"n": 0}

    def count(text):
        chars["n"] += len(text)
        return FakeEncoder().count_tokens(text)

    chunk(doc, count, 300, 50, linear=True)
    one = chars["n"]
    chars["n"] = 0
    assert chunk(four, count, 300, 50, linear=True) == chunk(four, FakeEncoder().count_tokens,
                                                             300, 50)
    assert chars["n"] <= 5 * one  # 4x the text, about 4x the tokenised characters


def _rows(session, document):
    return [(c.chunk_index, c.chunk_text, c.token_count, c.page_from, c.page_to,
             c.section_title, c.text_sha256, dict(c.chunk_metadata or {}),
             c.encoder_revision, list(c.embedding)) for c in _chunks(session, document)]


@pytest.mark.parametrize("batch,bulk", [(True, False), (False, True), (True, True)])
def test_grouped_ingest_stores_the_same_rows_as_ingest(db, tmp_path, monkeypatch, batch, bulk):  # noqa: F811
    monkeypatch.setattr(settings, "t5_ingest_batch", batch)
    monkeypatch.setattr(settings, "t5_ingest_bulkwrite", bulk)
    monkeypatch.setattr(settings, "t5_ingest_batch_size", 3)
    monkeypatch.setattr(settings, "t5_ingest_write_mode", "commit")  # COPY: Postgres only
    pages = [SECTIONS, LONG, SECTIONS]
    plain = [_document(db, tmp_path, p) for p in pages]
    grouped = [_document(db, tmp_path, p) for p in pages]
    for d in plain:
        KnowledgeService(db, FakeEncoder()).ingest(d.id)
    encoder = BatchFakeEncoder()
    commits = []
    commit = db.commit
    monkeypatch.setattr(db, "commit", lambda: (commits.append(1), commit())[1])
    results = KnowledgeService(db, encoder).ingest_many([d.id for d in grouped])
    assert [r.status for r in results] == [READY] * 3
    assert len(commits) == (1 if bulk else 3)
    if batch:
        assert max(encoder.calls) <= 3 and len(encoder.calls) >= 3
    for a, b in zip(plain, grouped, strict=True):
        db.refresh(a)
        db.refresh(b)
        assert (b.ingest_status, b.page_count, b.language, b.ingest_error) == (
            a.ingest_status, a.page_count, a.language, a.ingest_error)
        assert _rows(db, b) == _rows(db, a)


def test_a_bad_document_fails_alone_in_a_group(db, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "t5_ingest_batch", True)
    monkeypatch.setattr(settings, "t5_ingest_bulkwrite", True)
    monkeypatch.setattr(settings, "t5_ingest_write_mode", "commit")
    good = _document(db, tmp_path)
    bad = _document(db, tmp_path, data=b"not a pdf")
    other = _document(db, tmp_path)
    results = KnowledgeService(db, BatchFakeEncoder()).ingest_many([good.id, bad.id, other.id])
    assert [r.status for r in results] == [READY, FAILED, READY]
    db.refresh(bad)
    assert bad.ingest_status == FAILED and bad.ingest_error
    assert _chunks(db, bad) == []


def test_group_embedding_puts_vectors_back_in_document_order(db, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "t5_ingest_batch", True)
    monkeypatch.setattr(settings, "t5_ingest_batch_size", 2)
    docs = [_document(db, tmp_path, p) for p in (LONG, SECTIONS)]
    service = KnowledgeService(db, BatchFakeEncoder())
    service.ingest_many([d.id for d in docs])
    for d in docs:
        for c in _chunks(db, d):
            expected = np.zeros(384, dtype=np.float32)
            expected[sum(map(ord, c.chunk_text)) % 384] = 1.0
            assert np.array_equal(np.asarray(c.embedding, dtype=np.float32), expected)
    assert service.batch_stats["pieces"] == sum(len(_chunks(db, d)) for d in docs)
