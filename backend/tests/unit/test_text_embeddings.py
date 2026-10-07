"""Exercise resume, changed sources, rollback, mixed dimensions and analyst judgments.

The tiny deterministic encoder tests persistence contracts without weights/network.
SQLite is a contract harness, not a substitute for the PostgreSQL migration tests.
"""

import json
from types import SimpleNamespace
from uuid import UUID, uuid4

import numpy as np
import pytest
import sqlalchemy as sa
from app.database.base import Base
from app.ml.embedding_models.base import normalized_vectors
from app.ml.embedding_models.bge_small_en import BGESmallEnglish
from app.ml.embedding_models.multilingual_e5_small import MultilingualE5Small
from app.ml.embedding_models.qwen3_embedding_0_6b import Qwen3Embedding06B
from app.ml.embedding_review.metrics import evaluate
from app.ml.embedding_review.reporting import export_review
from app.ml.embedding_review.search import rank_hits, retrieve
from app.ml.embedding_worker.chunking import make_chunks
from app.ml.embedding_worker.sources import read_sources
from app.ml.embedding_worker.worker import (
    claim_job,
    get_configuration,
    persist_source,
    run_model,
)
from app.models import CreatorContentItem, CreatorProfile, SocialAccount, User
from app.models.text_embedding import (
    EmbeddingConfiguration,
    EmbeddingJob,
    EmbeddingRun,
    TextEmbedding,
)
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker


@compiles(JSONB, "sqlite")
def json_type(type_, compiler, **kw):
    return "JSON"


@compiles(Vector, "sqlite")
def vector_type(type_, compiler, **kw):
    return "TEXT"


class Tokenizer:
    def encode(self, text, **kwargs):
        assert kwargs == {"add_special_tokens": True, "truncation": False}
        return list(text) + ["START", "END"]


class Encoder:
    def __init__(self, key="bge", dimensions=384, **kwargs):
        self.spec = SimpleNamespace(key=key, document_prefix="")
        self.dimensions, self.device, self.budget = dimensions, "cpu", 32
        self.tokenizer = Tokenizer()
        self.calls = 0

    def settings(self):
        return dict(
            model_key=self.spec.key,
            model_id=f"test/{self.spec.key}",
            revision="a" * 40,
            dimensions=self.dimensions,
            chunk_tokens=self.budget,
            packages={"fake": "1"},
        )

    def query_input(self, query, instruction):
        return query

    def encode_exact(self, texts, batch_size=8):
        self.calls += 1
        result = np.zeros((len(texts), self.dimensions), dtype=np.float32)
        for index, text in enumerate(texts):
            result[index, 0], result[index, 1] = 1, len(text)
        return normalized_vectors(result, len(texts), self.dimensions)


@pytest.fixture
def database():
    engine = sa.create_engine("sqlite://")

    @sa.event.listens_for(engine, "connect")
    def functions(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_function("now", 0, lambda: "2026-10-07 00:00:00")
        connection.create_function("pg_try_advisory_lock", 1, lambda key: True)
        connection.create_function("pg_advisory_unlock", 1, lambda key: True)
        connection.create_function("vector_dims", 1, lambda vector: len(json.loads(vector)))

    tables = [
        cls.__table__
        for cls in [
            User,
            CreatorProfile,
            SocialAccount,
            CreatorContentItem,
            EmbeddingConfiguration,
            EmbeddingRun,
            EmbeddingJob,
            TextEmbedding,
        ]
    ]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, autoflush=False)
    creator_id, post_id, synthetic_id = uuid4(), uuid4(), uuid4()
    with factory.begin() as session:
        session.add(
            CreatorProfile(
                id=creator_id,
                display_name="Test Creator",
                bio="Original biography.",
                data_provenance="PUBLIC_OBSERVABLE",
                is_discoverable=False,
            )
        )
        session.flush()
        session.add_all(
            [
                CreatorContentItem(
                    id=post_id,
                    creator_id=creator_id,
                    caption="Original caption.",
                    data_provenance="PUBLIC_OBSERVABLE",
                ),
                CreatorContentItem(
                    id=synthetic_id,
                    creator_id=creator_id,
                    caption="Synthetic caption.",
                    data_provenance="SYNTHETIC",
                ),
                CreatorContentItem(
                    creator_id=creator_id, caption="  ", data_provenance="AUTHORIZED_API"
                ),
            ]
        )
    yield engine, factory, creator_id, post_id
    engine.dispose()


def test_chunking_original_unicode_offsets_and_model_prefix():
    source = "hello🙂 दुनिया.\n" + "oversized_word" * 12 + " End."
    chunks = make_chunks(source, Tokenizer(), "passage: ", 32)
    assert "".join(c["chunk_text"] for c in chunks) == source
    assert any(c["forced_split"] for c in chunks)
    for chunk in chunks:
        assert source[chunk["start_offset"] : chunk["end_offset"]] == chunk["chunk_text"]
        assert chunk["embedded_text"] == "passage: " + chunk["chunk_text"]
        assert chunk["token_count"] <= 32


