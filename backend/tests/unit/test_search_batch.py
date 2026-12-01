"""T5_SEARCH_BATCH (Topic 5, P2a): batched encoding gives each document the vector of its own
pieces, and the batched rebuild (with or without T5_SEARCH_BULKWRITE) the same documents,
versions and history as the per-document rebuild."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import select

from app.ai.embeddings.search_encoder import E5SearchEncoder
from app.core import content_policy as policy
from app.core.config import settings
from app.models.brand_profile import BrandProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.search_representation import BrandRepresentation, CampaignRepresentation
from app.repositories.search_repo import SearchRepository
from app.schemas.search import SearchDocument, SearchKind
from app.services.search import SearchIndexService
from tests.unit.test_global_search import FakeEncoder, db  # noqa: F401  (fixture)


class BatchingFakeEncoder(FakeEncoder):
    def __init__(self):
        super().__init__()
        self.calls = []

    def documents_batched(self, documents, *, batch_size=64, stats=None):
        self.calls.append((len(documents), {doc.kind for doc in documents}))
        return self.documents(documents)


class CharModel:
    """A model whose tokens are characters and whose piece vector depends on the piece only."""

    max_seq_length = 512

    def __init__(self, path=None, local_files_only=True):
        self.encode_calls = []

        class Tokenizer:
            def __call__(self, pieces, **kwargs):
                return {"input_ids": [[0] + [ord(c) for c in p][:510] + [0] for p in pieces]}

            @staticmethod
            def encode(text, **kwargs):
                return [ord(c) for c in text]

            @staticmethod
            def decode(tokens):
                return "".join(chr(t) for t in tokens)

        self.tokenizer = Tokenizer()

    def encode(self, pieces, **kwargs):
        assert kwargs["normalize_embeddings"] is True
        self.encode_calls.append(list(pieces))
        out = np.zeros((len(pieces), 384), dtype=np.float32)
        for i, piece in enumerate(pieces):
            rng = np.random.default_rng(sum(map(ord, piece)) + len(piece))
            v = rng.standard_normal(384).astype(np.float32)
            out[i] = v / np.linalg.norm(v)
        return out


@pytest.fixture()
def encoder(tmp_path, monkeypatch):
    folder = tmp_path / policy.ENCODER_REVISION
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        SimpleNamespace(SentenceTransformer=CharModel))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(set_num_threads=lambda n: None))
    return E5SearchEncoder(folder)


def _doc(i: int, length: int) -> SearchDocument:
    from uuid import uuid4

    return SearchDocument(kind=SearchKind.CREATOR, id=uuid4(), title=f"c{i}",
                          text=("abcdefghij" * 200)[:length] + str(i), brand_id=None)


def test_batched_vectors_equal_per_document_vectors_in_input_order(encoder):
    docs = [_doc(i, n) for i, n in enumerate([5, 900, 401, 0, 1250, 399, 800])]
    per_doc = encoder.documents(docs)
    stats: dict = {}
    batched = encoder.documents_batched(docs, batch_size=3, stats=stats)
    np.testing.assert_array_equal(batched, per_doc)
    assert stats["documents"] == 7
    assert stats["pieces"] == sum(max(1, -(-(len(d.text)) // 400)) for d in docs)
    assert stats["batches"] == -(-stats["pieces"] // 3)
    assert stats["padded_tokens"] >= stats["real_tokens"]


def test_batches_are_sorted_longest_first(encoder):
    docs = [_doc(i, n) for i, n in enumerate([10, 700, 30, 1300])]
    encoder.documents_batched(docs, batch_size=2)
    calls = encoder.model.encode_calls
    lengths = [len(p) for call in calls for p in call]
    assert lengths == sorted(lengths, reverse=True)
    assert all(len(call) <= 2 for call in calls)


@pytest.mark.parametrize("bulk", [False, True])
def test_batched_rebuild_matches_the_per_document_rebuild(db, monkeypatch, bulk):  # noqa: F811
    monkeypatch.setattr(settings, "t5_search_batch", True)
    monkeypatch.setattr(settings, "t5_search_bulkwrite", bulk)
    monkeypatch.setattr(settings, "t5_search_group", 2)
    encoder = BatchingFakeEncoder()
    encoder.revision = "batched-revision"  # every document changes once
    index = SearchIndexService(db, encoder)
    assert index.rebuild() == {"total": 4, "written": 4, "unchanged": 0}
    assert sum(n for n, _ in encoder.calls) == 4  # groups: at most 2 documents, one kind
    assert all(n <= 2 and len(kinds) == 1 for n, kinds in encoder.calls)
    assert index.rebuild() == {"total": 4, "written": 0, "unchanged": 4}
    brand = db.scalar(select(BrandProfile).where(BrandProfile.brand_name == "Protein Kitchen"))
    brand.description = "New protein product description"
    db.commit()
    assert index.rebuild() == {"total": 4, "written": 1, "unchanged": 3}
    rows = db.scalars(select(BrandRepresentation).where(
        BrandRepresentation.brand_id == brand.id)).all()
    assert len(rows) == 3 and sum(r.is_current for r in rows) == 1
    for model in (BrandRepresentation, CampaignRepresentation, CreatorRepresentation):
        current = db.scalars(select(model).where(model.is_current.is_(True))).all()
        assert all(r.encoder_revision == "batched-revision" for r in current)
        assert all(len(r.source_hash) == 64 for r in current)
    docs = {(d.kind, d.id): d for d in SearchRepository(db).documents()}
    stored = index.representations.current(list(docs.values()))
    for key, rep in stored.items():
        np.testing.assert_array_equal(rep.vector, FakeEncoder.vector(docs[key].text))


def test_save_many_skips_rows_already_at_that_version(db):  # noqa: F811
    encoder = FakeEncoder()
    docs = SearchRepository(db).documents()
    repo = SearchIndexService(db, encoder).representations
    from app.services.search import representation_version

    rows = [(d, FakeEncoder.vector(d.text), representation_version(d, encoder)) for d in docs]
    assert repo.save_many(rows, encoder_name=encoder.name, encoder_revision=encoder.revision,
                          recipe=encoder.recipe) == 0
