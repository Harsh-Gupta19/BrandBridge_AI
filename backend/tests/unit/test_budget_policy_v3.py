"""Budget policy for Matching v3: the budget_stretch_v2 numbers of design §5 (unchanged curve) and
the checks added around it in app/services/budget_policy.py. Ported from the bundle's
reference/tests/test_budget_reference.py; expected values in fixtures/expected_policy_values.json.
"""

import json
import math
from decimal import Decimal
from pathlib import Path

import pytest

from app.services import budget_policy as bx
from app.services import stretch_policy as sp

EXPECTED = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "expected_policy_values.json").read_text()
)


def test_policy_versions_and_exponent_are_the_frozen_ones():
    assert sp.BUDGET_POLICY_VERSION == EXPECTED["policy"]["budget"] == "budget_stretch_v2"
    assert sp.FOLLOWER_POLICY_VERSION == EXPECTED["policy"]["followers"] == "follower_floor_v1"
    assert sp.EXPONENT == pytest.approx(EXPECTED["policy"]["exponent"], abs=1e-15)
    assert sp.EXPONENT == pytest.approx(math.log(8) / math.log(100))
    assert sp.MAX_MULTIPLE == 5 and sp.FIT_AT_EDGE == 0.5
    assert bx.BUDGET_POLICY_VERSION is sp.BUDGET_POLICY_VERSION


@pytest.mark.parametrize("row", EXPECTED["budget"], ids=lambda r: f"B={r['budget']}")
def test_budget_limits(row):
    s = sp.budget_stretch(row["budget"])
    assert int(s.limit) == row["limit"]
    assert int(s.rounding_step) == row["step"]
    assert s.raw_limit == Decimal(row["raw_limit"])
    assert s.stretch_pct == Decimal(row["stretch_pct"])


@pytest.mark.parametrize("row", EXPECTED["followers"], ids=lambda r: f"M={r['minimum']}")
def test_follower_floors(row):
    f = sp.follower_floor_detail(row["minimum"])
    assert sp.follower_floor(row["minimum"]) == f.floor == row["floor"]
    assert int(f.rounding_step) == row["step"]
    assert f.raw_floor == Decimal(row["raw_floor"])
    assert f.under_pct == Decimal(row["under_pct"])


def test_the_ends_of_the_design_tables():
    assert sp.stretch_limit(1_000) == 5_000 and sp.stretch_limit(1_000_000) == 1_177_000
    assert sp.follower_floor(1_000) == 200 and sp.follower_floor(1_000_000) == 849_000


def test_limit_bounds_and_monotonic():
    prev = Decimal(0)
    for b in list(range(100, 5001, 37)) + list(range(5000, 2_000_001, 991)):
        lim = sp.stretch_limit(b)
        assert b < lim <= 5 * b
        assert lim >= prev
        prev = lim


def test_budget_fit_shape():
    assert sp.budget_fit(20000, 20000) == 1.0
    assert sp.budget_fit(41000, 20000) == pytest.approx(0.5)
    assert sp.budget_fit(41001, 20000) == 0.0
    assert sp.budget_fit(25000, 20000) == pytest.approx(0.881, abs=1e-3)


@pytest.mark.parametrize("row", EXPECTED["budget_fit_examples_B20000"], ids=lambda r: str(r["ask"]))
def test_budget_fit_examples(row):
    assert sp.budget_fit(row["ask"], 20000) == pytest.approx(row["fit"], abs=5e-5)


@pytest.mark.parametrize("bad", [True, False, "abc", 0, -1, float("nan"), float("inf"), [], {}, None])
def test_invalid_budget(bad):
    with pytest.raises(bx.BudgetInputError):
        bx.validate_budget(bad)


def test_valid_budget_is_a_decimal():
    assert bx.validate_budget(20000) == Decimal(20000)
    assert bx.validate_budget("1500.50") == Decimal("1500.50")
    assert bx.validate_budget(Decimal("0.01")) == Decimal("0.01")


def test_missing_budget_is_skipped_not_zero():
    c = bx.classify_price(Decimal(5000), None, None)
    assert c.band == bx.PriceBand.NO_BUDGET and c.budget is None and c.budget_fit is None


