"""Portable inference, checkpointing and atomic import contracts without model downloads."""

import json
import sys

import pytest
import sqlalchemy as sa

from app.ml.embedding_models.bge_small_en import BGESmallEnglish
from app.ml.embedding_portable.bundle import validate_result, write_json
from app.ml.embedding_portable.database import export_sources, import_results
from app.ml.embedding_portable.inference import infer
from app.models import CreatorContentItem
from app.models.text_embedding import EmbeddingConfiguration, EmbeddingRun, TextEmbedding
from tests.unit import test_text_embeddings as harness


@pytest.fixture
def embedding_database():
    yield from harness.database.__wrapped__()


class PortableEncoder(harness.Encoder):
    def __init__(self, **kwargs):
        super().__init__()
        self.spec = BGESmallEnglish.spec

    def settings(self):
        return dict(
            model_key="bge",
            model_id=self.spec.model_id,
            revision="a" * 40,
            dimensions=384,
            native_dimensions=384,
            normalized=True,
            dtype="torch.float32",
            document_prefix="",
            query_prefix=self.spec.query_prefix,
            query_format="prefix",
            chunk_tokens=32,
            model_limit=512,
            chunk_overlap=0,
            processing_version="original-substrings-v1",
            reduction="none",
            packages={"test": "1"},
        )


@pytest.fixture
def portable(embedding_database, tmp_path, monkeypatch):
    engine, factory, creator, post = embedding_database
    encoder = PortableEncoder()
    monkeypatch.setattr("app.ml.embedding_portable.inference.load_model", lambda *a, **k: encoder)
    bundle_path = tmp_path / "sources.json"
    bundle = export_sources(factory, bundle_path)
    output = tmp_path / "results"
    infer(bundle_path, output, model="bge", revision="a" * 40)
    return engine, factory, post, bundle_path, bundle, output, encoder


def test_dry_run_commit_and_repeat_skip(portable):
    engine, factory, _, path, bundle, output, _ = portable
    assert len(bundle["sources"]) == 2  # Synthetic and empty sources excluded.
    report = import_results(engine, factory, path, output, operator="Reviewer")
    assert report["counts"]["ready"] == 2
    with factory() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(EmbeddingRun)) == 0
        assert session.scalar(sa.select(sa.func.count()).select_from(TextEmbedding)) == 0
    report = import_results(engine, factory, path, output, operator="Reviewer", commit=True)
    assert report["committed"]
    again = import_results(engine, factory, path, output, operator="Reviewer", commit=True)
    assert again["counts"]["skipped"] == 2
    with factory() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(TextEmbedding)) == 2
        assert session.scalar(sa.select(sa.func.count()).select_from(EmbeddingConfiguration)) == 1


def test_checkpoint_resume_and_changed_settings(portable, monkeypatch):
    _, _, _, path, _, output, encoder = portable
    calls = encoder.calls
    infer(path, output, model="bge", revision="a" * 40)
    assert encoder.calls == calls
    original = encoder.settings
    monkeypatch.setattr(encoder, "settings", lambda: original() | {"packages": {"test": "2"}})
    with pytest.raises(ValueError, match="configuration"):
        infer(path, output, model="bge", revision="a" * 40)


@pytest.mark.parametrize("change", ["text", "deleted", "provenance"])
def test_changed_source_rolls_back_entire_import(portable, change):
    engine, factory, post, path, _, output, _ = portable
    with factory.begin() as session:
        row = session.get(CreatorContentItem, post)
        if change == "text":
            row.caption = "Changed"
        elif change == "provenance":
            row.data_provenance = "SYNTHETIC"
        else:
            session.delete(row)
    with pytest.raises(ValueError, match="changed|deleted"):
        import_results(engine, factory, path, output, operator="Reviewer", commit=True)
    with factory() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(TextEmbedding)) == 0
        assert session.scalar(sa.select(sa.func.count()).select_from(EmbeddingRun)) == 0


@pytest.mark.parametrize("change", ["offset", "prefix", "zero", "nan", "width", "hash"])
def test_invalid_result_validation(portable, change):
    _, _, _, _, bundle, output, encoder = portable
    row = json.loads((output / "results.jsonl").read_text().splitlines()[0])
    source = bundle["sources"][0]
    if change == "offset":
        row["chunks"][0]["start_offset"] = 1
    elif change == "prefix":
        row["chunks"][0]["embedded_text"] = "wrong prefix"
    elif change == "zero":
        row["vectors"][0] = [0] * 384
    elif change == "nan":
        row["vectors"][0][0] = float("nan")
    elif change == "width":
        row["vectors"][0] = [1]
    else:
        row["source_hash"] = "wrong"
    with pytest.raises(ValueError):
        validate_result(source, row, encoder.settings())


def test_incomplete_and_tampered_manifest(portable):
    engine, factory, _, path, _, output, _ = portable
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    write_json(manifest_path, manifest | {"status": "RUNNING"})
    with pytest.raises(ValueError, match="incomplete"):
        import_results(engine, factory, path, output, operator="Reviewer")
    manifest["results_hash"] = "invalid"
    write_json(manifest_path, manifest)
    with pytest.raises(ValueError, match="Results hash"):
        import_results(engine, factory, path, output, operator="Reviewer")


def test_remote_modules_do_not_load_database_session():
    import subprocess

    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import app.ml.embedding_portable.inference; "
            "assert 'app.database.session' not in sys.modules; "
            "assert 'sqlalchemy' not in sys.modules",
        ],
        check=True,
    )


def test_interrupted_inference_resumes_saved_sources(portable, tmp_path, monkeypatch):
    _, _, _, path, _, _, encoder = portable
    output = tmp_path / "interrupted"
    original = encoder.encode_exact
    calls = 0

    def interrupted(texts, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt()
        return original(texts, **kwargs)

    monkeypatch.setattr(encoder, "encode_exact", interrupted)
    with pytest.raises(KeyboardInterrupt):
        infer(path, output, model="bge", revision="a" * 40)
    assert len(list((output / "checkpoints").glob("*.json"))) == 1
    assert json.loads((output / "manifest.json").read_text())["status"] == "RUNNING"
    monkeypatch.setattr(encoder, "encode_exact", original)
    before = encoder.calls
    summary = infer(path, output, model="bge", revision="a" * 40)
    assert summary["status"] == "COMPLETED"
    assert encoder.calls == before + 1
