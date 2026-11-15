"""Small artifact fixtures/stub predictors only; no model download, inference or datasets."""

from __future__ import annotations

import json
import struct
import zipfile
from pathlib import Path

import pytest

from app.ml.inference.colab_readiness.artifacts import (
    ResolutionError,
    Source,
    copy_verified,
    inspect_file,
    inventory,
    resolve,
    weight_header,
    weight_sources,
)
from app.ml.inference.colab_readiness.audit import audit_all
from app.ml.inference.colab_readiness.config import CAPTIONS, ReadinessConfig
from app.ml.inference.colab_readiness.runtime import ReadinessRun, check_resources, stage_candidate
from app.ml.inference.colab_readiness.worker import execute
from app.ml.training.category_classification.config import REPO, file_hash


def fake_weights(path):
    header = json.dumps(
        {"test.weight": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}
    ).encode()
    path.write_bytes(struct.pack("<Q", len(header)) + header + struct.pack("<f", 1.0))


@pytest.fixture
def artifact_fixture(tmp_path):
    root = tmp_path / "drive"
    folder = root / "BrandBridge_Method01/payload/models/logistic_regression/original_run"
    folder.mkdir(parents=True)
    labels = json.loads(
        (REPO / "experiments/category_classification/taxonomies/original_23_v1.json").read_text()
    )["original_labels"]
    for name, value in [
        ("pipeline.joblib", b"fake-fitted-pipeline"),
        (
            "config.json",
            json.dumps({"method_id": "category_classification_method_01_TF_IDF"}).encode(),
        ),
        (
            "manifest.json",
            json.dumps(
                {
                    "method_id": "category_classification_method_01_TF_IDF",
                    "status": "complete",
                    "run_id": "saved-run",
                    "labels": labels,
                    "dataset_hash": "dataset",
                    "split_hash": "split",
                    "dependencies": {"scikit-learn": "fixture", "joblib": "fixture"},
                }
            ).encode(),
        ),
    ]:
        (folder / name).write_bytes(value)
    candidate = {
        "candidate_id": "method01_logistic_regression",
        "method_id": "category_classification_method_01_TF_IDF",
        "run_id": "saved-run",
        "trained_class_order": labels,
        "paths": {
            k: "archive/payload/models/logistic_regression/original_run/" + v
            for k, v in [
                ("model", "pipeline.joblib"),
                ("config", "config.json"),
                ("manifest", "manifest.json"),
            ]
        },
    }
    candidate["expected_artifact_sha256"] = {
        k: {"sha256": file_hash(folder / Path(v).name)} for k, v in candidate["paths"].items()
    }
    register = tmp_path / "register.json"
    register.write_text(
        json.dumps(
            {
                "register_version": "fixture",
                "dataset": {"raw_dataset_sha256": "dataset", "raw_split_sha256": "split"},
                "candidates": [candidate],
            }
        )
    )
    config = ReadinessConfig(
        artifact_root=str(root),
        output_root=str(tmp_path / "outputs"),
        staging_root=str(tmp_path / "scratch"),
        register_path=str(register),
        candidate_ids=[candidate["candidate_id"]],
        device="cpu",
    )
    return config, candidate, folder


def test_runtime_resolution_and_identity(artifact_fixture):
    config, candidate, folder = artifact_fixture
    rows, context = audit_all(config)
    assert rows[0]["status"] == "audited" and rows[0]["artifact_identity_verified"]
    assert rows[0]["expected_sklearn"] == "fixture"
    assert context["register_version"] == "fixture"
    staged = stage_candidate(rows[0], Path(config.staging_root) / "candidate")
    assert staged["staging_verified"]
    assert Path(staged["paths"]["model"]).read_bytes() == b"fake-fitted-pipeline"
    assert (folder / "pipeline.joblib").read_bytes() == b"fake-fitted-pipeline"


