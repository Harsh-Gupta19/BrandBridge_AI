"""Trusted classifier plus a fully specified frozen encoder, never classifier-only inference."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from app.ml.training.category_classification.config import file_hash
from app.ml.training.category_classification.text import clean_caption

from .config import METHOD, EncoderConfig
from .encoder import E5Encoder, encoder_input


def save_bundle(
    directory: Path,
    classifier: Any,
    encoder_identity: dict[str, Any],
    encoder_config: EncoderConfig,
    dataset_hash: str,
    split_hash: str,
) -> None:
    joblib.dump(classifier, directory / "classifier.joblib")
    labels = list(classifier.classes_)
    (directory / "label_map.json").write_text(
        json.dumps(labels, ensure_ascii=False, indent=2) + "\n"
    )
    manifest = {
        "method_id": METHOD,
        "classifier_path": "classifier.joblib",
        "classifier_sha256": file_hash(directory / "classifier.joblib"),
        "label_map_path": "label_map.json",
        "label_map_sha256": file_hash(directory / "label_map.json"),
        "encoder_config": encoder_config.model_dump(),
        "encoder_identity": encoder_identity,
        "dataset_hash": dataset_hash,
        "split_hash": split_hash,
        "cleaning": "nfc_whitespace_urls_mentions_v1; no lowercasing; same prepared captions",
        "prediction": "one primary category among the original 23; probabilities are not claimed calibrated; no Other/rejection threshold",
        "portability": "classifier and label map are relative; pinned encoder weights live in the configured durable model cache; copy/re-download that exact snapshot if moving",
    }
    (directory / "inference_bundle_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def load_bundle(path: Path, encoder: Any | None = None) -> tuple[Any, Any, dict[str, Any]]:
    """Load only trusted local joblib bundles; joblib may execute arbitrary code."""
    manifest = json.loads(path.read_text())
    if manifest["method_id"] != METHOD:
        raise ValueError("Not a Method 02 inference bundle")
    for name, checksum in [
        ("classifier_path", "classifier_sha256"),
        ("label_map_path", "label_map_sha256"),
    ]:
        relative = manifest[name]
        if (
            Path(relative).name != relative
            or file_hash(path.parent / relative) != manifest[checksum]
        ):
            raise ValueError("Inference bundle checksum/path mismatch")
    classifier = joblib.load(path.parent / manifest["classifier_path"])
    labels = json.loads((path.parent / manifest["label_map_path"]).read_text())
    if labels != list(classifier.classes_):
        raise ValueError("Classifier probability/category ordering mismatch")
    actual_encoder = (
        encoder
        if encoder is not None
        else E5Encoder(EncoderConfig.model_validate(manifest["encoder_config"]))
    )
    if actual_encoder.identity != manifest["encoder_identity"]:
        raise ValueError(
            "Encoder numerical identity differs from the trained bundle; choose matching device/configuration"
        )
    return classifier, actual_encoder, manifest


def predict_captions(classifier: Any, encoder: Any, captions: list[str]) -> list[dict[str, Any]]:
    if not captions:
        return []
    if any(not isinstance(value, str) or not clean_caption(value) for value in captions):
        raise ValueError("Provide nonblank caption strings")
    vectors = encoder.encode([encoder_input(value) for value in captions])
    probabilities = classifier.predict_proba(vectors)
    classes = list(classifier.classes_)
    return [
        {
            "category": classes[int(np.argmax(scores))],
            "probabilities": dict(zip(classes, map(float, scores), strict=True)),
        }
        for scores in probabilities
    ]
