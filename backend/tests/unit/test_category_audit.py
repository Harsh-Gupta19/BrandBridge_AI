"""Audit/mapping fixtures only: no model fitting, database, API or downloaded models."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.ml.evaluation.category_audit import artifact_inventory
from app.ml.evaluation.category_diagnostics import (
    deterministic_sample,
    linear_contributions,
    review_sample,
    verify_probabilities,
)
from app.ml.evaluation.category_taxonomy import load_mapping, rescore_predictions
from app.ml.training.category_classification.config import REPO


@pytest.fixture
def mapping() -> dict:
    path = (
        REPO
        / "experiments/category_classification/configs/category_taxonomy_v2_22_food_nutrition.json"
    )
    labels = sorted(json.loads(path.read_text())["mapping"])
    return load_mapping(path, labels)


def test_rescore_is_explicit_not_retraining_and_preserves_labels(mapping) -> None:
    rows = pd.DataFrame(
        {
            "post_id": ["a", "b", "c", "d"],
            "creator_id": ["x", "x", "y", "y"],
            "true_category": ["food", "nutrition", "travel", "food"],
            "predicted_category": ["nutrition", "food", "nutrition", "food"],
        }
    )
    before = rows.copy(deep=True)
    mapped, scores = rescore_predictions(rows, mapping)
    pd.testing.assert_frame_equal(rows, before)
    assert scores["analysis_type"] == "taxonomy_rescore" and not scores["retrained"]
    assert scores["original"]["correct"] == 1
    assert scores["merged"]["correct"] == 3
    assert scores["errors_absorbed_by_mapping"] == 2
    assert mapped.true_category.tolist() == rows.true_category.tolist()
    assert mapped.mapped_true_category.tolist() == [
        "food_nutrition",
        "food_nutrition",
        "travel",
        "food_nutrition",
    ]
    assert len(scores["original"]["category_order"]) == 23
    assert len(scores["merged"]["category_order"]) == 22


def test_mapping_rejects_missing_extra_changed_and_unexpected_labels(mapping, tmp_path) -> None:
    labels = list(mapping["mapping"])
    for action in ["remove", "extra", "change"]:
        value = json.loads(json.dumps(mapping))
        if action == "remove":
            del value["mapping"]["food"]
        elif action == "extra":
            value["mapping"]["unexpected"] = "unexpected"
        else:
            value["mapping"]["travel"] = "food_nutrition"
        path = tmp_path / f"{action}.json"
        path.write_text(json.dumps(value))
        with pytest.raises(ValueError):
            load_mapping(path, labels)
    rows = pd.DataFrame(
        {
            "post_id": ["a"],
            "creator_id": ["x"],
            "true_category": ["food"],
            "predicted_category": ["unmapped"],
        }
    )
    with pytest.raises(ValueError, match="unmapped"):
        rescore_predictions(rows, mapping)


def test_probability_order_and_values_are_verified() -> None:
    classes = ["food", "nutrition", "travel"]
    predictions = pd.DataFrame(
        {
            "predicted_category": ["nutrition"],
            "probability__food": [0.2],
            "probability__nutrition": [0.7],
            "probability__travel": [0.1],
        }
    )
    verify_probabilities(predictions, classes, np.array([[0.2, 0.7, 0.1]]))
    with pytest.raises(ValueError, match="ordering"):
        verify_probabilities(predictions, classes[::-1], np.array([[0.1, 0.7, 0.2]]))
    with pytest.raises(ValueError, match="differ"):
        verify_probabilities(predictions, classes, np.array([[0.1, 0.8, 0.1]]))


def test_exact_score_contributions_include_intercept_and_all_features() -> None:
    values = linear_contributions(
        np.array([0, 2]),
        np.array([0.5, 0.25]),
        np.array(["recipe", "trip", "health"]),
        np.array([2.0, 9.0, -4.0]),
        intercept=0.3,
        top=1,
    )
    assert values["all_feature_contributions_sum"] == pytest.approx(0)
    assert values["reconstructed_logit"] == pytest.approx(0.3)
    assert values["positive"][0]["feature"] == "recipe"
    assert values["negative"][0]["feature"] == "health"
    empty = linear_contributions(
        np.array([], dtype=int), np.array([]), np.array(["x"]), np.array([1.0]), 0.9
    )
    assert empty["reconstructed_logit"] == 0.9


def test_review_is_deterministic_and_model_blind() -> None:
    rows = pd.DataFrame(
        [
            {
                "post_id": str(i),
                "creator_id": str(i),
                "true_category": category,
                "original_caption": "खाना 😋",
                "data_provenance": origin,
                "predicted_category": "nutrition",
                "correctness": correct,
            }
            for i, (category, origin, correct) in enumerate(
                [
                    ("food", "SYNTHETIC", False),
                    ("food", "PUBLIC_OBSERVABLE", False),
                    ("nutrition", "SYNTHETIC", True),
                    ("travel", "PUBLIC_OBSERVABLE", False),
                ]
            )
        ]
    )
    train = pd.DataFrame({"category": ["food", "nutrition", "travel"]})
    blind, companion = review_sample(rows, train, seed=42)
    blind2, companion2 = review_sample(rows.sample(frac=1, random_state=3), train, seed=42)
    pd.testing.assert_frame_equal(blind.reset_index(drop=True), blind2.reset_index(drop=True))
    pd.testing.assert_frame_equal(
        companion.reset_index(drop=True), companion2.reset_index(drop=True)
    )
    assert "predicted_category" not in blind and "correctness" not in blind
    assert blind.reviewer_label.eq("").all() and blind.rationale.eq("").all()
    assert set(blind.review_id) == set(companion.review_id)
    assert (
        deterministic_sample(rows, 2, 42).post_id.tolist()
        == deterministic_sample(rows.iloc[::-1], 2, 42).post_id.tolist()
    )


def test_evidence_inventory_detects_changes(tmp_path: Path) -> None:
    (tmp_path / "model.bin").write_bytes(b"unchanged-original")
    before = artifact_inventory({"run": tmp_path})
    assert before == artifact_inventory({"run": tmp_path})
    (tmp_path / "model.bin").write_bytes(b"modified")
    assert before != artifact_inventory({"run": tmp_path})