def test_ambiguous_resolution_requires_override(artifact_fixture):
    config, candidate, folder = artifact_fixture
    extra = folder.parents[3] / "duplicate/payload/models/logistic_regression/original_run"
    extra.mkdir(parents=True)
    (extra / "pipeline.joblib").write_bytes(b"fake-fitted-pipeline")
    rows, _ = audit_all(config)
    assert rows[0]["status"] == "audit_failed" and "Ambiguous" in rows[0]["failure_reason"]
    config.artifact_paths = {
        candidate["candidate_id"]: {
            "model": str((folder / "pipeline.joblib").relative_to(Path(config.artifact_root)))
        }
    }
    rows, _ = audit_all(config)
    assert rows[0]["status"] == "audited"


def test_missing_and_hash_conflict(artifact_fixture):
    config, _, folder = artifact_fixture
    (folder / "pipeline.joblib").write_bytes(b"changed")
    rows, _ = audit_all(config)
    assert "checksum mismatch" in rows[0]["failure_reason"]
    (folder / "pipeline.joblib").unlink()
    rows, _ = audit_all(config)
    assert "Missing registered" in rows[0]["failure_reason"]


def test_candidate_failures_isolated(artifact_fixture):
    config, candidate, _ = artifact_fixture
    registry = json.loads(Path(config.register_path).read_text())
    bad = {
        **candidate,
        "candidate_id": "missing",
        "run_id": "missing-run",
        "paths": {k: "missing-run/" + Path(v).name for k, v in candidate["paths"].items()},
    }
    registry["candidates"].append(bad)
    Path(config.register_path).write_text(json.dumps(registry))
    config.candidate_ids.append("missing")
    rows, _ = audit_all(config)
    assert [r["status"] for r in rows] == ["audited", "audit_failed"]


def test_safe_zip_and_selected_member_staging(tmp_path):
    archive = tmp_path / "method.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("payload/model.json", "{}")
        z.writestr("dataset.parquet", "not copied")
    index = inventory(archive, max_depth=5, max_entries=10)
    model = next(s for s in index if s.name == "payload/model.json")
    destination = tmp_path / "staged/model.json"
    copy_verified(model, destination, model.sha())
    assert destination.read_text() == "{}"
    assert not (tmp_path / "staged/dataset.parquet").exists()
    with zipfile.ZipFile(tmp_path / "unsafe.zip", "w") as z:
        z.writestr("../outside", "bad")
    with pytest.raises(ValueError, match="Unsafe"):
        inventory(tmp_path / "unsafe.zip", max_depth=5, max_entries=10)


def test_staged_hash_mismatch_retains_pending(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"valid")
    with pytest.raises(ValueError, match="hash mismatch"):
        copy_verified(Source(source), tmp_path / "result", "0" * 64)
    assert not (tmp_path / "result").exists() and (tmp_path / "result.pending").exists()


def test_shards_presence_and_tensor_truncation(tmp_path):
    config = tmp_path / "config.json"
    config.write_text("{}")
    (tmp_path / "model.safetensors.index.json").write_text(
        json.dumps({"weight_map": {"a": "a.safetensors", "b": "b.safetensors"}})
    )
    fake_weights(tmp_path / "a.safetensors")
    with pytest.raises(FileNotFoundError):
        weight_sources(Source(config))
    fake_weights(tmp_path / "b.safetensors")
    assert len(weight_sources(Source(config))) == 2
    assert "test.weight" in weight_header(Source(tmp_path / "a.safetensors"))
    f = tmp_path / "a.safetensors"
    f.write_bytes(f.read_bytes()[:-1])
    with pytest.raises(ValueError, match="Truncated"):
        weight_header(Source(f))


def test_pointer_and_empty_rejected(tmp_path):
    f = tmp_path / "pointer"
    f.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:xyz\n")
    with pytest.raises(ValueError, match="pointer"):
        inspect_file(Source(f))
    f.write_bytes(b"")
    with pytest.raises(ValueError, match="Empty"):
        inspect_file(Source(f))


