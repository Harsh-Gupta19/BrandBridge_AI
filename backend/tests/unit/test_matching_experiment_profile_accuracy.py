"""Profile accuracy metrics (pure)."""

from __future__ import annotations

import pytest

from app.ml.training.matching_experiment import profile_accuracy as pa

GOLD = {"category_shares": {"food": 0.6, "travel": 0.4}, "sponsored_share": 0.2,
        "language_shares": {"english": 0.5, "hinglish": 0.5}}


def test_top_niche_breaks_ties_by_id_and_handles_empty():
    assert pa.top_niche({"b": 0.5, "a": 0.5}) == "a"
    assert pa.top_niche({}) is None and pa.top_niche(None) is None


def test_total_variation_bounds():
    assert pa.total_variation({"a": 1.0}, {"a": 1.0}) == 0.0
    assert pa.total_variation({"a": 1.0}, {"b": 1.0}) == 1.0
    assert pa.total_variation({"a": 0.6, "b": 0.4}, {"a": 0.4, "b": 0.6}) == pytest.approx(0.2)
    assert pa.total_variation({}, {"a": 1.0}) is None


def test_profile_errors_against_gold():
    predicted = {"category_shares": {"travel": 0.7, "food": 0.3}, "sponsored_share": 0.5,
                 "language_shares": {"english": 0.5, "hinglish": 0.5}}
    errors = pa.profile_errors(GOLD, predicted)
    assert errors["top_niche_match"] is False
    assert errors["category_share_error"] == pytest.approx(0.3)
    assert errors["sponsored_share_error"] == pytest.approx(0.3)
    assert errors["language_share_error"] == 0.0


def test_missing_values_are_not_counted_as_errors():
    errors = pa.profile_errors(GOLD, {"category_shares": {}, "sponsored_share": None})
    assert errors == {"top_niche_match": None, "category_share_error": None,
                      "sponsored_share_error": None, "language_share_error": None}


def test_aggregate_and_views():
    perfect = pa.profile_errors(GOLD, GOLD)
    off = pa.profile_errors(GOLD, {"category_shares": {"travel": 1.0}, "sponsored_share": 0.6,
                                   "language_shares": {"english": 1.0}})
    out = pa.by_view({"c1": perfect, "c2": off, "c3": perfect}, {"c1": "clean", "c2": "in_sample"})
    assert out["all"]["creators"] == 3 and out["all"]["top_niche_accuracy"] == pytest.approx(2 / 3)
    assert out["clean"]["category_share_error"] == 0.0
    assert out["in_sample"]["sponsored_share_error"] == pytest.approx(0.4)
    assert out["in_sample"]["language_share_n"] == 1


def test_same_posts_keeps_only_gold_labelled_posts():
    assert pa.same_posts({"p1": 1, "p2": 2, "p3": 3}, ["p1", "p3", "p9"]) == {"p1": 1, "p3": 3}
