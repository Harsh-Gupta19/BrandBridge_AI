"""Small fixtures for frozen scenario rescoring; no inference or database."""

import json

import pandas as pd
import pytest

from app.ml.evaluation.category_frozen_comparison import (
    SENTINEL,
    align_predictions,
    apply_scenario,
    checked_candidate,
    error_flags,
    population,
    score,
    validate_scenario,
)
from app.ml.evaluation.category_frozen_html import render, safe_json
from app.ml.training.category_classification.config import REPO


def definition(name="reduced_11"):
    return json.loads(
        (REPO / f"experiments/category_classification/taxonomies/{name}_v1.json").read_text()
    )


def fixture():
    return pd.DataFrame(
        {
            "post_id": ["a", "b", "c", "d"],
            "creator_id": ["c1", "c1", "c2", "c3"],
            "category": ["food", "fitness", "art", "nutrition"],
            "true_category": ["food", "fitness", "art", "nutrition"],
            "predicted_category": ["nutrition", "art", "food", "food"],
            "data_provenance": ["PUBLIC_OBSERVABLE", "PUBLIC_OBSERVABLE", "SYNTHETIC", "SYNTHETIC"],
        }
    )


@pytest.mark.parametrize("name,n", [("original_23", 23), ("reduced_11", 11), ("reduced_12", 12)])
def test_total_taxonomy(name, n):
    d = definition(name)
    validate_scenario(d, definition("original_23")["evaluation_labels"])
    assert len(d["evaluation_labels"]) == n
    assert len(d["mapping"]) == 23


@pytest.mark.parametrize(
    "mutation", ["missing", "duplicate_target", "wrong_exclusions", "sentinel_target"]
)
def test_invalid_taxonomies(mutation):
    d = definition()
    if mutation == "missing":
        del d["mapping"]["food"]
    elif mutation == "duplicate_target":
        d["evaluation_labels"][0] = d["evaluation_labels"][1]
    elif mutation == "wrong_exclusions":
        d["excluded_true_categories"] = []
    else:
        d["evaluation_labels"][0] = SENTINEL
    with pytest.raises(ValueError):
        validate_scenario(d, definition("original_23")["evaluation_labels"])


def test_true_based_exclusion_merges_and_sentinel_confusion():
    d = definition()
    mapped = apply_scenario(fixture(), d)
    assert mapped.post_id.tolist() == ["a", "b", "d"]
    assert mapped.scenario_prediction.tolist() == ["food_nutrition", SENTINEL, "food_nutrition"]
    scores, per, matrix = score(mapped, d["evaluation_labels"])
    assert scores["accuracy"] == pytest.approx(2 / 3)
    assert scores["macro_f1"] == pytest.approx(1 / 11)
    assert scores["weighted_f1"] == pytest.approx(2 / 3)
    assert scores["excluded_predictions"] == 1
    assert len(matrix["true_labels"]) == 11 and len(matrix["prediction_columns"]) == 12
    assert sum(map(sum, matrix["counts"])) == 3
    assert per.set_index("category").loc["fitness_sports_yoga", "false_negatives"] == 1
    assert mapped.loc[mapped.post_id.eq("b"), "original_predicted_category"].iloc[0] == "art"


def test_original_matrix_23_square():
    d = definition("original_23")
    mapped = apply_scenario(fixture(), d)
    scores, _, m = score(mapped, d["evaluation_labels"])
    assert len(m["prediction_columns"]) == 23
    assert sum(map(sum, m["counts"])) == 4
    assert scores["accuracy"] == 0


def test_stable_id_join_ignores_row_order():
    f = fixture()
    dev = f.drop(columns=["true_category", "predicted_category"])
    result = align_predictions(f.iloc[::-1], dev, definition("original_23")["evaluation_labels"])
    assert result.post_id.tolist() == dev.post_id.tolist()
    assert result.predicted_category.tolist() == f.predicted_category.tolist()


@pytest.mark.parametrize(
    "mutation", ["duplicate", "missing", "wrong_truth", "wrong_label", "wrong_creator"]
)
def test_invalid_alignment(mutation):
    f = fixture()
    dev = f.drop(columns=["true_category", "predicted_category"])
    if mutation == "duplicate":
        f = pd.concat([f, f.iloc[:1]])
    elif mutation == "missing":
        f = f.iloc[1:]
    elif mutation == "wrong_truth":
        f.loc[0, "true_category"] = "beauty"
    elif mutation == "wrong_label":
        f.loc[0, "predicted_category"] = "made_up"
    else:
        f.loc[0, "creator_id"] = "other"
    with pytest.raises(ValueError):
        align_predictions(f, dev, definition("original_23")["evaluation_labels"])


def test_creator_and_provenance_denominators():
    d = definition()
    f = fixture()
    mapped = apply_scenario(f, d)
    scores, _, _ = score(mapped, d["evaluation_labels"])
    # c3's sole retained post is correct; excluded-only c2 no longer counts.
    assert scores["creators"] == 2
    assert scores["creator_average_accuracy"] == pytest.approx(0.75)
    p = population(f, d)
    assert p["creators_before"] == 3 and p["creators_after"] == 2
    assert p["provenance_after"] == {"PUBLIC_OBSERVABLE": 2, "SYNTHETIC": 1}