def test_adapter_document_query_contracts_and_invalid_dimensions():
    bge, e5, qwen = (
        object.__new__(cls) for cls in [BGESmallEnglish, MultilingualE5Small, Qwen3Embedding06B]
    )
    assert bge.document_input(" raw ") == " raw "
    assert bge.query_input(" travel ").startswith("Represent this sentence")
    assert e5.document_input("हिन्दी") == "passage: हिन्दी"
    assert e5.query_input("हिन्दी") == "query: हिन्दी"
    assert qwen.document_input("raw") == "raw"
    assert qwen.query_input("travel", "Find captions.") == "Instruct: Find captions.\nQuery:travel"
    with pytest.raises(ValueError):
        qwen.query_input("travel", "multiline\ninstruction")
    with pytest.raises(ValueError):
        MultilingualE5Small(dimensions=1024)
    with pytest.raises(ValueError):
        Qwen3Embedding06B(dimensions=2048)
    for bad in [[[0, 0]], [[np.nan, 1]], [[1, 2, 3]]]:
        with pytest.raises(ValueError):
            normalized_vectors(bad, 1, 2)
    assert np.linalg.norm(normalized_vectors([[3, 4]], 1, 2)[0]) == pytest.approx(1)


def test_run_resume_change_mixed_dimensions_and_retrieval(database, tmp_path):
    engine, factory, creator_id, post_id = database
    encoder = Encoder()
    first = run_model(engine, factory, encoder, operator="Mohit", report_root=tmp_path)
    assert first["counts"]["ready"] == 2
    assert first["coverage"]["caption"]["synthetic_excluded"] == 1
    assert first["coverage"]["caption"]["empty"] == 1
    calls = encoder.calls
    repeated = run_model(engine, factory, encoder, operator="Teammate", report_root=tmp_path)
    assert repeated["counts"]["skipped"] == 2
    assert encoder.calls == calls
    with factory.begin() as session:
        session.get(CreatorContentItem, post_id).caption = "Edited caption."
    edited = run_model(engine, factory, encoder, operator="Mohit", report_root=tmp_path)
    assert edited["counts"]["ready"] == 1 and edited["counts"]["skipped"] == 1
    qwen = run_model(
        engine, factory, Encoder("qwen", 1024), operator="Teammate", report_root=tmp_path
    )
    with factory() as session:
        assert {row.dimensions for row in session.scalars(sa.select(TextEmbedding))} == {384, 1024}
        assert session.get(CreatorProfile, creator_id).bio == "Original biography."
        assert session.get(CreatorContentItem, post_id).data_provenance == "PUBLIC_OBSERVABLE"
        assert session.get(EmbeddingRun, UUID(qwen["run_id"])).operator == "Teammate"
    panel = retrieve(
        factory,
        UUID(first["configuration_id"]),
        "campaign",
        loader=lambda key, **kw: Encoder(key, kw["dimensions"]),
    )
    assert len(panel["hits"]) == 2  # older caption hash is excluded
    assert any(hit["chunk_text"] == "Edited caption." for hit in panel["hits"])
    assert panel["current_embedded_sources"] == 2
    assert panel["current_nonempty_sources"] == 3  # includes synthetic not embedded by default
    assert (tmp_path / edited["run_id"] / "source-quality.csv").exists()
    export_review(tmp_path / "review", [panel])
    assert (tmp_path / "review/results.csv").exists()


def test_stale_and_failed_jobs_resume(database, tmp_path):
    engine, factory, _, post_id = database
    encoder = Encoder()
    with factory.begin() as session:
        config = get_configuration(session, encoder)
        config_id, run_id = config.id, uuid4()
        session.add(
            EmbeddingRun(
                id=run_id,
                configuration_id=config_id,
                operator="Tester",
                status="RUNNING",
                counts={},
                runtime={},
            )
        )
        session.flush()
        source = next(s for s in read_sources(session)[0] if s.content_id == post_id)
        job_id, _ = claim_job(session, config_id, run_id, source)
    with factory.begin() as session:
        session.get(CreatorContentItem, post_id).caption = "Changed while running."
    chunks = make_chunks(source.text, encoder.tokenizer, "", encoder.budget)
    with factory.begin() as session:
        assert not persist_source(
            session,
            job_id,
            config_id,
            384,
            source,
            chunks,
            encoder.encode_exact([c["embedded_text"] for c in chunks]),
        )
    with factory() as session:
        assert session.get(EmbeddingJob, job_id).status == "STALE"
        assert session.scalar(sa.select(sa.func.count()).select_from(TextEmbedding)) == 0

    class Broken(Encoder):
        def encode_exact(self, texts, batch_size=8):
            raise RuntimeError("Deliberate failure")

    failed = run_model(engine, factory, Broken(), operator="Tester", report_root=tmp_path)
    assert failed["status"] == "COMPLETED_WITH_ERRORS"
    resumed = run_model(engine, factory, encoder, operator="Tester", report_root=tmp_path)
    assert resumed["counts"]["ready"] == 2


