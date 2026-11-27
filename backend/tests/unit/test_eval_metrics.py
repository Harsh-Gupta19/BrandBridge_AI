"""Phase 9 metrics (app/ml/evaluation/metrics.py): NDCG@k, mismatch@k, exposure, bootstrap."""

import math

import pytest

from app.ml.evaluation import metrics as m


def test_ndcg_is_one_for_the_ideal_order_and_lower_otherwise():
    assert m.ndcg_at_k([3, 2, 1, 0], 5) == 1.0
    worst = m.ndcg_at_k([0, 1, 2, 3], 5)
    assert 0 < worst < 1
    # gains are 2^r - 1 with a log2 discount
    expected = (1 / math.log2(2) + 3 / math.log2(3) + 7 / math.log2(4)) / (
        7 / math.log2(2) + 3 / math.log2(3) + 1 / math.log2(4))
    assert m.ndcg_at_k([1, 2, 3], 5) == pytest.approx(expected)
    assert m.ndcg_at_k([0, 0, 0], 5) is None  # undefined: no gain at all
    assert m.ndcg_at_k([0, 3], 1) == 0.0


def test_random_order_baseline_is_the_mean_over_every_order():
    ratings = [3, 0, 0]
    # the 3 is first in 1/3 of the orders (NDCG 1), second (1/log2 3) and third (1/2) otherwise
    assert m.random_ndcg_at_k(ratings, 5) == pytest.approx((1 + 1 / math.log2(3) + 0.5) / 3)
    assert m.random_ndcg_at_k([0, 0], 5) is None


def test_mismatch_counts_pairs_good_for_exactly_one_side():
    assert m.mismatch_at_k([3, 2, 0, 0], [0, 3, 0, 3], 2) == 0.5  # first only brand, second both
    assert m.mismatch_at_k([3, 2, 0, 0], [0, 3, 0, 3], 5) == 0.5
    assert m.mismatch_at_k([], [], 5) is None


def test_exposure_shares_of_the_top_slots():
    assert m.follower_band(9_999) == "nano (<10k)"
    assert m.follower_band(2_000_000) == "mega (1M+)"
    assert m.follower_band(None) == "unknown"
    shares = m.exposure([["a", "b", "c"], ["a", "c"]], k=2)
    assert shares == {"a": 0.5, "b": 0.25, "c": 0.25}
    assert m.exposure([], k=2) == {}


def test_bootstrap_is_deterministic_and_brackets_the_mean():
    values = {f"c{i}": float(i % 5) / 4 for i in range(60)}
    values["undefined"] = None
    a, b = m.bootstrap(values), m.bootstrap(values)
    assert a == b and a.n == 60
    assert a.low <= a.mean <= a.high
    assert m.bootstrap({}).mean is None
    constant = m.bootstrap({"x": 0.7, "y": 0.7})
    assert constant.low == constant.high == pytest.approx(0.7)


def test_the_paired_difference_uses_only_campaigns_defined_on_both_sides():
    a = {"c1": 0.5, "c2": 0.6, "c3": None}
    b = {"c1": 0.7, "c2": 0.8, "c3": 0.9}
    diff = m.paired_difference(a, b)
    assert diff.n == 2 and diff.mean == pytest.approx(0.2)
    assert diff.low == pytest.approx(0.2) and diff.high == pytest.approx(0.2)
    assert m.paired_difference(a, b).as_dict()["ci95"] == [0.2, 0.2]
