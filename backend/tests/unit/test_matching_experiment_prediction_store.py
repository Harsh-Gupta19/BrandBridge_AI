"""Prediction files: rows, ordering, determinism and reading back as signals.Prediction."""

from __future__ import annotations

import uuid

import pytest

from app.ml.content.signals import Prediction, resolve_item
from app.ml.training.matching_experiment.content_rebuild import prediction_store as ps


def _rows():
    return [
        ps.prediction_row("p2", "h2", "LANGUAGE", {"status": "COMPLETED", "label": "english", "label_score": 0.9,
                                                    "sublabel": "Latin", "decided_by": "MODEL", "result": {}}),
        ps.prediction_row("p2", "h2", "OUTPUT01", {"status": "COMPLETED", "label": "food_and_cooking",
                                                    "label_score": 0.8, "sublabel": "food_and_cooking__recipes",
                                                    "decided_by": "MODEL",
                                                    "result": {"intent": {"id": "teach", "score": 0.7},
                                                               "subject_tags": [], "editorial_formats": []}}),
        ps.prediction_row("p2", "h2", "COMMERCIAL_INTENT", {"status": "COMPLETED", "label": "organic",
                                                             "label_score": 0.95, "decided_by": "MODEL",
                                                             "result": {"sponsored_candidate": "ORGANIC"}}),
        ps.prediction_row("p1", None, "OUTPUT01", {"status": "FAILED", "decided_by": "MODEL", "error_code": "E"}),
    ]


def test_rows_are_sorted_by_post_then_output_order():
    order = [(r["post_id"], r["output_type"]) for r in ps.sort_rows(_rows())]
    assert order == [("p1", "OUTPUT01"), ("p2", "OUTPUT01"), ("p2", "COMMERCIAL_INTENT"), ("p2", "LANGUAGE")]


def test_unknown_output_types_are_refused():
    with pytest.raises(ValueError):
        ps.prediction_row("p", "h", "OUTPUT99", {"status": "COMPLETED"})


def test_files_round_trip_and_are_byte_identical(tmp_path):
    a = ps.write_predictions(_rows(), tmp_path / "a.parquet")
    b = ps.write_predictions(list(reversed(_rows())), tmp_path / "b.parquet")
    assert a.read_bytes() == b.read_bytes()
    assert ps.read_rows([a]) == ps.sort_rows(_rows())


def test_rows_read_back_as_predictions_the_summaries_accept(tmp_path):
    path = ps.write_predictions(_rows(), tmp_path / "p.parquet")
    by_post = ps.predictions_by_post(ps.read_rows([path]))
    assert [p.output_type for p in by_post["p2"]] == ["OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"]
    assert isinstance(by_post["p2"][0], Prediction) and by_post["p2"][0].score == 0.8
    item = resolve_item(uuid.UUID(int=2), by_post["p2"])
    assert item.status == "COMPLETED" and item.category == "food_and_cooking"
    assert item.intent == "teach" and item.language_group == "english"
    assert item.sponsored_candidate == "ORGANIC"
    assert resolve_item(uuid.UUID(int=1), by_post["p1"]).status == "FAILED"
