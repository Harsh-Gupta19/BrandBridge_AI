"""ORACLE: gold to prediction rows, labelled cells only, train / validation only."""

from __future__ import annotations

import inspect
import json
import uuid

import numpy as np
import pytest

from app.ml.content.signals import resolve_item
from app.ml.training.matching_experiment.config import OracleConfig
from app.ml.training.matching_experiment.content_rebuild import oracle
from app.ml.training.matching_experiment.content_rebuild.prediction_store import predictions_by_post

DIMS = ("category", "subcategory", "subject_tags", "editorial_format", "intent", "commercial_intent", "language")


def _record(pid: str, split: str = "train", unlabeled: tuple[str, ...] = (), **values) -> dict:
    base = {"post_id": pid, "creator_pid": "c_" + pid, "split": split, "category": "food_and_cooking",
            "subcategory": "food_and_cooking__recipes", "subject_tags": np.array(["tag_a"]),
            "editorial_format": np.array(["tutorial", "listicle", "review"]), "intent": "teach",
            "commercial_intent": "brand_sponsored", "language": "hinglish"}
    base |= values
    base |= {f"{d}_state": ("reviewed_empty" if d in unlabeled else "labeled") for d in DIMS}
    return base


def test_gold_becomes_the_three_prediction_rows():
    uid = str(uuid.UUID(int=7))
    rows, counts = oracle.gold_rows([_record(uid)], {uid: "h7"}, OracleConfig())
    assert [r["output_type"] for r in rows] == ["OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"]
    assert all(r["input_hash"] == "h7" and r["decided_by"] == "GOLD" for r in rows)
    out01 = json.loads(rows[0]["result_json"])
    assert rows[0]["label"] == "food_and_cooking" and rows[0]["sublabel"] == "food_and_cooking__recipes"
    assert out01["intent"] == {"id": "teach", "score": 1.0}
    assert [t["id"] for t in out01["editorial_formats"]] == ["tutorial", "listicle", "review"]
    assert json.loads(rows[1]["result_json"])["sponsored_candidate"] == "SPONSORED"
    item = resolve_item(uuid.UUID(uid), predictions_by_post(rows)[uid])
    assert item.category == "food_and_cooking" and item.intent == "teach"
    assert item.language_group == "hinglish" and item.sponsored_candidate == "SPONSORED"
    assert counts["posts"] == 1


@pytest.mark.parametrize(("label", "expected"), [("organic", "ORGANIC"), ("affiliate_marketplace", "SPONSORED"),
                                                 ("self_promotion", "UNKNOWN")])
def test_the_sponsored_mapping_is_production_at_a_certain_band(label, expected):
    rows, _ = oracle.gold_rows([_record("p", commercial_intent=label)], {"p": "h"}, OracleConfig())
    assert json.loads(rows[1]["result_json"])["sponsored_candidate"] == expected


def test_unlabelled_cells_are_never_filled():
    rows, counts = oracle.gold_rows([_record("p", unlabeled=("commercial_intent", "intent", "subject_tags"))],
                                    {"p": "h"}, OracleConfig())
    assert [r["output_type"] for r in rows] == ["OUTPUT01", "LANGUAGE"]
    result = json.loads(rows[0]["result_json"])
    assert result["intent"] is None and result["subject_tags"] == []
    assert counts["commercial_intent_not_labeled"] == 1


def test_posts_missing_from_the_export_are_counted_not_used():
    rows, counts = oracle.gold_rows([_record("p")], {}, OracleConfig())
    assert rows == [] and counts["not_in_export"] == 1


def test_a_test_split_row_is_refused():
    with pytest.raises(oracle.SplitError):
        oracle.gold_rows([_record("p", split="test")], {"p": "h"}, OracleConfig())
    with pytest.raises(oracle.SplitError):
        oracle.load_gold(OracleConfig(splits=("train", "test")))


def test_coverage_counts_posts_and_creators_per_split():
    records = [_record("1"), _record("2", split="validation"), _record("3", split="validation")]
    assert oracle.coverage(records) == {"train": {"posts": 1, "creators": 1}, "validation": {"posts": 2, "creators": 2}}


def test_the_module_never_names_the_test_file():
    assert "dataset_v1_test" not in inspect.getsource(oracle)
    assert "allow_test" not in inspect.getsource(oracle)
