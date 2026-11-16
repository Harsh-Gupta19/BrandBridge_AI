"""Ranking metrics, weak labels and the pure harness (app.ml.evaluation)."""

import math

import pytest

from app.ml.evaluation import metrics
from app.ml.evaluation.harness import Evaluation, evaluate_rankings
from app.ml.evaluation.weak_labels import (
    campaign_need,
    category_overlap_ranking,
    creator_facts,
    grades_for,
    weak_grade,
)

GRADES = {"a": 3, "b": 1, "c": 2}  # relevant: a, b, c


def test_precision_recall_hit() -> None:
    ranked = ["a", "x", "b", "y", "z", "c"]
    assert metrics.precision_at_k(ranked, GRADES, 5) == pytest.approx(2 / 5)
    assert metrics.recall_at_k(ranked, GRADES, 5) == pytest.approx(2 / 3)
    assert metrics.recall_at_k(ranked, GRADES, 6) == 1.0
    assert metrics.hit_at_k(ranked, GRADES, 1) == 1.0
    assert metrics.hit_at_k(["x", "y"], GRADES, 2) == 0.0
    assert metrics.precision_at_k(ranked, GRADES, 0) == 0.0
    assert metrics.recall_at_k(ranked, {}, 5) == 0.0


def test_ndcg_is_one_for_the_ideal_order_and_graded() -> None:
    assert metrics.ndcg_at_k(["a", "c", "b"], GRADES, 3) == pytest.approx(1.0)
    worse = metrics.ndcg_at_k(["b", "c", "a"], GRADES, 3)
    assert 0 < worse < 1
    # a relevant item outside k counts for nothing
    assert metrics.ndcg_at_k(["x", "y", "z", "a"], GRADES, 3) == 0.0
    assert metrics.ndcg_at_k(["a"], {}, 3) == 0.0
    assert metrics.dcg_at_k([3, 2], 2) == pytest.approx(3 + 2 / math.log2(3))


def test_average_precision() -> None:
    # hits at ranks 1 and 3 of 3 relevant: (1/1 + 2/3) / 3
    assert metrics.average_precision(["a", "x", "b"], GRADES) == pytest.approx((1 + 2 / 3) / 3)
    assert metrics.average_precision(["x", "y"], GRADES) == 0.0
    assert metrics.average_precision(["a", "x", "b", "c"], GRADES, k=1) == pytest.approx(1 / 3)


def test_query_metrics_and_summarise() -> None:
    one = metrics.query_metrics(["a", "x"], GRADES, k=2, top_n=10)
    assert one["p@2"] == 0.5 and one["relevant"] == 3.0
    two = metrics.query_metrics(["x", "y"], GRADES, k=2, top_n=10)
    summary = metrics.summarise([one, two])
    assert summary["p@2"] == pytest.approx(0.25) and summary["queries"] == 2.0
    assert metrics.summarise([]) == {"queries": 0.0}


# ---- weak labels ------------------------------------------------------------------------


def need(**overrides):
    base = dict(
        category="food", preferred_categories=["Health"], creator_categories=[],
        platforms=["INSTAGRAM"], languages=["hi", "mr"],
    )  # fmt: skip
    base.update(overrides)
    return campaign_need("camp", **base)


def test_weak_grade_rubric() -> None:
    n = need()
    assert n.categories == {"food", "nutrition"}
    food_reel_hindi = creator_facts(
        "p", categories=["Food"], rate_platforms=["INSTAGRAM"], languages=["hi"]
    )
    both = creator_facts(
        "q", categories=["food", "nutrition"], rate_platforms=["instagram"], languages=["mr"]
    )
    no_platform = creator_facts(
        "r", categories=["food"], rate_platforms=["YOUTUBE"], languages=["hi"]
    )
    wrong_language = creator_facts(
        "s", categories=["food"], rate_platforms=["INSTAGRAM"], languages=["ta"]
    )
    other = creator_facts("t", categories=["tech"], rate_platforms=["INSTAGRAM"], languages=["hi"])
    assert weak_grade(n, food_reel_hindi) == 1
    assert weak_grade(n, both) == 2
    assert weak_grade(n, no_platform) == 0
    assert weak_grade(n, wrong_language) == 0
    assert weak_grade(n, other) == 0
    # Nothing asked: relevant on platform and language alone.
    open_need = need(category=None, preferred_categories=[], languages=[])
    assert weak_grade(open_need, other) == 1
    assert grades_for(n, [food_reel_hindi, both, no_platform, other]) == {"p": 1, "q": 2}


def test_category_overlap_ranking_orders_by_fit_then_followers() -> None:
    n = need()
    a = creator_facts("a", categories=["food"], rate_platforms=["INSTAGRAM"], languages=["hi"])
    b = creator_facts(
        "b", categories=["food", "nutrition"], rate_platforms=["INSTAGRAM"], languages=["hi"]
    )
    c = creator_facts("c", categories=["food"], rate_platforms=["INSTAGRAM"], languages=["hi"])
    d = creator_facts("d", categories=["tech"], rate_platforms=["INSTAGRAM"], languages=["hi"])
    assert category_overlap_ranking(n, [a, b, c, d], tiebreak={"a": 10, "c": 100}) == [
        "b",
        "c",
        "a",
        "d",
    ]


# ---- the pure harness ---------------------------------------------------------------------


def test_evaluate_rankings_skips_unlabelled_queries_and_reports_a_table() -> None:
    rankings = {"c1": ["a", "x", "b"], "c2": ["x", "y"], "c3": ["q"]}
    grades = {"c1": {"a": 2, "b": 1}, "c2": {"y": 1}, "c3": {}}
    ev = evaluate_rankings(rankings, grades, k=2, top_n=3)
    assert set(ev.per_query) == {"c1", "c2"} and ev.skipped == ["c3"]
    s = ev.summary
    assert s["queries"] == 2.0 and s["skipped"] == 1.0
    assert s["p@2"] == pytest.approx((0.5 + 0.5) / 2)
    header = Evaluation.table_header(2, 3)
    assert header.startswith("| variant | queries | P@2 | R@2 | NDCG@2 | hit@2 | MAP@3 | R@3 |")
    row = ev.table_row("semantic")
    assert row.startswith("| semantic | 2 | 0.500 |")
