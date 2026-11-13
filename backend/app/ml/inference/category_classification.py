"""Offline inference interface for trusted local category artifacts only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib
import numpy as np

from app.ml.training.category_classification.config import METHOD


def load_artifact(path: Path) -> dict[str, Any]:
    """joblib can execute code: load only artifacts from trusted local runs."""
    artifact = joblib.load(path)
    if artifact.get("method_id") != METHOD or "pipeline" not in artifact:
        raise ValueError("Not a supported category classifier artifact")
    if artifact["labels"] != list(artifact["pipeline"].classes_):
        raise ValueError("Artifact category mapping does not match the classifier")
    return artifact


def predict_captions(artifact: dict[str, Any], captions: list[str]) -> list[dict[str, Any]]:
    """Return named probabilities for LR or uncalibrated decision scores for SVM."""
    if not captions:
        return []
    if not all(isinstance(caption, str) for caption in captions):
        raise ValueError("Every caption must be a string")
    pipeline = artifact["pipeline"]
    predictions = pipeline.predict(captions)
    score_type, values = prediction_scores(pipeline, captions)
    return [
        {
            "category": category,
            score_type: dict(zip(artifact["labels"], map(float, scores), strict=True)),
        }
        for category, scores in zip(predictions, values, strict=True)
    ]


def prediction_scores(pipeline: Any, captions: list[str]) -> tuple[str, np.ndarray]:
    """Return class-ordered native scores, without softmax or SVM calibration.

    Binary LinearSVC returns one signed margin; expose [-margin, margin] in
    classes_ order. Multiclass LinearSVC returns one-vs-rest margins as supplied.
    Neither form is a probability or a cross-model comparable confidence scale.
    """
    if hasattr(pipeline, "predict_proba"):
        return "probabilities", pipeline.predict_proba(captions)
    values = np.asarray(pipeline.decision_function(captions))
    if values.ndim == 1 and len(pipeline.classes_) == 2:
        values = np.column_stack([-values, values])
    if values.shape != (len(captions), len(pipeline.classes_)):
        raise ValueError("Decision scores must align with model.classes_")
    return "decision_scores", values