def test_explicit_mapping_cannot_escape(artifact_fixture):
    config, _, _ = artifact_fixture
    with pytest.raises(ResolutionError, match="escapes"):
        resolve([], "", None, "../outside", Path(config.artifact_root))


def test_audit_never_loads_or_fits_models(artifact_fixture, monkeypatch):
    import joblib

    monkeypatch.setattr(joblib, "load", lambda *_: pytest.fail("Audit loaded a model"))
    assert audit_all(artifact_fixture[0])[0][0]["status"] == "audited"


class StubAdapter:
    device = "cpu"
    model = None
    encoder = None

    def __init__(self, catalog, key, device, *, minimum_available_ram_bytes):
        assert minimum_available_ram_bytes is None

    def synchronize(self):
        pass

    def predict(self, captions):
        return [
            {
                "original_predicted_category": "lifestyle",
                "native_score": 0.7,
                "score_type": "classifier_probability",
                "actual_device": "cpu",
                "truncated": False,
            }
            for x in captions
        ]

    def unload(self):
        pass


def test_two_smoke_captions_and_lifestyle_mapping(artifact_fixture):
    config, _, _ = artifact_fixture
    rows, _ = audit_all(config)
    spec = rows[0]
    spec.update(expected_sklearn=None, expected_joblib=None)
    result = execute(spec, 1, adapter_factory=StubAdapter)
    assert result["status"] == "inference_completed"
    assert result["english_inference_completed"] and result["hindi_inference_completed"]
    assert [r["caption"] for r in result["predictions"]] == CAPTIONS
    assert all(r["reduced_12"] == "lifestyle" for r in result["predictions"])
    assert "accuracy" not in result


def test_excluded_prediction_is_success(artifact_fixture):
    class Outside(StubAdapter):
        def predict(self, captions):
            return [
                {
                    "original_predicted_category": "parenting",
                    "native_score": 0.5,
                    "score_type": "classifier_probability",
                }
                for _ in captions
            ]

    rows, _ = audit_all(artifact_fixture[0])
    spec = rows[0]
    spec.update(expected_sklearn=None, expected_joblib=None)
    result = execute(spec, 2, adapter_factory=Outside)
    assert result["status"] == "inference_completed"
    assert result["predictions"][0]["reduced_12"] is None
    assert "Outside reduced taxonomy" in result["predictions"][0]["reduced_12_display"]


def test_partial_smoke_result_not_marked_complete(artifact_fixture):
    class FailsSecond(StubAdapter):
        count = 0

        def predict(self, captions):
            self.count += 1
            if self.count == 2:
                raise MemoryError("fixture memory failure")
            return super().predict(captions)

    rows, _ = audit_all(artifact_fixture[0])
    spec = rows[0]
    spec.update(expected_sklearn=None, expected_joblib=None)
    result = execute(spec, 1, adapter_factory=FailsSecond)
    assert result["load_verified"] and result["english_inference_completed"]
    assert result["hindi_inference_completed"] is None
    assert result["status"] == "execution_failed" and len(result["predictions"]) == 1


def test_resources_no_silent_cuda_fallback():
    audit = {"sources": {}, "weight_bytes": 1, "device": "cuda"}
    env = {
        "free_local_disk_bytes": 10**10,
        "available_ram_bytes": 10**10,
        "cuda_available": False,
        "gpu": None,
    }
    with pytest.raises(ValueError, match="CUDA requested"):
        check_resources(audit, env, copying=False)


def test_output_save_failure_recovers_locally(artifact_fixture, monkeypatch):
    from app.ml.inference.colab_readiness import runtime

    config, _, _ = artifact_fixture
    monkeypatch.setattr(runtime, "environment", lambda _: {"fixture": True})
    run = ReadinessRun(config)
    assert run.manifest["drive_save_verified"]
    monkeypatch.setattr(
        runtime.shutil, "copyfile", lambda *_: (_ for _ in ()).throw(OSError("Drive unavailable"))
    )
    assert not run.save()
    saved = json.loads((run.local / "session_manifest.json").read_text())
    assert not saved["drive_save_verified"] and saved["persistence_error"]
    assert run.local.is_dir()


