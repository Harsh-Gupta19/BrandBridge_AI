"""Opt-in taxonomy sensitivity analysis of saved predictions, never model training."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from app.ml.evaluation.category_classification import evaluate
from app.ml.training.category_classification.config import digest, file_hash

ORIGINAL_TAXONOMY = "category_taxonomy_v1_23"
CANDIDATE_TAXONOMY = "category_taxonomy_v2_22_food_nutrition"


def load_mapping(path: Path, original_labels: list[str]) -> dict[str, Any]:
    """Require complete explicit identity mappings too; never silently pass new labels."""
    mapping = json.loads(path.read_text(encoding="utf-8"))
    if (
        mapping["original_taxonomy_id"] != ORIGINAL_TAXONOMY
        or mapping["candidate_taxonomy_id"] != CANDIDATE_TAXONOMY
    ):
        raise ValueError("Unexpected taxonomy IDs")
    if len(original_labels) != 23 or len(set(original_labels)) != 23:
        raise ValueError("Expected original 23-category taxonomy")
    labels = mapping["mapping"]
    if set(labels) != set(original_labels):
        raise ValueError("Mapping must cover exactly the original labels")
    for category, target in labels.items():
        expected = "food_nutrition" if category in {"food", "nutrition"} else category
        if target != expected:
            raise ValueError(f"Unexpected taxonomy mapping for {category}")
    return mapping


def rescore_predictions(
    predictions: pd.DataFrame, mapping: dict[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Retain original labels and map truth/prediction consistently; no probability merging."""
    labels = mapping["mapping"]
    observed = set(predictions.true_category) | set(predictions.predicted_category)
    if not observed <= set(labels):
        raise ValueError("Unexpected/unmapped prediction labels")
    result = predictions[["post_id", "creator_id", "true_category", "predicted_category"]].copy()
    result["mapped_true_category"] = result.true_category.map(labels)
    result["mapped_predicted_category"] = result.predicted_category.map(labels)
    original, _, _ = evaluate(
        result.assign(category=result.true_category),
        result.predicted_category.to_numpy(),
        sorted(labels),
    )
    merged, _, _ = evaluate(
        result.assign(category=result.mapped_true_category),
        result.mapped_predicted_category.to_numpy(),
        sorted(set(labels.values())),
    )
    result["original_correct"] = result.true_category == result.predicted_category
    result["mapped_correct"] = result.mapped_true_category == result.mapped_predicted_category
    return result, {
        "analysis_type": "taxonomy_rescore",
        "retrained": False,
        "original_taxonomy_id": mapping["original_taxonomy_id"],
        "candidate_taxonomy_id": mapping["candidate_taxonomy_id"],
        "original": {
            **original,
            "correct": int(result.original_correct.sum()),
            "incorrect": int((~result.original_correct).sum()),
        },
        "merged": {
            **merged,
            "correct": int(result.mapped_correct.sum()),
            "incorrect": int((~result.mapped_correct).sum()),
        },
        "errors_absorbed_by_mapping": int((~result.original_correct & result.mapped_correct).sum()),
        "mapping_fingerprint": digest(mapping),
        "original_taxonomy_fingerprint": digest(
            {"taxonomy_id": ORIGINAL_TAXONOMY, "labels": sorted(labels)}
        ),
        "candidate_taxonomy_fingerprint": digest(
            {"taxonomy_id": CANDIDATE_TAXONOMY, "labels": sorted(set(labels.values()))}
        ),
    }


def mapping_identity(path: Path) -> dict[str, str]:
    return {"file": str(path), "file_sha256": file_hash(path)}
