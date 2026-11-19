"""Phase1 fixtures only: no genuine weights, captions, DB, GPU or downloads."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import torch
from backend.app.ml.inference import output01_ac_assets as assets
from backend.app.ml.inference import output01_ac_runtime as runtime
from backend.app.ml.inference.output01 import Output01Adapter
from backend.app.schemas.output01_ac import CaptionInput, CaptionPrediction
from backend.app.services.output01_inference import Output01InferenceService
from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare
from experiments.output_01.portable_v13.brandbridge_output01_v13.head_hierarchy import (
    constrain,
    predictions,
)
from experiments.output_01.portable_v13.brandbridge_output01_v13.head_mlp import MultiTaskMLP
from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import seal
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]


class FakeEncoder:
    def __init__(self, *args, **kwargs):
        self.calls = []

    def lengths(self, texts):
        return [len(t.split()) + 2 for t in texts]

    def encode(self, texts):
        self.calls.append(texts)
        if any("BREAK_ENCODER" in t for t in texts):
            raise RuntimeError("fixture failure")
        x = np.zeros((len(texts), 384), dtype=np.float32)
        x[:, 0] = 1
        return x


@pytest.fixture
def staged(tmp_path, monkeypatch):
    tax = json.loads(
        (ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text()
    )
    pre = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())
    lock = copy.deepcopy(assets.selection_lock())
    labels = {
        h: [e["id"] for e in tax["label_indexes"][k]]
        for h, k in [
            ("category", "category"),
            ("subcategory", "subcategory"),
            ("subject_tags", "subject_tag"),
            ("editorial_format", "editorial_format"),
            ("intent", "intent"),
        ]
    }
    terms = {(r["kind"], r["id"]): r for r in tax["terms"]}
    parents = {
        h: [
            -1
            if terms[(k, label)]["parent_id"] is None
            else labels["category"].index(terms[(k, label)]["parent_id"])
            for label in labels[h]
        ]
        for h, k in [("subcategory", "subcategory"), ("subject_tags", "subject_tag")]
    }
    b = tmp_path / "bundle"
    e = tmp_path / "encoder"
    b.mkdir()
    e.mkdir()
    (b / "models").mkdir()
    ref = {
        "model_id": "intfloat/multilingual-e5-small",
        "encoder_revision": lock["encoder_revision"],
        "tokenizer_revision": lock["encoder_revision"],
        "files": {},
    }
    for name in (
        "model.safetensors",
        "config.json",
        "tokenizer.json",
        "special_tokens_map.json",
        "tokenizer_config.json",
    ):
        f = e / name
        f.write_bytes(b"fixture-not-real-encoder")
        ref["files"][name] = {"bytes": f.stat().st_size, "sha256": assets.digest(f)}
    (e / "encoder_reference.json").write_text(json.dumps(ref))
    seal(e, {"fixture": True})
    models = {}
    for epoch in (5, 9, 15, 18):
        model = MultiTaskMLP({h: len(v) for h, v in labels.items()})
        for p in model.parameters():
            p.data.zero_()
        model.heads["category"].bias.data[0 if epoch == 18 else 1] = 8
        model.heads["intent"].bias.data[0 if epoch == 5 else 1] = 4
        model.heads["subject_tags"].bias.data[:] = 1
        model.heads["editorial_format"].bias.data[:] = 1
        f = b / "models" / f"epoch_{epoch:03}.pt"
        torch.save({"epoch": epoch, "state_dict": model.state_dict()}, f)
        models[str(epoch)] = {"file": str(f.relative_to(b)), "sha256": assets.digest(f)}
    heads = {
        h: {
            "epoch_zero_based": ep,
            "matching_trunk_epoch": ep,
            "epoch_display": ep + 1,
            "model_file": models[str(ep)]["file"],
            "category_parent_epoch": 18 if h in ("subcategory", "subject_tags") else None,
        }
        for h, ep in lock["head_epochs_zero_based"].items()
    }
    c = {
        "type": "matching_trunk_per_head_mlp_v1",
        "taxonomy_version": "v1.0",
        "annotation_policy": lock["annotation_policy"],
        "encoder_reference": ref,
        "labels": labels,
        "parents": parents,
        "available": dict.fromkeys(labels, True),
        "models": models,
        "heads": heads,
        "thresholds": {
            "subject_tags": [0.5] * 90,
            "editorial_format": [0.5] * 16,
            "_suppressed_subject_tag_ids": lock["suppressed_tags"],
        },
        "embedding_contract": {
            "dimension": 384,
            "dtype": "float32",
            "max_length": 128,
            "encoder_frozen": True,
        },
    }
    for name, value in [("bundle.json", c), ("taxonomy.json", tax), ("preprocessing.json", pre)]:
        (b / name).write_text(json.dumps(value))
    seal(b, {"fixture": True})
    lock["bundle_manifest_sha256"] = assets.digest(b / "manifest.json")
    lock["encoder_manifest_sha256"] = assets.digest(e / "manifest.json")
    monkeypatch.setattr(runtime, "selection_lock", lambda: lock)
    monkeypatch.setattr(
        runtime,
        "_dependencies",
        lambda: (np, torch, FakeEncoder, prepare, constrain, predictions, MultiTaskMLP),
    )
    return b, e, lock


def load(staged):
    return runtime.load_ac_bundle(staged[0], staged[1])


def test_four_models_mapping_constraints_and_service(staged):
    rt = load(staged)
    assert len(rt.models) == 4
    service = Output01InferenceService(Output01Adapter(rt))
    out = service.predict_batch(
        [{"caption": "आज yoga practice", "platform": "INSTAGRAM", "content_item_id": "one"}]
    )[0]
    assert out.status == "completed" and out.content_item_id == "one" and out.input_index == 0
    assert out.category.id == "food_and_cooking" and out.intent.id == "teach"
    assert out.subcategory.name.startswith("Food & cooking >")
    assert len(out.editorial_format) == 2 and len(out.unavailable_tags) == 47
    assert not {t.id for t in out.subject_tags} & set(out.unavailable_tags)
    assert out.model_version.endswith(staged[2]["bundle_manifest_sha256"])
    assert out.score_semantics == "uncalibrated_model_score"
    assert len(rt.encoder.calls) == 1


@pytest.mark.parametrize(
    ("caption", "gated"),
    [
        ("😀😀", True),
        ("", True),
        ("https://example.com", True),
        ("#viral #ad", True),
        ("#yoga", False),
        ("नमस्ते", False),
        ("Aaj yoga karte hain", False),
    ],
)
def test_gate_exact_and_no_fake_vector(staged, caption, gated):
    rt = load(staged)
    out = rt.predict_batch([{"caption": caption, "platform": "youtube"}])[0]
    assert (out.status == "gated") == gated
    assert bool(rt.encoder.calls) != gated
    if gated:
        assert out.category.name == "Unclear" and out.category.score is None and out.gate_reason
        assert set(out.head_execution_status.values()) == {"not_executed"}


def test_row_failure_identity_stored_hashtags_and_truncation(staged):
    rt = load(staged)
    rows = rt.predict_batch(
        [
            {"caption": 7, "platform": "youtube", "content_item_id": "bad"},
            {
                "caption": "",
                "platform": "instagram",
                "stored_hashtags": ["yoga"],
                "content_item_id": "stored",
            },
            {"caption": "योग " * 300, "platform": "youtube", "content_item_id": "long"},
        ]
    )
    assert [r.status for r in rows] == ["failed", "completed", "completed"]
    assert [(r.input_index, r.content_item_id) for r in rows] == [
        (0, "bad"),
        (1, "stored"),
        (2, "long"),
    ]
    assert rows[0].error_code == "invalid_input" and rows[0].category is None
    assert rows[2].truncated and rows[2].original_token_count > 128
    assert "truncated_at_128_tokens" in rows[2].review_flags
    text = rt.encoder.calls[0][0]
    assert text == prepare("", ["yoga"], rt.metadata["preprocessing"])["model_text"]
    assert text.startswith("query: ") and not text.startswith("query: query:")


def test_inference_failure_isolated_and_reload_deterministic(staged):
    record = {"caption": "yoga today", "platform": "instagram"}
    first = load(staged).predict_batch([record])[0]
    second = load(staged).predict_batch([record])[0]
    assert first.model_dump(exclude={"timing_ms"}) == second.model_dump(exclude={"timing_ms"})
    rows = load(staged).predict_batch([record, {"caption": "BREAK_ENCODER", "platform": "youtube"}])
    assert [r.status for r in rows] == ["completed", "failed"] and rows[1].category is None
    assert rows[1].error_code == "embedding_failed"


def test_init_missing_corrupt_mapping_and_no_download(staged):
    b, e, lock = staged
    assert (
        assets.verify_assets(b, e, lock=lock)["config"]["heads"]["category"]["epoch_zero_based"]
        == 18
    )
    (b / "models/epoch_005.pt").write_bytes(b"corrupt")
    with pytest.raises(assets.Output01InitializationError, match="verification"):
        load(staged)
    with pytest.raises(assets.Output01InitializationError):
        runtime.load_ac_bundle(b / "missing", e)
    with pytest.raises(assets.Output01InitializationError):
        runtime.load_ac_bundle(b, e, device="mps")


def test_changed_mapping_cannot_hide_behind_new_manifest(staged):
    b, e, lock = staged
    c = json.loads((b / "bundle.json").read_text())
    c["heads"]["intent"]["matching_trunk_epoch"] = 18
    (b / "bundle.json").write_text(json.dumps(c))
    seal(b, {"fixture": True})
    lock["bundle_manifest_sha256"] = assets.digest(b / "manifest.json")
    with pytest.raises(assets.Output01InitializationError) as ex:
        load(staged)
    assert ex.value.code == "asset_contract_mismatch"


def test_schema_strictness_and_invalid_combinations(staged):
    with pytest.raises(ValidationError):
        CaptionInput(caption=42, platform="youtube")
    row = load(staged).predict_batch([{"caption": "", "platform": "youtube"}])[0].model_dump()
    row["category"]["score"] = 1
    with pytest.raises(ValidationError):
        CaptionPrediction.model_validate(row)


def test_lazy_import_without_ML_extras():
    script = """import builtins
