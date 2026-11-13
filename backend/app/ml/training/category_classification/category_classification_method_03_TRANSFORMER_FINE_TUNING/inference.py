"""Saved-model inference is separate from restoring optimiser/data-order state."""

from __future__ import annotations

import json
from pathlib import Path

import torch

from app.ml.training.category_classification.config import file_hash

from .checkpoint import atomic_json
from .config import METHOD, TransformerConfig
from .data import encode_batch, validate_labels
from .runtime import configure


def save_bundle(
    directory: Path, selected: Path, config: TransformerConfig, labels: list[str]
) -> None:
    validate_labels(labels)
    relative = str(selected.relative_to(directory))
    atomic_json(
        directory / "inference_bundle_manifest.json",
        {
            "method_id": METHOD,
            "checkpoint": relative,
            "files": {
                str(path.relative_to(selected)): file_hash(path)
                for path in selected.rglob("*")
                if path.is_file()
            },
            "labels": labels,
            "label2id": validate_labels(labels),
            "model_id": config.model_id,
            "revision": config.revision,
            "max_length": config.max_length,
            "cleaning": "nfc_whitespace_urls_mentions_v1",
            "prefix": None,
            "dtype": "float32",
            "probabilities_calibrated": False,
            "other_category": False,
            "training_config": config.model_dump(),
            "dataset_hash": config.expected_dataset_hash,
            "split_hash": config.expected_split_hash,
        },
    )


def load_bundle(path: Path, device: str | None = None):
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    manifest = json.loads(path.read_text())
    if manifest["method_id"] != METHOD or manifest["prefix"] is not None:
        raise ValueError("Incompatible inference pipeline")
    labels = manifest["labels"]
    if validate_labels(labels) != manifest["label2id"]:
        raise ValueError("Label-map order mismatch")
    selected = (path.parent / manifest["checkpoint"]).resolve()
    if not selected.is_relative_to(path.parent.resolve()):
        raise ValueError("Unsafe checkpoint path")
    for name, checksum in manifest["files"].items():
        target = (selected / name).resolve()
        if not target.is_relative_to(selected) or file_hash(target) != checksum:
            raise ValueError("Inference checkpoint checksum mismatch")
    config = TransformerConfig.model_validate(manifest["training_config"])
    if device:
        config.device = device
    actual_device = configure(config)
    tokenizer = AutoTokenizer.from_pretrained(
        selected, local_files_only=True, trust_remote_code=False
    )
    model = (
        AutoModelForSequenceClassification.from_pretrained(
            selected, local_files_only=True, trust_remote_code=False, attn_implementation="eager"
        )
        .float()
        .to(actual_device)
        .eval()
    )
    if [model.config.id2label[index] for index in range(23)] != labels:
        raise ValueError("Model/category order mismatch")
    return model, tokenizer, manifest, actual_device


def predict_captions(
    model, tokenizer, manifest: dict, captions: list[str], device: str, batch_size: int = 1
) -> list[dict]:
    if batch_size < 1:
        raise ValueError("Batch size must be positive")
    if not captions:
        return []
    results = []
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(captions), batch_size):
            values = (
                model(
                    **encode_batch(
                        tokenizer,
                        captions[start : start + batch_size],
                        manifest["max_length"],
                        device,
                    )
                )
                .logits.softmax(-1)
                .cpu()
                .tolist()
            )
            for probabilities in values:
                labels = manifest["labels"]
                results.append(
                    {
                        "category": labels[max(range(len(labels)), key=probabilities.__getitem__)],
                        "probabilities": dict(zip(labels, probabilities, strict=True)),
                    }
                )
    return results
