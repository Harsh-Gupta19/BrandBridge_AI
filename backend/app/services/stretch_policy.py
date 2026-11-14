"""Stretch policies used by eligibility: R5 budget and the follower-count rule.

Both use the same curve. Small numbers get a lot of slack, large numbers get little:

    u(X) = 4 * (X / 1,000) ** -p,   p = ln(8) / ln(100)  ~ 0.4515
    u(1,000) = 4 (400 %),  u(1,00,000) = 0.5 (50 %)

Budget (budget_stretch_v2): stretches UP from the campaign cap B.
    limit = B * (1 + u(B)), rounded UP to Rs 100 (raw <= 5,000) or Rs 1,000, max 5 * B.
    ask   = max(cheapest matching rate, creator minimum rate).
    ask <= B -> PASS;  B < ask <= limit -> REVIEW (negotiable);  ask > limit -> FAIL.
    No lower bound.

Followers (follower_floor_v1): stretches DOWN from the campaign minimum M.
    floor = M / (1 + u(M)), rounded DOWN to 100 (raw <= 50,000) or 1,000, min M / 5.
    followers >= M -> PASS;  floor <= followers < M -> REVIEW;  followers < floor -> FAIL.
    Unknown followers -> REVIEW. No upper bound.

fit falls in a straight line from 1.0 (at B or M) to 0.5 (at the limit or floor), and is
0.0 beyond it. The eligibility rule stores confidence = 1 - fit for REVIEW rows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

BUDGET_POLICY_VERSION = "budget_stretch_v2"
FOLLOWER_POLICY_VERSION = "follower_floor_v1"

# Shared curve anchors: (value, stretch fraction). Keep configurable.
ANCHOR_LOW = (Decimal("1000"), Decimal("4"))  # 1,000 -> 400 %
ANCHOR_HIGH = (Decimal("100000"), Decimal("0.5"))  # 1,00,000 -> 50 %
MAX_MULTIPLE = Decimal("5")  # budget limit <= 5 x B; follower floor >= M / 5
FIT_AT_EDGE = 0.5

BUDGET_ROUND_THRESHOLD, BUDGET_STEP_SMALL, BUDGET_STEP_LARGE = (
    Decimal("5000"), Decimal("100"), Decimal("1000"))
FOLLOWER_ROUND_THRESHOLD, FOLLOWER_STEP_SMALL, FOLLOWER_STEP_LARGE = (
    Decimal("50000"), Decimal("100"), Decimal("1000"))

_CENT = Decimal("0.01")


def _exponent() -> float:
    (x1, s1), (x2, s2) = ANCHOR_LOW, ANCHOR_HIGH
    return math.log(float(s1 / s2)) / math.log(float(x2 / x1))


EXPONENT = _exponent()  # ~0.4515


def stretch_fraction(x: Decimal) -> Decimal:
    """u(x): 4.0 at 1,000, 0.5 at 1,00,000."""
    x1, s1 = ANCHOR_LOW
    return Decimal(repr(float(s1) * float(_positive(x) / x1) ** -EXPONENT))


def _positive(value: Decimal | int) -> Decimal:
    v = Decimal(value)
    if not v.is_finite() or v <= 0:
        raise ValueError(f"must be a positive finite number, got {value!r}")
    return v


def _round(value: Decimal, step: Decimal, rounding: str) -> Decimal:
    return (value / step).to_integral_value(rounding=rounding) * step


# ---- budget ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class BudgetStretch:
    budget: Decimal
    stretch_fraction: Decimal
    raw_limit: Decimal
    rounding_step: Decimal
    limit: Decimal
    allowance: Decimal
    stretch_pct: Decimal
    policy_version: str = BUDGET_POLICY_VERSION


def budget_stretch(budget: Decimal | int) -> BudgetStretch:
    b = _positive(budget)
    u = stretch_fraction(b)
    raw = (b * (1 + u)).quantize(_CENT, rounding=ROUND_HALF_UP)
    step = BUDGET_STEP_SMALL if raw <= BUDGET_ROUND_THRESHOLD else BUDGET_STEP_LARGE
    limit = min(_round(raw, step, ROUND_CEILING), b * MAX_MULTIPLE)
    allowance = limit - b
    pct = (allowance / b * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return BudgetStretch(b, u, raw, step, limit, allowance, pct)


def stretch_limit(budget: Decimal | int) -> Decimal:
    return budget_stretch(budget).limit


def effective_ask(rate: Decimal | None, floor: Decimal | None) -> Decimal | None:
    """What the creator will actually charge: the higher of their rate and their minimum."""
    values = [Decimal(v) for v in (rate, floor) if v is not None]
    return max(values) if values else None


def budget_fit(ask: Decimal | int, budget: Decimal | int) -> float:
    """1.0 at or under the budget, falling to 0.5 at the stretch limit, 0.0 beyond it."""
    b, a = _positive(budget), Decimal(ask)
    if a <= b:
        return 1.0
    limit = stretch_limit(b)
    if a > limit:
        return 0.0
    return 1.0 - (1.0 - FIT_AT_EDGE) * float((a - b) / (limit - b))


# ---- followers ------------------------------------------------------------------------------


@dataclass(frozen=True)
class FollowerFloor:
    minimum: Decimal
    stretch_fraction: Decimal
    raw_floor: Decimal
    rounding_step: Decimal
    floor: int
    allowance: int  # minimum - floor
    under_pct: Decimal  # allowance / minimum * 100
    policy_version: str = FOLLOWER_POLICY_VERSION


def follower_floor_detail(minimum: int | Decimal) -> FollowerFloor:
    m = _positive(minimum)
    u = stretch_fraction(m)
    raw = (m / (1 + u)).quantize(_CENT, rounding=ROUND_HALF_UP)
    step = FOLLOWER_STEP_SMALL if raw <= FOLLOWER_ROUND_THRESHOLD else FOLLOWER_STEP_LARGE
    floor = max(_round(raw, step, ROUND_FLOOR), _round(m / MAX_MULTIPLE, Decimal("1"), ROUND_CEILING))
    allowance = m - floor
    pct = (allowance / m * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return FollowerFloor(m, u, raw, step, int(floor), int(allowance), pct)


def follower_floor(minimum: int | Decimal) -> int:
    return follower_floor_detail(minimum).floor


def follower_fit(followers: int | None, minimum: int | Decimal) -> float | None:
    """1.0 at or above the minimum, falling to 0.5 at the floor, 0.0 below it.
    None when the follower count is unknown."""
    m = _positive(minimum)
    if followers is None:
        return None
    f = Decimal(followers)
    if f >= m:
        return 1.0
    floor = Decimal(follower_floor(m))
    if f < floor:
        return 0.0
    return 1.0 - (1.0 - FIT_AT_EDGE) * float((m - f) / (m - floor))


# ---- text helpers ---------------------------------------------------------------------------


def pct_over(value: Decimal | int, base: Decimal | int) -> int:
    return int(((Decimal(value) / Decimal(base) - 1) * 100).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP))


def pct_under(value: Decimal | int, base: Decimal | int) -> int:
    return int(((1 - Decimal(value) / Decimal(base)) * 100).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP))


def inr(amount: Decimal | int) -> str:
    return f"₹{int(Decimal(amount).to_integral_value(rounding=ROUND_HALF_UP)):,}"


def count(n: Decimal | int) -> str:
    return f"{int(n):,}"
