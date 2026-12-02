"""Matching v3 P8: drop-one variants and variance shares of CF2's brand side (synthetic data)."""

import pytest

from app.ml.training.matching_v3 import p8


def _row(pid, sub, best, cat, rq, sc=0.8, gate=True, **others):
    comps = {"sub": sub, "best_post": best, "format": None, "intent": None, "commercial": None, "tags": None}
    comps.update(others)
    return {"creator_pid": pid, **{f"c_{k}": v for k, v in comps.items()}, "category_fit": cat, "rq": rq,
            "sc": sc, "gate_pass": gate}


def test_variant_sb():
    r = _row("a", 1.0, 0.0, 0.5, 1.0)
    ca = (0.30 * 1.0 + 0.25 * 0.0) / 0.55
    assert p8.variant_sb(r, None) == pytest.approx(0.75 * ca + 0.15 * 0.5 + 0.10 * 1.0)
    assert p8.variant_sb(r, "-sub") == pytest.approx(0.75 * 0.0 + 0.15 * 0.5 + 0.10)
    assert p8.variant_sb(r, "-category_fit") == pytest.approx((0.75 * ca + 0.10) / 0.85)
    none = _row("z", None, None, 0.5, 0.5)
    assert p8.variant_sb(none, None) == pytest.approx(0.5)


def test_order_and_terms_add_up():
    rows = [_row("a", 1.0, 0.1, 0.0, 0.5), _row("b", 0.0, 0.9, 1.0, 0.5), _row("c", 0.5, 0.5, 0.5, 0.5, gate=False)]
    assert p8.order(rows, None)[-1] == "c"  # below the gate last
    assert p8.order(rows, "-sub")[0] == "b"
    for r in rows:
        assert sum(p8.cf2_terms(r).values()) == pytest.approx(p8.variant_sb(r, None))


def test_variance_shares_sum_to_one():
    terms = [{"x": 0.1, "y": 0.2}, {"x": 0.3, "y": 0.1}, {"x": 0.5, "y": 0.4}]
    s = p8.variance_shares(terms)
    assert sum(s.values()) == pytest.approx(1.0)
    assert p8.variance_shares([{"x": 1.0}, {"x": 1.0}]) is None
    assert p8.mean_shares([s, None]) == {k: round(v, 4) for k, v in s.items()}