def test_scenario_disagreement_does_not_use_original_labels():
    row = pd.Series(
        {
            "a__correct": True,
            "b__correct": True,
            "a__scenario_prediction": "food_nutrition",
            "b__scenario_prediction": "food_nutrition",
        }
    )
    flags = error_flags(row, ["a", "b"])
    assert not flags["disagreement"] and not flags["any_wrong"]
    row["b__correct"] = False
    row["b__scenario_prediction"] = SENTINEL
    assert error_flags(row, ["a", "b"])["one_correct_another_wrong"]


def test_missing_candidate_null_not_zero():
    candidate = {
        "candidate_id": "missing",
        "run_id": None,
        "role": "unknown",
        "method_id": "method",
        "authoritative_designation": False,
        "trained_class_order": None,
        "paths": {},
    }
    data, status = checked_candidate(candidate, {}, fixture())
    assert data is None and status["historical_metrics"] is None and status["runtime"] is None


@pytest.mark.parametrize(
    "key,value", [("dataset_hash", "bad"), ("split_hash", "bad"), ("taxonomy_id", "wrong")]
)
def test_manifest_identity_mismatch(tmp_path, key, value):
    f = tmp_path / "manifest.json"
    record = {
        "dataset_hash": "dataset",
        "split_hash": "split",
        "method_id": "method",
        "status": "complete",
        "taxonomy_id": "category_taxonomy_v1_23",
    }
    record[key] = value
    f.write_text(json.dumps(record))
    c = {
        "candidate_id": "c",
        "run_id": "run",
        "role": "role",
        "method_id": "method",
        "authoritative_designation": True,
        "trained_class_order": None,
        "paths": {"manifest": str(f)},
    }
    data, status = checked_candidate(
        c, {"dataset_hash": "dataset", "split_hash": "split"}, fixture()
    )
    assert data is None and status["verification"] == "incompatible"
    assert status["missing"]["compatibility"]


def test_html_payload_cannot_escape_script():
    attack = '</script><img src=x onerror=alert(1)> नमस्ते 😀\n"&'
    encoded = safe_json({"caption": attack})
    assert "</script>" not in encoded and "<img" not in encoded
    assert json.loads(encoded)["caption"] == attack
    html = render({"test": attack})
    assert "<img src=x" not in html
    assert "textContent" in html and "localeLowerCase" not in html


def test_reduced12_lifestyle_separate_and_population_unchanged():
    old, new = definition("reduced_11"), definition("reduced_12")
    assert new["mapping"]["lifestyle"] == "lifestyle"
    assert new["mapping"]["beauty"] == new["mapping"]["fashion"] == "beauty_fashion"
    assert new["excluded_true_categories"] == old["excluded_true_categories"]
    for label in old["original_labels"]:
        if label not in {"beauty", "fashion", "lifestyle"}:
            assert new["mapping"][label] == old["mapping"][label]
    data = fixture()
    extra = data.iloc[:1].copy()
    extra["post_id"] = "lifestyle-case"
    extra["category"] = extra["true_category"] = "lifestyle"
    extra["predicted_category"] = "beauty"
    data = pd.concat([data, extra], ignore_index=True)
    a, b = apply_scenario(data, old), apply_scenario(data, new)
    assert a.post_id.tolist() == b.post_id.tolist()
    assert bool(a.loc[a.post_id.eq("lifestyle-case"), "correct"].iloc[0])
    assert not bool(b.loc[b.post_id.eq("lifestyle-case"), "correct"].iloc[0])
    metrics, per, matrix = score(b, new["evaluation_labels"])
    assert len(per) == 12 and len(matrix["prediction_columns"]) == 13
    assert sum(map(sum, matrix["counts"])) == len(b)
    assert metrics["accuracy"] == 0.5
    assert metrics["macro_f1"] == pytest.approx(1 / 12)
    assert metrics["excluded_predictions"] == 1
    assert SENTINEL not in per.category.tolist()


def test_reduced12_scenario_aware_disagreement():
    old, new = definition("reduced_11"), definition("reduced_12")
    for scenario, disagrees in [(old, False), (new, True)]:
        row = pd.Series(
            {
                "a__correct": True,
                "b__correct": not disagrees,
                "a__scenario_prediction": scenario["mapping"]["lifestyle"],
                "b__scenario_prediction": scenario["mapping"]["beauty"],
            }
        )
        assert error_flags(row, ["a", "b"])["disagreement"] is disagrees
        assert error_flags(row, ["a", "b"])["one_correct_another_wrong"] is disagrees


def test_active_catalog_and_historical_reproduction():
    from app.ml.evaluation.category_frozen_comparison import scenario_ids

    assert scenario_ids(active_only=True) == ["original_23", "reduced_12"]
    assert "reduced_11" in scenario_ids()
    old = definition("reduced_11")
    assert old["mapping"]["lifestyle"] == "beauty_fashion_lifestyle"
