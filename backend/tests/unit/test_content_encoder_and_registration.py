"""The pinned cluster encoder wrapper, and registration fields built from the staged bundles.

The real-bundle checks run only when OUTPUT01_BUNDLE_DIR / OUTPUT01_ENCODER_DIR /
OUTPUT02_BUNDLE_DIR / OUTPUT03_BUNDLE_DIR are set (bundles are never in the repository).
"""

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from app.ai.embeddings.search_encoder import EncoderUnavailable
from app.core import content_policy as policy
from app.ml.inference import content_encoder
from app.ml.inference.content_encoder import PinnedContentEncoder
from app.services import content_models as cm


def staged_encoder(tmp_path, *, revision=policy.ENCODER_REVISION, model=policy.ENCODER_NAME):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "model.safetensors").write_bytes(b"fixture weights")
    (tmp_path / "encoder_reference.json").write_text(json.dumps(
        {"model_id": model, "encoder_revision": revision, "tokenizer_revision": revision}))
    return tmp_path


def test_revision_comes_from_encoder_reference_not_the_folder_name(tmp_path, monkeypatch):
    folder = staged_encoder(tmp_path / "any-folder-name")
    monkeypatch.setattr(content_encoder, "ENCODER_WEIGHTS_SHA256",
                        hashlib.sha256(b"fixture weights").hexdigest())
    encoder = PinnedContentEncoder(folder)
    assert encoder.revision == policy.ENCODER_REVISION and encoder.name == policy.ENCODER_NAME
    assert encoder.model is None  # nothing loaded until a text is encoded


@pytest.mark.parametrize("kwargs, message", [
    ({"revision": "0" * 40}, "different revision"),
    ({"model": "intfloat/other"}, "different model"),
    ({}, "does not match the pinned weights"),
])
def test_wrong_model_revision_or_weights_are_refused(tmp_path, kwargs, message):
    with pytest.raises(EncoderUnavailable, match=message):
        PinnedContentEncoder(staged_encoder(tmp_path, **kwargs))


def test_from_env_needs_the_encoder_folder(monkeypatch):
    monkeypatch.delenv("OUTPUT01_ENCODER_DIR", raising=False)
    with pytest.raises(EncoderUnavailable, match="OUTPUT01_ENCODER_DIR"):
        PinnedContentEncoder.from_env()


def _staged(*keys):
    values = [os.environ.get(k) for k in keys]
    if not all(values):
        pytest.skip("Set " + " and ".join(keys) + " to check the staged bundles")
    return [Path(v) for v in values]


def test_staged_encoder_verifies_and_encodes_both_roles():
    pytest.importorskip("sentence_transformers")
    (folder,) = _staged("OUTPUT01_ENCODER_DIR")
    encoder = PinnedContentEncoder(folder)
    passage = encoder.documents([type("D", (), {"text": "Paneer tikka at home"})()])
    query = encoder.query("Paneer tikka at home")
    assert passage.shape == (1, 384) and query.shape == (384,)
    assert float(passage[0] @ query) < 0.9999  # query: and passage: give different vectors


def test_registrations_from_the_staged_bundles():
    o1, enc, o2, o3 = _staged("OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR",
                              "OUTPUT02_BUNDLE_DIR", "OUTPUT03_BUNDLE_DIR")
    out01 = cm.output01(o1, enc, trained_at=datetime(2026, 11, 12)).fields
    assert out01["algorithm"] == "matching_trunk_per_head_mlp_v1"
    assert out01["feature_version"] == "output01_preprocess_v1"
    assert out01["encoder_revision"] == policy.ENCODER_REVISION
    assert len(out01["unavailable_label_ids"]) == 47
    assert out01["metrics"]["validation_status"] == "not_human_reviewed"
    assert out01["metrics"]["trained_at_source"] == "given"
    bound = cm.output01(o1, enc, trained_at=datetime(2026, 11, 19),
                        trained_at_source="git_first_commit_upper_bound:23a50f4d").fields
    assert bound["metrics"]["trained_at_source"] == "git_first_commit_upper_bound:23a50f4d"
    out02 = cm.auxiliary("02", o2).fields
    assert "Brand-sponsored:high" in out02["metrics"]["classifier_unattainable_bands"]
    assert out02["trained_at"].isoformat().startswith("2026-11-20T05:20:14")
    out03 = cm.auxiliary("03", o3).fields
    assert out03["encoder_name"] is None and out03["feature_version"] == "output03_lang_text_v1"
    for fields in (out01, out02, out03):
        assert fields["taxonomy_version"] == "1.1-draft" and "?" not in fields["artifact_path"]