def test_bands_at_boundaries():
    within = bx.classify_price(Decimal(20000), None, 20000)
    assert within.band == bx.PriceBand.WITHIN_BUDGET and within.budget_fit == 1.0
    assert within.limit == 41000 and within.policy_version == "budget_stretch_v2"
    c = bx.classify_price(Decimal(41000), None, 20000)
    assert c.band == bx.PriceBand.ABOVE_BUDGET
    assert c.overrun_inr == 21000 and c.overrun_pct == Decimal("105.0")
    assert c.budget_fit == pytest.approx(0.5)
    over = bx.classify_price(Decimal(41001), None, 20000)
    assert over.band == bx.PriceBand.OVER_LIMIT and over.budget_fit == 0.0


def test_creator_minimum_wins():
    c = bx.classify_price(Decimal(18000), Decimal(25000), 20000)
    assert c.ask == 25000 and c.band == bx.PriceBand.ABOVE_BUDGET
    assert c.budget_fit == pytest.approx(0.881, abs=1e-3)


def test_strict_mode():
    c = bx.classify_price(Decimal(20001), None, 20000, strict=True)
    assert c.band == bx.PriceBand.OVER_LIMIT and c.limit == 20000 and c.strict is True
    assert bx.classify_price(Decimal(20000), None, 20000, strict=True).band == (
        bx.PriceBand.WITHIN_BUDGET
    )


def test_unknown_price_never_affordable():
    c = bx.classify_price(None, Decimal(9000), 20000)
    assert c.band == bx.PriceBand.PRICE_UNKNOWN and c.ask is None and c.budget_fit is None


def test_an_invalid_budget_is_an_error_not_a_band():
    with pytest.raises(bx.BudgetInputError):
        bx.classify_price(Decimal(5000), None, 0)


def test_package_price():
    rates = {("INSTAGRAM", "REEL"): Decimal(12000), ("INSTAGRAM", "STORY"): Decimal(3000)}
    pkg = [bx.Deliverable("INSTAGRAM", "REEL", 1), bx.Deliverable("INSTAGRAM", "STORY", 2)]
    assert bx.package_price(pkg, rates) == 18000
    bundle = [({("INSTAGRAM", "REEL"): 1, ("INSTAGRAM", "STORY"): 3}, Decimal(15000))]
    assert bx.package_price(pkg, rates, bundle) == 15000
    assert bx.package_price([bx.Deliverable("YOUTUBE", "VIDEO")], rates) is None
    assert bx.package_price([], rates) is None


def test_a_bundle_counts_only_when_it_covers_the_whole_package():
    rates = {("INSTAGRAM", "REEL"): Decimal(12000), ("INSTAGRAM", "STORY"): Decimal(3000)}
    pkg = [bx.Deliverable("INSTAGRAM", "REEL", 1), bx.Deliverable("INSTAGRAM", "STORY", 2)]
    partial = [({("INSTAGRAM", "REEL"): 1, ("INSTAGRAM", "STORY"): 1}, Decimal(9000))]
    assert bx.package_price(pkg, rates, partial) == 18000
    covering = [({("YOUTUBE", "VIDEO"): 1}, Decimal(40000))]
    assert bx.package_price([bx.Deliverable("YOUTUBE", "VIDEO")], rates, covering) == 40000


def test_shortlist_total_not_each_creator():
    each = [bx.classify_price(Decimal(30000), None, 50000).band for _ in range(3)]
    assert each == [bx.PriceBand.WITHIN_BUDGET] * 3
    c = bx.shortlist_total([Decimal(30000)] * 3, 50000)  # each <= 50k, total 90k > limit 85k
    assert c.band == bx.PriceBand.OVER_LIMIT and c.ask == 90000 and c.limit == 85000
    assert bx.shortlist_total([Decimal(20000), None], 50000).band == bx.PriceBand.PRICE_UNKNOWN
    assert bx.shortlist_total([Decimal(20000), Decimal(25000)], 50000).band == (
        bx.PriceBand.WITHIN_BUDGET
    )