original=builtins.__import__
def guarded(name,*a,**kw):
    if name.split('.')[0] in {'torch','transformers','numpy','sklearn','pyarrow','experiments'}:raise AssertionError('ML import: '+name)
    return original(name,*a,**kw)
builtins.__import__=guarded
from backend.app.ml.inference.output01 import Output01Adapter
from backend.app.services.output01_inference import Output01InferenceService
from backend.app.schemas.output01_ac import CaptionInput
"""
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, check=True, capture_output=True)


def test_fastapi_health_starts_without_ML_extras():
    script = """import os,sys,builtins
sys.path.insert(0,'backend')
os.environ['DATABASE_URL']='sqlite+pysqlite:///:memory:'
from pydantic_settings import BaseSettings
original_init=BaseSettings.__init__
def no_env_file(self,*a,**kw):
    kw['_env_file']=None
    return original_init(self,*a,**kw)
BaseSettings.__init__=no_env_file
original=builtins.__import__
def guarded(name,*a,**kw):
    if name.split('.')[0] in {'torch','transformers','numpy','sklearn','pyarrow','experiments'}:raise AssertionError('ML import: '+name)
    return original(name,*a,**kw)
builtins.__import__=guarded
from app.main import app
from fastapi.testclient import TestClient
with TestClient(app) as client:
    response=client.get('/health')
    assert response.status_code==200 and response.json()['status']=='ok'
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_sample_provenance_uses_fixtures_and_rejects_test_scope(tmp_path):
    import csv

    from scripts.output01_ac_runtime import safe_sample

    audit = {
        "selected": 50,
        "membership_rows_excluded": 95877,
        "post_id_overlap_with_95877": 0,
        "snapshot_model_input_overlap": 0,
        "original_protected_and_internal_test_creators_excluded": True,
        "exploratory_not_independent_accuracy_evaluation": True,
    }
    (tmp_path / "selection_audit.json").write_text(json.dumps(audit))
    records = [
        {
            "post_id": str(i),
            "caption": "@fixture" if i == 0 else "fixture caption",
            "stored_hashtags": None,
        }
        for i in range(50)
    ]
    (tmp_path / "captions_25_instagram_25_youtube.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records)
    )
    with (tmp_path / "captions_review.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["post_id", "caption", "platform"])
        w.writeheader()
        for r in records:
            w.writerow(
                {
                    "post_id": r["post_id"],
                    "caption": "'" + r["caption"] if r["caption"].startswith("@") else r["caption"],
                    "platform": "INSTAGRAM" if int(r["post_id"]) < 25 else "YOUTUBE",
                }
            )
    seal(tmp_path, {"fixture": True})
    selected, _ = safe_sample(tmp_path)
    assert len(selected) == 50 and selected[0]["caption"] == "@fixture"
    audit["post_id_overlap_with_95877"] = 1
    (tmp_path / "selection_audit.json").write_text(json.dumps(audit))
    seal(tmp_path, {"fixture": True})
    with pytest.raises(ValueError, match="non-Test"):
        safe_sample(tmp_path)


def test_low_score_is_review_only_and_heads_share_unique_trunks(staged):
    rt = load(staged)
    rt.models[18].heads["category"].bias.data.zero_()
    calls = {epoch: 0 for epoch in rt.models}

    def hook(epoch):
        def count(*args):
            calls[epoch] += 1

        return count

    handles = [m.trunk.register_forward_hook(hook(epoch)) for epoch, m in rt.models.items()]
    out = rt.predict_batch([{"caption": "fixture yoga today", "platform": "instagram"}])[0]
    assert out.status == "completed" and out.category.name != "Unclear"
    assert "category_score_below_0.50_uncalibrated" in out.review_flags
    assert all(n == 1 for n in calls.values())
    for h in handles:
        h.remove()


def test_environment_config_missing_is_typed_and_old_loader_remains(monkeypatch):
    monkeypatch.delenv("OUTPUT01_BUNDLE_DIR", raising=False)
    monkeypatch.delenv("OUTPUT01_ENCODER_DIR", raising=False)
    with pytest.raises(assets.Output01InitializationError) as ex:
        Output01Adapter.load_ac_from_env()
    assert ex.value.code == "assets_not_configured"
    assert callable(Output01Adapter.load) and callable(Output01Adapter.load_ac)
