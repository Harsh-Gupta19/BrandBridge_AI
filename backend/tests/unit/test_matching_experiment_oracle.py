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


def test_post_coverage_per_split_and_creators_without_gold():
    records = [_record("1"), _record("1b", creator_pid="c_1"), _record("2", split="validation")]
    out = oracle.post_coverage(records, {"c_1": 4, "c_2": 2, "c_9": 5})
    assert out["train"] == {"creators": 1, "gold_posts": 2, "all_posts_of_these_creators": 4,
                            "gold_share_of_their_posts": 0.5}
    assert out["validation"]["creators"] == 1 and out["export_creators_without_gold"] == 1


def test_run_folder_writes_rows_coverage_and_sums(tmp_path, monkeypatch):
    from app.ml.training.matching_experiment.config import RebuildConfig
    from app.ml.training.matching_experiment.posts_export import (
        build_rows,
        pseudonymise,
        write_export,
    )

    salt = b"s" * 40
    export = build_rows([{"post_id": f"p{i}", "creator_id": "x", "platform": "INSTAGRAM", "caption": "c",
                          "hashtags": None} for i in range(3)], salt)
    write_export(export, tmp_path / "posts", RebuildConfig().posts_export, {})
    pid = pseudonymise("x", salt)
    monkeypatch.setattr(oracle, "load_gold", lambda cfg, root: [_record("p0", creator_pid=pid),
                                                                 _record("p1", creator_pid=pid, split="validation")])
    trainval = tmp_path / RebuildConfig().oracle.dataset_dir / "dataset_v1_trainval.parquet"
    trainval.parent.mkdir(parents=True)
    trainval.write_bytes(b"placeholder: load_gold is stubbed")
    folder = oracle.run_folder(tmp_path / "posts", tmp_path / "runs", RebuildConfig(), root=tmp_path)
    metrics = json.loads((folder / "metrics.json").read_text())
    assert metrics["rows_by_output_type"] == {"COMMERCIAL_INTENT": 2, "LANGUAGE": 2, "OUTPUT01": 2}
    assert metrics["coverage"]["train"]["all_posts_of_these_creators"] == 3
    assert (folder / "SHA256SUMS").read_text().count("\n") == 2
