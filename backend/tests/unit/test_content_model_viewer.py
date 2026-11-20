"""Content review composition; fixture inputs only, no database or model fitting."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare
from experiments.output_02.brandbridge_output02.config import CLASSES, load_config
from tools.output01_viewer.commercial import CapturedEncoder, worker

ROOT = Path(__file__).resolve().parents[3]


def test_encoder_capture_preserves_values_and_encodes_once():
    class Encoder:
        calls = 0

        def lengths(self, texts):
            return [len(t) for t in texts]

        def encode(self, texts):
            self.calls += 1
            return np.tile(np.r_[1.0, np.zeros(383)].astype(np.float32), (len(texts), 1))

    original = Encoder()
    capture = CapturedEncoder(original)
    vectors = capture.encode(["query: fixture"])
    key = hashlib.sha256(b"query: fixture").hexdigest()
    assert capture.vectors[key] == vectors[0].tolist()
    assert original.calls == 1
    assert capture.lengths(["abc"]) == [3]


def test_commercial_worker_rules_vectors_failures_and_no_fit(monkeypatch):
    from experiments.output_02.brandbridge_output02 import artifacts

    config = load_config(ROOT / "experiments/output_02/configs/method_01.yaml")
    asset = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())

    class Estimator:
        classes_ = np.arange(4)
        calls = 0

        def predict_proba(self, x):
            assert x.shape == (1, 397)
            self.calls += 1
            return np.array([[0.1, 0.1, 0.1, 0.7]])

    model = Estimator()
    bundle = {
        "estimator": model,
        "config": config,
        "variant": "full",
        "model_version": "fixture",
        "thresholds": {
            c: {"high": {"threshold": 1.01}, "medium": {"threshold": 1.01}} for c in CLASSES[:3]
        },
    }
    monkeypatch.setattr(artifacts, "load_bundle", lambda _: (bundle, asset))
    caption = "Cooking recipe guide"
    pre = prepare(caption, None, asset)
    base = {
        "post_id": "p1",
        "creator_id": "c1",
        "caption": caption,
        "model_text_hash": hashlib.sha256(pre["model_text"].encode()).hexdigest(),
        "embedding": np.r_[1.0, np.zeros(383)].tolist(),
        "embedding_origin": "shared_live_output01",
    }
    result = worker(
        "unused",
        [
            {"caption": "#ad"},
            {"caption": "✨✨"},
            base,
            {"caption": "Uncached text"},
            {"caption": 123},
            dict(base, model_text_hash="stale"),
        ],
    )
    assert result[0]["commercial_intent"] == "Brand-sponsored" and result[0]["ci_probs"] == {}
    assert result[1]["commercial_intent"] == "Organic" and result[1]["needs_review"]
    assert result[2]["status"] == "completed" and model.calls == 1
    assert [r["status"] for r in result[3:]] == ["pending", "failed", "failed"]
    assert result[2]["embedding_origin"] == "shared_live_output01"
    assert all("embedding" not in r for r in result)


def test_commercial_not_configured_has_no_fallback(monkeypatch):
    from tools.output01_viewer.commercial import CommercialAdapter

    monkeypatch.delenv("OUTPUT02_PYTHON", raising=False)
    monkeypatch.delenv("OUTPUT02_SELECTION_DIR", raising=False)
    assert CommercialAdapter.from_env() is None
    monkeypatch.setenv("OUTPUT02_PYTHON", "unused")
    with pytest.raises(ValueError, match="explicitly"):
        CommercialAdapter.from_env()
