"""Offline tiny-XLM-R fixtures: no network, database or pretrained weights."""
# ruff: noqa: E402
# Optional ML dependencies must be checked before importing the experiment modules.

from __future__ import annotations

import copy
import json

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")

from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.checkpoint import (
    restore_checkpoint,
    retain_owned,
    save_checkpoint,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.cli import (
    candidates,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.config import (
    TransformerConfig,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.data import (
    collate,
    encode_batch,
    epoch_order,
    token_audit,
    validate_labels,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.evaluation import (
    breakdowns,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.inference import (
    load_bundle,
    predict_captions,
    save_bundle,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.loss import (
    accumulated_loss,
    denominator,
    train_class_weights,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.runtime import (
    optimizer_and_scheduler,
)
from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.training import (
    is_improvement,
    update_window,
)
from app.ml.training.category_classification.config import ExperimentConfig
from app.ml.training.category_classification.data_contract import verified_captions
from app.ml.training.category_classification.dataset import save_dataset

LABELS = sorted(
    "art auto beauty comedy dance education fashion film finance fitness food gaming kids lifestyle music nutrition parenting pets sports sustainability tech travel yoga".split()
)


@pytest.fixture
def tiny():
    from tokenizers import Tokenizer, models, pre_tokenizers, processors
    from transformers import (
        AutoModelForSequenceClassification,
        PreTrainedTokenizerFast,
        XLMRobertaConfig,
    )

    torch.set_num_threads(1)
    torch.manual_seed(42)
    vocabulary = [
        "[PAD]",
        "[UNK]",
        "[CLS]",
        "[SEP]",
        "English",
        "हिन्दी",
        "🙂",
        "long",
        "query",
        ":",
    ] + LABELS
    tokenizer = Tokenizer(
        models.WordLevel(
            dict(zip(vocabulary, range(len(vocabulary)), strict=True)), unk_token="[UNK]"
        )
    )
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 2), ("[SEP]", 3)]
    )
    fast = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        pad_token="[PAD]",
        unk_token="[UNK]",
        bos_token="[CLS]",
        eos_token="[SEP]",
        model_max_length=512,
    )
    config = XLMRobertaConfig(
        vocab_size=len(vocabulary),
        hidden_size=16,
        num_hidden_layers=1,
        num_attention_heads=2,
        intermediate_size=32,
        max_position_embeddings=514,
        pad_token_id=0,
        bos_token_id=2,
        eos_token_id=3,
        hidden_dropout_prob=0.0,
        attention_probs_dropout_prob=0.0,
        classifier_dropout=0.0,
        num_labels=23,
        id2label=dict(enumerate(LABELS)),
        label2id=dict(zip(LABELS, range(23), strict=True)),
        attn_implementation="eager",
    )
    return AutoModelForSequenceClassification.from_config(config), fast


def frame():
    return pd.DataFrame(
        [
            {
                "post_id": str(index),
                "creator_id": str(index),
                "creator_role": "pool",
                "data_provenance": "SYNTHETIC",
                "split": "Train",
                "category": label,
                "original_caption": "English हिन्दी 🙂 " + label,
                "processed_caption": "English हिन्दी 🙂 " + label,
            }
            for index, label in enumerate(LABELS)
        ]
    )


@pytest.mark.parametrize("mode", ["balanced", None])
def test_effective_batch_loss_and_gradients_match_concatenation(mode):
    targets = torch.tensor([0, 0, 0, 1, 2, 1, 0])
    weights = torch.tensor([0.2, 3.0, 5.0]) if mode else torch.ones(3)
    logits = torch.randn(7, 3, dtype=torch.float64, requires_grad=True)
    full = torch.nn.functional.cross_entropy(logits, targets, weight=weights.double())
    full.backward()
    expected = logits.grad.clone()
    other = logits.detach().clone().requires_grad_()
    normalizer = denominator(targets, weights)
    sums = []
    for indices in [slice(0, 3), slice(3, 5), slice(5, 7)]:
        loss = accumulated_loss(other[indices], targets[indices], weights, normalizer)
        sums.append(loss.detach())
        loss.backward()
    torch.testing.assert_close(sum(sums), full.detach(), rtol=1e-6, atol=1e-8)
    torch.testing.assert_close(other.grad, expected, rtol=1e-6, atol=1e-8)


def test_train_only_weights_and_label_validation():
    data = frame()
    before = train_class_weights(data, LABELS, "balanced")
    dev = data.iloc[[0] * 20].copy().assign(split="Development", category="yoga")
    after = train_class_weights(pd.concat([data, dev]), LABELS, "balanced")
    torch.testing.assert_close(before, after)
    assert validate_labels(LABELS)["nutrition"] == LABELS.index("nutrition")
    with pytest.raises(ValueError, match="23"):
        validate_labels(LABELS[::-1])


def test_token_alignment_no_prefix_padding_truncation_and_protection(tiny):
    _, tokenizer = tiny
    from tokenizers import AddedToken

    tokenizer.init_kwargs["mask_token"] = AddedToken("<mask>", lstrip=True, special=True)
    data = frame().iloc[:2].copy()
    data.loc[0, ["original_caption", "processed_caption"]] = "long " * 520 + "हिन्दी 🙂"
    # Shared cleaning normalises whitespace without changing script/case.
    data.loc[0, "original_caption"] = data.loc[0, "original_caption"].strip()
    data.loc[0, "processed_caption"] = data.loc[0, "original_caption"]
    meta, info = token_audit(data, tokenizer, 512)
    assert json.loads(json.dumps(info))["tokenizer_init"]["mask_token"]["lstrip"] is True
    assert meta.post_id.tolist() == data.post_id.tolist()
    assert meta.truncated.tolist() == [True, False]
    assert info["prefix"] is None
    inputs, _ = collate(data, [1, 0], tokenizer, LABELS, 512, "cpu")
    assert inputs["input_ids"].shape == (2, 512)
    assert inputs["attention_mask"][0].sum() < 512
    assert inputs["input_ids"][0, 1].item() == tokenizer.convert_tokens_to_ids("English")
    assert predict_captions(None, tokenizer, {}, [], "cpu") == []
    with pytest.raises(ValueError, match="nonblank"):
        encode_batch(tokenizer, [" "], 512, "cpu")
    data.loc[0, "creator_role"] = "test_only"
    with pytest.raises(ValueError, match="protected"):
        token_audit(data, tokenizer, 512)


def test_encoder_head_updates_checkpoint_exact_resume_and_prediction(tiny, tmp_path):
    model, tokenizer = tiny
    config = TransformerConfig(
        device="cpu",
        max_epochs=1,
        warmup_ratio=0.0,
        effective_batch_size=4,
        microbatch_size=1,
        max_length=512,
    )
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    data = frame()
    optimizer, scheduler, _ = optimizer_and_scheduler(model, config, len(data))
    weights = train_class_weights(data, LABELS, "balanced")
    encoder_before = model.roberta.encoder.layer[0].attention.self.query.weight.detach().clone()
    head_before = model.classifier.out_proj.weight.detach().clone()
    update_window(
        model, tokenizer, data, [0, 1, 2, 3], LABELS, weights, optimizer, scheduler, config, "cpu"
    )
    assert not torch.equal(
        encoder_before, model.roberta.encoder.layer[0].attention.self.query.weight
    )
    assert not torch.equal(head_before, model.classifier.out_proj.weight)
    identity = {"data": "fixture", "max_length": 512, "seed": 42}
    cursor = {
        "epoch": 0,
        "next_offset": 4,
        "global_step": 1,
        "order": epoch_order(len(data), 42, 0),
    }
    saved = save_checkpoint(
        tmp_path / "checkpoints",
        model,
        tokenizer,
        optimizer,
        scheduler,
        cursor,
        identity,
        "cpu",
        "fixture",
    )
    update_window(
        model, tokenizer, data, [4, 5, 6], LABELS, weights, optimizer, scheduler, config, "cpu"
    )
    expected = copy.deepcopy(model.state_dict())
    restored = restore_checkpoint(saved, model, optimizer, scheduler, identity, "cpu")
    assert restored == cursor
    update_window(
        model, tokenizer, data, [4, 5, 6], LABELS, weights, optimizer, scheduler, config, "cpu"
    )
    for name, value in model.state_dict().items():
        torch.testing.assert_close(value, expected[name], rtol=0, atol=0)
    with pytest.raises(ValueError, match="incompatible"):
        restore_checkpoint(saved, model, optimizer, scheduler, {"data": "other"}, "cpu")
    selected = tmp_path / "selected"
    model.save_pretrained(selected, safe_serialization=True)
    tokenizer.save_pretrained(selected)
    save_bundle(tmp_path, selected, config, LABELS)
    loaded, tok, bundle, device = load_bundle(tmp_path / "inference_bundle_manifest.json", "cpu")
    captions = ["English हिन्दी 🙂"]
    left = predict_captions(model, tokenizer, bundle, captions, "cpu")
    right = predict_captions(loaded, tok, bundle, captions, device)
    assert left == right
    assert list(right[0]["probabilities"]) == LABELS
    assert np.isclose(sum(right[0]["probabilities"].values()), 1.0)
    later = save_checkpoint(
        tmp_path / "checkpoints",
        model,
        tokenizer,
        optimizer,
        scheduler,
        {**cursor, "global_step": 2},
        identity,
        "cpu",
        "fixture",
    )
    retain_owned(tmp_path / "checkpoints", 1, later, "fixture")
    assert later.exists() and not saved.exists() and selected.exists()


def test_subset_macro_names_selection_and_bounded_plan():
    data = frame().iloc[:2].copy().assign(data_provenance="PUBLIC_OBSERVABLE")
    metrics, _ = breakdowns(data, data.category.to_numpy(), LABELS, "data_provenance")
    assert metrics.iloc[0].macro_f1_fixed_23 == pytest.approx(2 / 23)
    assert metrics.iloc[0].macro_f1_true_supported_categories == 1
    assert is_improvement(0.5, None) and not is_improvement(0.5, 0.5)
    assert len(candidates(TransformerConfig())) == 4
    with pytest.raises(ValueError, match="four"):
        candidates(TransformerConfig(search_learning_rates=[1e-5, 2e-5, 3e-5]))


def test_verified_dataset_raw_hashes_and_role_boundaries(tmp_path):
    raw = pd.DataFrame(
        [
            {
                "post_id": f"{label}_{creator}_{post}",
                "creator_id": f"{label}_{creator}",
                "caption": f"English हिन्दी 🙂 {label} {creator}_{post}",
                "category": label,
                "creator_role": "pool",
                "data_provenance": "SYNTHETIC",
            }
            for label in LABELS
            for creator in range(4)
            for post in range(2)
        ]
    )
    path = tmp_path / "dataset"
    metadata = save_dataset(raw, path, ExperimentConfig(), {"fixture": True})
    data, _, _ = verified_captions(path, metadata["dataset_hash"], metadata["split_hash"])
    assert len(data) == 184 and data.creator_role.eq("pool").all()
    with pytest.raises(ValueError, match="fingerprints"):
        verified_captions(path, "wrong", metadata["split_hash"])
    assert not set(data.loc[data.split.eq("Train"), "creator_id"]) & set(
        data.loc[data.split.eq("Development"), "creator_id"]
    )


def test_tiny_epoch_selection_final_report_and_baseline_reuse(tiny, tmp_path, monkeypatch):
    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING import (
        training,
    )
    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.cli import (
        reusable_baseline,
    )

    model, tokenizer = tiny
    raw = pd.DataFrame(
        [
            {
                "post_id": f"{label}_{creator}_{post}",
                "creator_id": f"{label}_{creator}",
                "caption": f"English हिन्दी 🙂 {label} {creator}_{post}",
                "category": label,
                "creator_role": "pool",
                "data_provenance": "PUBLIC_OBSERVABLE" if post else "SYNTHETIC",
            }
            for label in LABELS
            for creator in range(4)
            for post in range(2)
        ]
    )
    path = tmp_path / "dataset"
    metadata = save_dataset(raw, path, ExperimentConfig(), {"fixture": True})
    config = TransformerConfig(
        dataset_dir=str(path),
        expected_dataset_hash=metadata["dataset_hash"],
        expected_split_hash=metadata["split_hash"],
        output_root=str(tmp_path / "outputs"),
        device="cpu",
        effective_batch_size=8,
        microbatch_size=2,
        evaluation_batch_size=8,
        max_epochs=2,
        checkpoint_every_steps=1000,
        warmup_ratio=0,
    )
    monkeypatch.setattr(
        training,
        "archive_references",
        lambda *args: pd.DataFrame([{"approach": "fixture_reference", "macro_f1": 0.0}]),
    )
    monkeypatch.setattr(training, "archived_category_metrics", lambda *args: pd.DataFrame())
    output = training.run(config, model, tokenizer, "cpu")
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["status"] == "complete" and manifest["epochs_completed"] == 2
    assert (output / "report.html").exists() and (output / "latest_checkpoint.json").exists()
    assert reusable_baseline(config, LABELS, "cpu") == output
    predictions = pd.read_parquet(output / "predictions.parquet")
    original, _, _ = verified_captions(path, metadata["dataset_hash"], metadata["split_hash"])
    assert set(predictions.post_id) == set(
        original.loc[original.split.eq("Development"), "post_id"]
    )
    assert (
        pd.read_csv(output / "provenance_metrics.csv")
        .columns.isin(["macro_f1_fixed_23", "macro_f1_true_supported_categories"])
        .sum()
        == 2
    )
    from safetensors.torch import load_file

    selected = output / manifest["selected_checkpoint"] / "model.safetensors"
    for name, value in load_file(selected).items():
        torch.testing.assert_close(model.state_dict()[name], value, rtol=0, atol=0)


@pytest.mark.parametrize("action", ["baseline", "train", "resume"])
def test_cli_requires_explicit_full_execution_flag(action, tmp_path):
    from argparse import Namespace

    import yaml

    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.cli import (
        dispatch,
    )

    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(TransformerConfig().model_dump()))
    args = Namespace(action=action, config=path, device=None, allow_full_training=False)
    with pytest.raises(ValueError, match="not automatic"):
        dispatch(args)


def test_mps_oom_classification_and_failed_benchmark_plan(tmp_path):
    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.cli import (
        plan,
    )
    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.runtime import (
        is_oom,
    )

    assert is_oom(torch.OutOfMemoryError("MPS command buffer: Insufficient Memory"))
    benchmark = tmp_path / "benchmark.json"
    benchmark.write_text(
        json.dumps(
            {
                "status": "failed",
                "device": "cpu",
                "failure": "Insufficient Memory",
                "stage": "optimizer_step",
                "forward_seconds": 3.8,
                "backward_seconds": 2.2,
                "steps_completed": 0,
            }
        )
    )
    result = plan(TransformerConfig(output_root=str(tmp_path)), frame(), "cpu", benchmark)
    assert result["runtime_estimate"]["baseline_runtime_seconds"] is None
    assert result["runtime_estimate"]["optimizer_steps_completed"] == 0


def test_future_search_stops_after_oom_and_does_not_rank_unrun_candidates(tmp_path, monkeypatch):
    from argparse import Namespace

    import yaml

    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING import (
        cli,
    )

    config = TransformerConfig(output_root=str(tmp_path / "outputs"), device="cpu")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config.model_dump()))
    monkeypatch.setattr(
        cli,
        "verified_captions",
        lambda *args: (
            frame(),
            {
                "dataset_hash": config.expected_dataset_hash,
                "split_hash": config.expected_split_hash,
            },
            {"category_vocabulary": LABELS},
        ),
    )
    monkeypatch.setattr(cli, "archive_references", lambda *args: pd.DataFrame())
    monkeypatch.setattr(cli, "require_training_disk", lambda *args: None)
    monkeypatch.setattr(cli, "reusable_baseline", lambda *args: None)
    calls = []

    def fail_model(*args):
        calls.append(1)
        raise torch.OutOfMemoryError("Insufficient Memory")

    monkeypatch.setattr(cli, "build_model", fail_model)
    args = Namespace(action="tune", config=path, device="cpu", allow_full_training=True)
    cli.dispatch(args)
    assert len(calls) == 1
    saved = next((tmp_path / "outputs").glob("*/manifest.json"))
    manifest = json.loads(saved.read_text())
    assert manifest["status"] == "failed" and manifest["winner"] is None
    attempts = json.loads((saved.parent / "attempts.json").read_text())
    assert [row["status"] for row in attempts] == ["failed", "not_run", "not_run", "not_run"]