def test_notebook_cells_are_executable_and_outputs_empty():
    nb = json.loads(
        (
            REPO / "notebooks/model_experiments/BrandBridge_Category_Readiness_Colab.ipynb"
        ).read_text()
    )
    for i, c in enumerate(nb["cells"]):
        if c["cell_type"] == "code":
            compile("".join(c["source"]), f"cell_{i}", "exec")
            assert c["outputs"] == []


def test_model_downloads_not_in_readiness_orchestrator():
    import ast

    root = REPO / "backend/app/ml/inference/colab_readiness"
    forbidden = {
        "fit",
        "fit_transform",
        "train",
        "snapshot_download",
        "hf_hub_download",
        "download_model",
    }
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text())
        calls = [
            n.func.attr
            if isinstance(n.func, ast.Attribute)
            else n.func.id
            if isinstance(n.func, ast.Name)
            else ""
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
        ]
        assert not forbidden.intersection(calls), path


def test_run_continues_after_candidate_execution_failure(artifact_fixture, monkeypatch):
    from app.ml.inference.colab_readiness import runtime

    config, _, _ = artifact_fixture
    monkeypatch.setattr(runtime, "environment", lambda _: {"fixture": True})
    run = ReadinessRun(config)
    run.rows = [
        {"candidate_id": "first", "status": "staged"},
        {"candidate_id": "second", "status": "staged"},
    ]
    seen = []

    def fake_execute(row):
        seen.append(row["candidate_id"])
        if row["candidate_id"] == "first":
            raise ValueError("fixture dependency failure")
        return {
            "status": "inference_completed",
            "english_inference_completed": True,
            "hindi_inference_completed": True,
            "predictions": [],
        }

    run.run(execute=fake_execute)
    assert seen == ["first", "second"]
    assert run.rows[0]["status"] == "execution_failed"
    assert run.rows[1]["status"] == "inference_completed"
    assert (run.destination / "COMPLETE").is_file()


def test_changed_staged_file_fails_before_model_loading(artifact_fixture):
    from app.ml.inference.colab_readiness.worker import StagedCatalog

    config, _, _ = artifact_fixture
    rows, _ = audit_all(config)
    staged = stage_candidate(rows[0], Path(config.staging_root) / "candidate")
    Path(staged["paths"]["model"]).write_bytes(b"changed after copy")
    with pytest.raises(ValueError, match="Staged file changed"):
        StagedCatalog(staged).verify(staged["candidate_id"])


@pytest.mark.parametrize("case", ["equal", "changed", "learned_missing", "other_candidate"])
def test_position_ids_exception_is_verified_and_narrow(tmp_path, case):
    from types import SimpleNamespace

    import torch
    from safetensors.torch import save_file

    from app.ml.inference.colab_readiness.worker import _check_model_keys

    class Tiny(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.embeddings = torch.nn.Module()
            self.embeddings.register_buffer(
                "position_ids", torch.arange(4).reshape(1, 4), persistent=False
            )
            self.weight = torch.nn.Parameter(torch.ones(1))

    model = Tiny()
    saved = {
        "weight": model.weight.detach(),
        "embeddings.position_ids": torch.arange(4).reshape(1, 4),
    }
    if case == "changed":
        saved["embeddings.position_ids"] = torch.ones((1, 4), dtype=torch.long)
    if case == "learned_missing":
        saved["extra.weight"] = torch.ones(1)
    path = tmp_path / "model.safetensors"
    save_file(saved, path)
    spec = {
        "candidate_id": "method02_selected" if case != "other_candidate" else "method03_designated",
        "weight_keys": list(saved),
        "staged_hashes": {str(path): file_hash(path)},
    }
    adapter = SimpleNamespace(model=model)
    if case == "equal":
        assert _check_model_keys(adapter, spec)[0]["values_verified"] is True
    else:
        with pytest.raises(ValueError):
            _check_model_keys(adapter, spec)
