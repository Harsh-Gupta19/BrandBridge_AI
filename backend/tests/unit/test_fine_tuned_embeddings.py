"""Method 04 fixture coverage; no network, database, pretrained weights or accelerator."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import torch
from safetensors.torch import save_file

from app.ml.evaluation.category_classification import evaluate
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    encode_cache,
    load_vectors,
    prepare_mapping,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.config import (
    EncoderConfig,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
    encoder_input,
)
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.inference import (
    predict_captions,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.checkpoint import (
    restore_checkpoint,
    save_checkpoint,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.cli import (
    main,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.config import (
    MetricConfig,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.encoder import (
    pooled,
    triplet_loss,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.sampling import (
    sample_triplets,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.stages import (
    load_bundle,
    save_bundle,
    subset_reports,
)
from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.training import (
    update_window,
)


def frame():
    return pd.DataFrame(
        [
            dict(
                post_id=f"p{i}",
                category="food" if i < 3 else "travel",
                creator_id=f"c{i}",
                identity_group=f"i{i}",
                group_id=f"g{i}",
                creator_role="pool",
                split="Train",
                included=True,
                data_provenance="SYNTHETIC",
                original_caption=text,
                processed_caption=text,
            )
            for i, text in enumerate(
                [
                    "apple stew",
                    "roast vegetables",
                    "soup kitchen",
                    "mountain expedition",
                    "beach day",
                    "city sightseeing",
                ]
            )
        ]
    )


def test_sampling_is_deterministic_cross_group_and_epoch_specific():
    data = frame()
    first, outcomes, audit = sample_triplets(data, 42, 0)
    pd.testing.assert_frame_equal(first, sample_triplets(data.sample(frac=1), 42, 0)[0])
    assert audit["valid_triplets"] == len(data)
    assert not first.equals(sample_triplets(data, 42, 1)[0])
    indexed = data.set_index("post_id")
    for t in first.itertuples():
        a, p, n = [indexed.loc[x] for x in [t.anchor_id, t.positive_id, t.negative_id]]
        assert a.category == p.category != n.category
        assert len({a.group_id, p.group_id, n.group_id}) == 3
    assert outcomes.status.eq("valid").all()


@pytest.mark.parametrize(
    "field,value", [("split", "Development"), ("creator_role", "test_only"), ("included", False)]
)
def test_sampling_protected_boundaries(field, value):
    data = frame()
    data.loc[0, field] = value
    with pytest.raises(ValueError):
        sample_triplets(data, 42, 0)


def test_templates_and_single_group_never_fall_back():
    data = frame()
    data.loc[:2, "processed_caption"] = ["Meal #one 12", "Meal #two 23", "Meal #three 42"]
    triplets, outcomes, audit = sample_triplets(data, 42, 0)
    assert outcomes.loc[outcomes.category.eq("food"), "status"].eq("no_valid_positive").all()
    assert "food" in audit["categories_without_valid_anchors"]
    assert audit["rejections"]["template_duplicate"] > 0
    data = frame()
    data.loc[:2, "group_id"] = "same"
    assert (
        sample_triplets(data, 42, 0)[1]
        .query("category == 'food'")
        .status.eq("no_valid_positive")
        .all()
    )


def test_exact_duplicate_rejection():
    data = frame()
    data.loc[:2, "processed_caption"] = "same caption"
    _, _, audit = sample_triplets(data, 42, 0)
    assert audit["rejections"]["exact_duplicate"] > 0


def test_known_triplet_loss_and_masked_pooling():
    values = torch.tensor([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    assert triplet_loss(values, 0.2).item() == 0
    values = torch.tensor([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0]])
    assert triplet_loss(values, 0.2).item() == pytest.approx(1.2)
    hidden = torch.tensor([[[1.0, 0.0], [0.0, 1.0], [999.0, 999.0]]])
    assert torch.allclose(
        pooled(hidden, torch.tensor([[1, 1, 0]])), torch.tensor([[2**-0.5, 2**-0.5]])
    )
    with pytest.raises(ValueError):
        pooled(hidden, torch.zeros(1, 3))
    assert encoder_input("query: query: नमस्ते #Food 42") == "query: नमस्ते #Food 42"


class TinyModel(torch.nn.Linear):
    def __init__(self):
        super().__init__(4, 3, bias=False)

    def save_pretrained(self, path, **kwargs):
        save_file(self.state_dict(), Path(path) / "model.safetensors")


class TinyEncoder:
    def __init__(self):
        self.model = TinyModel()
        self.config = EncoderConfig(device="cpu", batch_size=2, chunk_size=2)
        self.identity = {"adapted_sha256": "fixture-a", "tokenizer": "fixture"}

    def forward(self, inputs):
        values = torch.tensor(
            [
                [len(x) / 30, sum(map(ord, x)) % 17 / 10, sum(map(ord, x)) % 11 / 10, 1.0]
                for x in inputs
            ]
        )
        return torch.nn.functional.normalize(self.model(values), dim=1), 16

    def lengths(self, inputs):
        return [len(x) for x in inputs]

    def encode(self, inputs):
        # Cheap deterministic unit vectors for cache / classifier bundle fixtures.
        values = np.zeros((len(inputs), 768), np.float32)
        for i, x in enumerate(inputs):
            values[i, sum(map(ord, x)) % 768] = 1.0
        return values


@pytest.mark.parametrize("rows", [3, 5, 8])
def test_accumulation_partial_windows_and_encoder_updates(rows):
    torch.manual_seed(4)
    first = TinyEncoder()
    second = copy.deepcopy(first)
    sampled = sample_triplets(frame(), 42, 0)[0]
    triplets = pd.concat([sampled, sampled], ignore_index=True).head(rows)
    texts = frame().set_index("post_id").processed_caption.to_dict()
    config = MetricConfig(margin=1.8, microbatch=1, gradient_clip=100.0)
    optimizer = torch.optim.SGD(first.model.parameters(), lr=0.01)
    other = torch.optim.SGD(second.model.parameters(), lr=0.01)
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda _: 1.0)
    before = first.model.weight.detach().clone()
    result = update_window(first, texts, triplets, optimizer, scheduler, config)
    inputs = [
        encoder_input(texts[p])
        for key in ["anchor_id", "positive_id", "negative_id"]
        for p in triplets[key]
    ]
    v, _ = second.forward(inputs)
    triplet_loss(v, config.margin).mean().backward()
    other.step()
    assert torch.allclose(first.model.weight, second.model.weight, atol=1e-7)
    assert not torch.equal(before, first.model.weight)
    assert result["texts"] == rows * 3


def test_checkpoint_roundtrip_and_incompatible_resume(tmp_path):
    encoder = TinyEncoder()
    optimizer = torch.optim.AdamW(encoder.model.parameters(), lr=0.001)
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda _: 1.0)
    triplets = sample_triplets(frame(), 42, 0)[0].head(2)
    texts = frame().set_index("post_id").processed_caption.to_dict()
    update_window(encoder, texts, triplets, optimizer, scheduler, MetricConfig(margin=1.8))
    tokenizer = SimpleNamespace(
        save_pretrained=lambda p: (Path(p) / "tokenizer.json").write_text("{}")
    )
    cursor = {"global_step": 1, "next_triplet": 2, "epoch": 0}
    path = save_checkpoint(
        tmp_path / "checkpoints",
        encoder.model,
        tokenizer,
        optimizer,
        scheduler,
        cursor,
        {"fixture": 1},
        "cpu",
        "fixture",
    )
    replacement = TinyEncoder()
    new_optimizer = torch.optim.AdamW(replacement.model.parameters(), lr=0.001)
    new_scheduler = torch.optim.lr_scheduler.LambdaLR(new_optimizer, lambda _: 1.0)
    assert (
        restore_checkpoint(
            path, replacement.model, new_optimizer, new_scheduler, {"fixture": 1}, "cpu"
        )
        == cursor
    )
    assert torch.equal(encoder.model.weight, replacement.model.weight)
    assert new_optimizer.state_dict()["state"]
    with pytest.raises(ValueError, match="incompatible"):
        restore_checkpoint(
            path, replacement.model, new_optimizer, new_scheduler, {"fixture": 2}, "cpu"
        )


def test_adapted_cache_checksum_identity_and_alignment(tmp_path):
    data, encoder = frame(), TinyEncoder()
    mapping, inputs = prepare_mapping(data, encoder)
    a = encode_cache(tmp_path, mapping, inputs, encoder, {"adapted_weights_sha256": "a"})
    b = encode_cache(tmp_path, mapping, inputs, encoder, {"adapted_weights_sha256": "b"})
    assert a != b
    values, aligned, _ = load_vectors(a, list(reversed(data.post_id)))
    assert aligned.post_id.tolist() == list(reversed(data.post_id))
    assert np.array_equal(values, encoder.encode(list(reversed(inputs))))
    with pytest.raises(ValueError):
        load_vectors(a, ["missing"])


def test_bundle_consistency_and_ordering(tmp_path):
    from sklearn.linear_model import LogisticRegression

    encoder = TinyEncoder()
    data = frame()
    inputs = data.processed_caption.map(encoder_input).tolist()
    classifier = LogisticRegression().fit(encoder.encode(inputs), data.category)
    tokenizer = SimpleNamespace(
        save_pretrained=lambda p: (Path(p) / "tokenizer.json").write_text("{}")
    )
    optimizer = torch.optim.AdamW(encoder.model.parameters())
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda _: 1.0)
    checkpoint = save_checkpoint(
        tmp_path / "checkpoints",
        encoder.model,
        tokenizer,
        optimizer,
        scheduler,
        {"global_step": 0},
        {},
        "cpu",
        "fixture",
    )
    save_bundle(tmp_path, classifier, MetricConfig(), checkpoint)
    loaded, _, _ = load_bundle(tmp_path / "inference_bundle_manifest.json", encoder=encoder)
    assert predict_captions(loaded, encoder, ["apple stew"]) == predict_captions(
        classifier, encoder, ["apple stew"]
    )
    (tmp_path / "label_map.json").write_text('["wrong"]')
    with pytest.raises(ValueError, match="checksum"):
        load_bundle(tmp_path / "inference_bundle_manifest.json", encoder=encoder)


@pytest.mark.parametrize("action", ["train", "resume", "encode", "baseline", "tune"])
def test_full_stage_gates_before_data_access(action):
    with pytest.raises(ValueError, match="requires"):
        main([action])


def test_fixed_vs_supported_metric_ordering(tmp_path):
    data = frame().iloc[:3].copy()
    data["data_provenance"] = "PUBLIC_OBSERVABLE"
    data["truncated"] = False
    data["template_overlap"] = False
    predicted = np.array(["food"] * len(data))
    scores, _, _ = evaluate(data, predicted, ["food", "travel"])
    assert scores["macro_f1"] == 0.5
    subset_reports(data, predicted, ["food", "travel"], tmp_path)
    values = pd.read_csv(tmp_path / "data_provenance_metrics.csv")
    assert values.fixed_23_macro_f1.iloc[0] == 0.5
    assert values.true_supported_macro_f1.iloc[0] == 1.0


def test_config_pinned_and_cache_separate():
    with pytest.raises(ValueError):
        MetricConfig(encoder=EncoderConfig(revision="0" * 40, device="cuda"))
    with pytest.raises(ValueError):
        MetricConfig(
            cache_root="experiments/category_classification/outputs/method02_embedding_cache"
        )


def test_classifier_train_only_boundary():
    from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.stages import (
        fit_train_classifier,
    )

    data, encoder = frame(), TinyEncoder()
    vectors = encoder.encode(data.processed_caption.map(encoder_input).tolist())
    result = fit_train_classifier(
        MetricConfig(), {"C": 1.0, "class_weight": "balanced"}, vectors, data
    )
    assert list(result.classes_) == ["food", "travel"]
    data.loc[0, "split"] = "Development"
    with pytest.raises(ValueError, match="Train only"):
        fit_train_classifier(MetricConfig(), {"C": 1.0, "class_weight": "balanced"}, vectors, data)


@pytest.mark.parametrize("tune", [False, True])
def test_complete_fixture_classifier_stage_keeps_all_train_records(tmp_path, monkeypatch, tune):
    """Exercise stage orchestration/report contracts without a real encoder or dataset."""
    from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS import (
        stages,
    )
    from app.ml.training.category_classification.config import file_hash

    data = frame().replace({"category": {"travel": "nutrition"}})
    development = data.iloc[[0, 3]].copy()
    development["post_id"] = ["dev-food", "dev-nutrition"]
    development["creator_id"] = ["dev-c1", "dev-c2"]
    development["split"] = "Development"
    data = pd.concat([data, development], ignore_index=True)
    data["template_hash"] = data.processed_caption
    encoder = TinyEncoder()
    encoder.loading_seconds = 0.0
    encoder.synchronize = lambda: None
    tokenizer = SimpleNamespace(
        save_pretrained=lambda p: (Path(p) / "tokenizer.json").write_text("{}")
    )
    optimizer = torch.optim.AdamW(encoder.model.parameters())
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda _: 1.0)
    checkpoint = save_checkpoint(
        tmp_path / "checkpoints",
        encoder.model,
        tokenizer,
        optimizer,
        scheduler,
        {"global_step": 0},
        {},
        "cpu",
        "fixture",
    )
    config = MetricConfig()
    mapping, inputs = prepare_mapping(data, encoder)
    cache = encode_cache(
        tmp_path / "cache",
        mapping,
        inputs,
        encoder,
        {
            "method_id": config.method_id,
            "dataset_hash": config.expected_dataset_hash,
            "split_hash": config.expected_split_hash,
            "adapted_weights_sha256": file_hash(checkpoint / "model.safetensors"),
        },
    )
    monkeypatch.setattr(stages, "final_checkpoint", lambda *_: checkpoint)
    monkeypatch.setattr(stages, "AdaptedEncoder", lambda *_: encoder)
    original_fit = stages.fit_train_classifier
    seen = []

    def checked_fit(config, settings, vectors, train):
        seen.extend(train.post_id)
        assert train.split.eq("Train").all()
        return original_fit(config, settings, vectors, train)

    monkeypatch.setattr(stages, "fit_train_classifier", checked_fit)
    output = tmp_path / "classifier"
    output.mkdir()
    audit = {"limitations": [], "splits": {"Train": {"posts": 6}, "Development": {"posts": 2}}}
    stages.classify(config, data, audit, cache, tmp_path, output, tune=tune)
    assert seen == frame().post_id.tolist() * (6 if tune else 1)
    attempts = json.loads((output / "candidate_attempts.json").read_text())
    assert len(attempts) == (6 if tune else 1)
    if tune:
        assert {(v["C"], v["class_weight"]) for v in attempts} == {
            (c, weight) for c in [0.1, 1.0, 10.0] for weight in [None, "balanced"]
        }
        best = max((v for v in attempts if v["converged"]), key=lambda v: v["macro_f1"])
        selected = json.loads((output / "manifest.json").read_text())["selected_settings"]
        assert selected == {"C": best["C"], "class_weight": best["class_weight"]}
    record = json.loads((output / "manifest.json").read_text())
    assert record["status"] == "complete"
    assert (output / "report.html").is_file()
    assert pd.read_parquet(output / "predictions.parquet").post_id.tolist() == [
        "dev-food",
        "dev-nutrition",
    ]
