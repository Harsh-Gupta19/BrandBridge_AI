"""Deterministic fake-encoder tests: no network, GPU, database or downloaded model."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("matplotlib")

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    encode_cache,
    load_vectors,
    prepare_mapping,
    token_summary,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.config import (
    EncoderConfig,
    FrozenConfig,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
    encoder_input,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.inference import (
    load_bundle,
    predict_captions,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.runner import (
    candidate_settings,
    run,
)
from app.ml.training.category_classification.config import ExperimentConfig, digest
from app.ml.training.category_classification.data_contract import verified_captions
from app.ml.training.category_classification.dataset import save_dataset

LABELS = [
    "art",
    "auto",
    "beauty",
    "comedy",
    "dance",
    "education",
    "fashion",
    "film",
    "finance",
    "fitness",
    "food",
    "gaming",
    "kids",
    "lifestyle",
    "music",
    "nutrition",
    "parenting",
    "pets",
    "sports",
    "sustainability",
    "tech",
    "travel",
    "yoga",
]


class FakeEncoder:
    def __init__(self, fail_after=None, revision="0" * 40):
        self.config = EncoderConfig(device="cpu", revision=revision, chunk_size=16, batch_size=4)
        self.identity = {
            **self.config.model_dump(),
            "actual_device": "cpu",
            "fixture_encoder": True,
        }
        self.device = "cpu"
        self.calls = 0
        self.fail_after = fail_after
        self.loading_seconds = 0.0

    def lengths(self, inputs):
        return [len(value.split()) + 2 for value in inputs]

    def encode(self, inputs):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise RuntimeError("fixture interruption")
        if not inputs:
            return np.empty((0, 768), dtype=np.float32)
        values = np.array(
            [np.resize(np.array(list(bytes.fromhex(digest(text)))), 768) + 1 for text in inputs],
            dtype=np.float32,
        )
        return values / np.linalg.norm(values, axis=1, keepdims=True)

    def memory(self):
        return {"fixture_only": True}


@pytest.fixture
def dataset(tmp_path):
    rows = []
    for category in LABELS:
        for creator in range(4):
            for post in range(2):
                rows.append(
                    {
                        "post_id": f"{category}_{creator}_{post}",
                        "creator_id": f"{category}_{creator}",
                        "caption": f"English हिन्दी {category} {creator}_{post} 🙂",
                        "category": category,
                        "creator_role": "pool",
                        "data_provenance": "SYNTHETIC" if post else "PUBLIC_OBSERVABLE",
                    }
                )
    rows[0]["caption"] = "long " * 600 + "unique"
    raw = pd.DataFrame(rows)
    path = tmp_path / "dataset"
    metadata = save_dataset(raw, path, ExperimentConfig(), {"fixture": True})
    frame, _, audit = verified_captions(path, metadata["dataset_hash"], metadata["split_hash"])
    config = FrozenConfig(
        dataset_dir=str(path),
        expected_dataset_hash=metadata["dataset_hash"],
        expected_split_hash=metadata["split_hash"],
        output_root=str(tmp_path / "outputs"),
        cache_root=str(tmp_path / "cache"),
        method01_archive=str(tmp_path / "archive"),
        encoder=EncoderConfig(device="cpu", revision="0" * 40, chunk_size=16, batch_size=4),
        smoke_size=8,
        inference_benchmark_size=8,
    )
    archive = Path(config.method01_archive)
    archive.mkdir()
    (archive / "archive_manifest.json").write_text(
        json.dumps(
            {
                "fingerprints": {
                    "dataset_sha256": metadata["dataset_hash"],
                    "split_sha256": metadata["split_hash"],
                },
                "taxonomy": {"labels": LABELS},
            }
        )
    )
    pd.DataFrame(
        [
            {"candidate": "fixture_method01_LR", "macro_f1": 0.0},
            {"candidate": "fixture_method01_SVM", "macro_f1": 0.0},
        ]
    ).to_csv(archive / "comparison.csv", index=False)
    return frame, config, audit


def test_prefix_unicode_and_empty_handling():
    assert (
        encoder_input("  हिंदी  #food 🙂 @chef https://example.com ")
        == "query: हिंदी #food 🙂 BBMENTION BBURL"
    )
    assert encoder_input(encoder_input("Hinglish अच्छा")) == "query: Hinglish अच्छा"
    assert encoder_input("") == "query: "
    assert FakeEncoder().encode([]).shape == (0, 768)
    assert predict_captions(None, FakeEncoder(), []) == []
    with pytest.raises(ValueError, match="nonblank"):
        predict_captions(None, FakeEncoder(), [" "])


def test_dataset_hashes_and_protected_boundaries(dataset):
    data, config, _ = dataset
    with pytest.raises(ValueError, match="fingerprints"):
        verified_captions(Path(config.dataset_dir), "wrong", config.expected_split_hash)
    altered = data.copy()
    altered.loc[0, "creator_role"] = "test_only"
    with pytest.raises(ValueError, match="protected"):
        prepare_mapping(altered, FakeEncoder())
    train = set(data.loc[data.split.eq("Train"), "creator_id"])
    dev = set(data.loc[data.split.eq("Development"), "creator_id"])
    assert not train & dev


def test_cache_resume_alignment_invalidation_and_truncation(dataset, tmp_path):
    data, config, _ = dataset
    encoder = FakeEncoder(fail_after=1)
    mapping, inputs = prepare_mapping(data, encoder)
    assert mapping.truncated.sum() == 1 and token_summary(mapping)
    context = {
        "dataset_hash": config.expected_dataset_hash,
        "split_hash": config.expected_split_hash,
    }
    with pytest.raises(RuntimeError, match="interruption"):
        encode_cache(tmp_path / "cache", mapping, inputs, encoder, context)
    partial = next((tmp_path / "cache").glob("*/manifest.json"))
    assert json.loads(partial.read_text())["status"] == "failed"
    with pytest.raises(ValueError, match="incomplete"):
        load_vectors(partial.parent, data.post_id.tolist())
    resumed = FakeEncoder()
    path = encode_cache(tmp_path / "cache", mapping, inputs, resumed, context)
    reverse_ids = data.post_id.iloc[::-1].tolist()
    vectors, aligned, _ = load_vectors(path, reverse_ids)
    assert aligned.post_id.tolist() == reverse_ids
    expected = resumed.encode([encoder_input(v) for v in data.iloc[::-1].processed_caption])
    np.testing.assert_allclose(vectors, expected)
    before = resumed.calls
    assert encode_cache(tmp_path / "cache", mapping, inputs, resumed, context) == path
    assert resumed.calls == before
    other = FakeEncoder(revision="1" * 40)
    different = encode_cache(tmp_path / "cache", mapping, inputs, other, context)
    assert different != path and path.exists()
    state = json.loads((path / "manifest.json").read_text())
    chunk = path / state["chunks"][0]["file"]
    with chunk.open("ab") as stream:
        stream.write(b"tamper")
    with pytest.raises(ValueError, match="checksum"):
        load_vectors(path, reverse_ids)


def test_train_only_classifier_and_bundle_consistency(dataset, tmp_path, monkeypatch):
    data, config, _ = dataset
    encoder = FakeEncoder()
    mapping, inputs = prepare_mapping(data, encoder)
    context = {
        "dataset_hash": config.expected_dataset_hash,
        "split_hash": config.expected_split_hash,
    }
    path = encode_cache(tmp_path / "cache", mapping, inputs, encoder, context)
    from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS import (
        runner,
    )

    real = runner.LogisticRegression
    calls = []

    # Do not pickle a local spy class; inspect a wrapper around the original fit instead.
    original_fit = real.fit

    def record_fit(self, features, labels, *args, **kwargs):
        calls.append((features.copy(), np.array(labels)))
        return original_fit(self, features, labels, *args, **kwargs)

    monkeypatch.setattr(real, "fit", record_fit)
    output = run(config, path, encoder, tune=False, command=["fixture-only"])
    assert len(calls) == 1
    expected, _, _ = load_vectors(path, data.loc[data.split.eq("Train"), "post_id"].tolist())
    np.testing.assert_array_equal(calls[0][0], expected)
    np.testing.assert_array_equal(
        calls[0][1], data.loc[data.split.eq("Train"), "category"].to_numpy()
    )
    model, restored, _ = load_bundle(output / "inference_bundle_manifest.json", encoder=encoder)
    assert (
        predict_captions(model, restored, ["खाना 🙂"])[0]["probabilities"].keys()
        == dict.fromkeys(LABELS).keys()
    )
    original = predict_captions(model, encoder, ["खाना 🙂"])
    assert original == predict_captions(model, restored, ["खाना 🙂"])
    predictions = pd.read_parquet(output / "predictions.parquet")
    assert set(predictions.post_id) == set(data.loc[data.split.eq("Development"), "post_id"])
    assert [c for c in predictions if c.startswith("probability__")] == [
        "probability__" + label for label in LABELS
    ]
    assert (output / "report.html").exists()
    config.search = {"C": [1.0], "class_weight": [None, "balanced"]}
    tuned = run(config, path, encoder, tune=True, command=["fixture-only"])
    results = json.loads((tuned / "manifest.json").read_text())
    assert results["actual_classifier_fits"] == 1
    assert len(calls) == 2
    trials = pd.read_csv(tuned / "tuning_results.csv")
    assert trials.iloc[1].reused_baseline == str(output)


def test_search_is_six_and_ordered():
    config = FrozenConfig()
    choices = candidate_settings(config, True)
    assert len(choices) == 6 and choices[3] == {"C": 1.0, "class_weight": "balanced"}
    config.max_candidates = 5
    with pytest.raises(ValueError, match="six-candidate"):
        candidate_settings(config, True)


@pytest.mark.skipif(
    __import__("os").environ.get("BB_REAL_ENCODER_SMOKE") != "1",
    reason="opt-in real pinned encoder; ordinary tests are offline",
)
def test_opt_in_real_encoder():
    from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
        validate_vectors,
    )
    from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
        E5Encoder,
    )

    encoder = E5Encoder(EncoderConfig(device="cpu"))
    vectors = encoder.encode([encoder_input("Hello दुनिया 🙂")])
    validate_vectors(vectors, 1)
