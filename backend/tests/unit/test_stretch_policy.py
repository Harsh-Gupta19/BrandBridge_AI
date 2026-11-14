"""Stretch policies (budget_stretch_v2, follower_floor_v1): pure functions, no database.

pytest tests/unit/test_stretch_policy.py
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.stretch_policy import (
    BUDGET_POLICY_VERSION,
    EXPONENT,
    FOLLOWER_POLICY_VERSION,
    budget_fit,
    budget_stretch,
    effective_ask,
    follower_fit,
    follower_floor,
    follower_floor_detail,
    pct_over,
    pct_under,
    stretch_fraction,
    stretch_limit,
)


def test_versions_and_shared_curve() -> None:
    assert BUDGET_POLICY_VERSION == "budget_stretch_v2"
    assert FOLLOWER_POLICY_VERSION == "follower_floor_v1"
    assert EXPONENT == pytest.approx(0.4515449935)
    assert float(stretch_fraction(Decimal("1000"))) == pytest.approx(4.0)
    assert float(stretch_fraction(Decimal("100000"))) == pytest.approx(0.5)


# ---- budget ---------------------------------------------------------------------------------


def test_budget_anchors_are_exact() -> None:
    assert stretch_limit(1000) == Decimal("5000")
    assert stretch_limit(100000) == Decimal("150000")


@pytest.mark.parametrize(
    ("budget", "limit"),
    [
        ("100", "500"), ("500", "2500"), ("800", "4000"), ("1000", "5000"),
        ("2000", "8000"), ("2750", "10000"), ("5000", "15000"), ("10000", "25000"),
        ("18000", "38000"), ("20000", "41000"), ("50000", "85000"), ("100000", "150000"),
        ("200000", "274000"), ("500000", "621000"), ("1000000", "1177000"),
    ],
)
def test_budget_reference_table(budget: str, limit: str) -> None:
    assert stretch_limit(Decimal(budget)) == Decimal(limit)


def test_small_budgets_are_capped_at_five_times() -> None:
    s = budget_stretch(Decimal("500"))
    assert s.raw_limit > Decimal("2500")
    assert s.limit == Decimal("2500")
    assert s.stretch_pct == Decimal("400.0")


def test_budget_rounding_steps() -> None:
    assert budget_stretch(800).rounding_step == Decimal("100")
    assert budget_stretch(2000).rounding_step == Decimal("1000")


def test_budget_limit_is_bounded_and_never_decreases() -> None:
    previous = Decimal("0")
    for b in range(100, 2_000_001, 997):
        limit = stretch_limit(b)
        assert Decimal(b) < limit <= 5 * Decimal(b)
        assert limit >= previous
        previous = limit


@pytest.mark.parametrize(
    ("ask", "fit"),
    [("1", 1.0), ("10000", 1.0), ("11000", 0.9666667), ("17500", 0.75),
     ("25000", 0.5), ("25001", 0.0)],
)
def test_budget_fit_against_a_10000_cap(ask: str, fit: float) -> None:
    assert budget_fit(Decimal(ask), Decimal("10000")) == pytest.approx(fit)


def test_effective_ask_is_the_higher_of_rate_and_minimum() -> None:
    assert effective_ask(Decimal("7000"), Decimal("19000")) == Decimal("19000")
    assert effective_ask(Decimal("7000"), None) == Decimal("7000")
    assert effective_ask(None, Decimal("19000")) == Decimal("19000")
    assert effective_ask(None, None) is None


# ---- followers ------------------------------------------------------------------------------


def test_follower_anchors_mirror_the_budget() -> None:
    assert follower_floor(1000) == 200  # 1,000 / 5
    assert follower_floor_detail(100000).raw_floor == Decimal("66666.67")  # 1,00,000 / 1.5
    assert follower_floor(100000) == 66000


@pytest.mark.parametrize(
    ("minimum", "floor"),
    [
        (500, 100), (1000, 200), (3000, 800), (5000, 1700), (10000, 4100), (13000, 5700),
        (20000, 9800), (50000, 29600), (100000, 66000), (150000, 105000),
        (250000, 187000), (700000, 579000), (750000, 624000), (1000000, 849000),
    ],
)
def test_follower_reference_table(minimum: int, floor: int) -> None:
    assert follower_floor(minimum) == floor


def test_follower_floor_never_below_a_fifth() -> None:
    d = follower_floor_detail(500)
    assert d.raw_floor < Decimal("100")  # the curve alone would allow ~77
    assert d.floor == 100


def test_follower_floor_is_bounded_and_never_decreases() -> None:
    previous = 0
    for m in range(100, 2_000_001, 997):
        floor = follower_floor(m)
        assert m / 5 <= floor < m
        assert floor >= previous
        previous = floor


def test_share_allowed_below_falls_as_the_minimum_grows() -> None:
    pcts = [follower_floor_detail(m).under_pct for m in (1000, 10000, 100000, 1000000)]
    assert pcts == sorted(pcts, reverse=True)


@pytest.mark.parametrize(
    ("followers", "fit"),
    [(50000, 1.0), (20000, 1.0), (15000, 0.754902), (9800, 0.5), (9799, 0.0), (0, 0.0)],
)
def test_follower_fit_against_a_20000_minimum(followers: int, fit: float) -> None:
    assert follower_fit(followers, 20000) == pytest.approx(fit)


def test_unknown_followers_have_no_fit() -> None:
    assert follower_fit(None, 20000) is None


@pytest.mark.parametrize("bad", ["0", "-5", "NaN", "Infinity"])
def test_invalid_inputs_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        budget_stretch(Decimal(bad))
    with pytest.raises(ValueError):
        follower_floor(Decimal(bad))


def test_percentages_round_half_up() -> None:
    assert pct_over(9000, 8000) == 13
    assert pct_under(5000, 20000) == 75
    assert pct_under(15000, 20000) == 25