def test_dimension_constraint_and_atomic_rollback(database, tmp_path):
    engine, factory, _, _ = database
    report = run_model(engine, factory, Encoder(), operator="Tester", report_root=tmp_path)
    with pytest.raises(IntegrityError), factory.begin() as session:
        chunk = session.scalar(sa.select(TextEmbedding))
        chunk.embedding = [1.0, 0.0]  # DB refuses dimensions that disagree with configuration
    with factory() as session:
        assert len(session.scalar(sa.select(TextEmbedding)).embedding) == 384
        assert session.get(EmbeddingRun, UUID(report["run_id"])).status == "COMPLETED"


def test_ranking_deduplicates_and_metrics_require_judgment_coverage(tmp_path):
    records = [
        dict(source_key="caption:1", creator_id="c1", embedding=np.array([1.0, 0.0])),
        dict(source_key="caption:1", creator_id="c1", embedding=np.array([0.0, 1.0])),
        dict(source_key="caption:2", creator_id="c1", embedding=np.array([1.0, 0.0])),
    ]
    assert len(rank_hits(records, np.array([1.0, 0.0]), top_k=10)) == 2
    assert len(rank_hits(records, np.array([1.0, 0.0]), top_k=10, unit="creator")) == 1
    hits = [dict(result_id=str(i), source_key=str(i), source_hash="hash") for i in range(2)]
    results = [
        dict(
            configuration_id="config", query_id="query", query="campaign", unit="source", hits=hits
        )
    ]
    judgments = dict(
        judgments=[
            dict(
                **hits[0],
                configuration_id="config",
                query_id="query",
                label="relevant",
                reviewer="Analyst",
            )
        ]
    )
    assert evaluate(results, judgments)[0]["precision_at_effective_k"] is None
    judgments["judgments"].append(
        dict(
            **hits[1],
            configuration_id="config",
            query_id="query",
            label="irrelevant",
            reviewer="Analyst",
        )
    )
    metric = evaluate(results, judgments, total_relevant=4)[0]
    assert metric["precision_at_effective_k"] == 0.5
    assert metric["recall_at_effective_k"] == 0.25
    judgments["judgments"][0]["source_hash"] = "other snapshot"
    with pytest.raises(ValueError):
        evaluate(results, judgments)


def test_model_loading_resolves_revision_and_reduces_only_qwen(tmp_path, monkeypatch):
    """Model-loading contract, using a local stand-in rather than downloading weights."""
    import sys

    from app.ml.embedding_models import base

    snapshot = tmp_path / ("a" * 40)
    snapshot.mkdir()
    downloaded = {}

    def download(**kwargs):
        downloaded.update(kwargs)
        return str(snapshot)

    class SentenceTransformer:
        max_seq_length = 32768
        device = "cpu"
        tokenizer = Tokenizer()
        truncate_dim = None

        def __init__(self, path, **kwargs):
            assert path == str(snapshot)
            assert kwargs["local_files_only"] and not kwargs["trust_remote_code"]

        def get_sentence_embedding_dimension(self):
            return 1024

        def parameters(self):
            return iter([SimpleNamespace(dtype="float32")])

        def encode(self, texts, **kwargs):
            assert kwargs["prompt"] == ""  # no implicit ST model prompt
            return np.ones((len(texts), self.truncate_dim or 1024), dtype=np.float32)

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(SentenceTransformer=SentenceTransformer),
    )
    monkeypatch.setattr(base.importlib.metadata, "version", lambda name: "test")
    qwen = Qwen3Embedding06B(dimensions=512, chunk_tokens=64)
    assert qwen.revision == "a" * 40
    assert downloaded["repo_id"] == "Qwen/Qwen3-Embedding-0.6B"
    assert qwen.tokenizer.padding_side == "left"
    assert qwen.encode_exact(["caption"]).shape == (1, 512)
    assert qwen.settings()["reduction"] == "first-dimensions-renormalized"
    native = Qwen3Embedding06B(chunk_tokens=64)
    assert native.encode_exact(["caption"]).shape == (1, 1024)
    with pytest.raises(ValueError):
        BGESmallEnglish()  # stand-in deliberately returns wrong native width
    qwen.model_limit = 3
    with pytest.raises(ValueError):
        qwen.encode_exact(["a long query"])
