"""What Matching v3 adds AROUND budget_stretch_v2. The curve itself lives in stretch_policy.py and
is not changed here: same anchors, exponent, rounding, 5x cap and version strings.

* validate_budget   reject missing / bool / non-numeric / NaN / inf / zero / negative
* package_price     sum of count x active rate per required deliverable; None if any is unknown
* classify_price    WITHIN_BUDGET | ABOVE_BUDGET | OVER_LIMIT | PRICE_UNKNOWN | NO_BUDGET (+ strict);
                    the ask is filled whenever the price is known, NO_BUDGET included
* shortlist_total   whole-campaign check: sum the asks, evaluate the TOTAL with the same policy

Pure functions: no database, nothing written to a rate card. Not wired into any endpoint yet.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from app.services.stretch_policy import (
    BUDGET_POLICY_VERSION,
    budget_fit,
    budget_stretch,
    effective_ask,
)

RateKey = tuple[str, str]  # (platform, content_type)


class BudgetInputError(ValueError):
    pass


def validate_budget(value: Any) -> Decimal:
    """A budget must be a positive finite number. Callers treat None as 'not set' (rule SKIPPED)
    BEFORE calling this; this function never turns a missing budget into zero."""
    if (value is None or isinstance(value, bool)
            or not isinstance(value, (int, float, Decimal, str))):
        raise BudgetInputError(f"budget must be a number, got {type(value).__name__}")
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation as exc:
        raise BudgetInputError(f"budget is not a number: {value!r}") from exc
    if not d.is_finite() or d <= 0:
        raise BudgetInputError(f"budget must be positive and finite, got {value!r}")
    return d


@dataclass(frozen=True)
class Deliverable:
    platform: str  # INSTAGRAM | YOUTUBE | BLUESKY
    content_type: str  # REEL | STORY | POST | SHORT | VIDEO | CAROUSEL | OTHER
    count: int = 1


@dataclass(frozen=True)
class PackageChoice:
    """How a package is priced: itemised (count x rate per deliverable) or one covering bundle."""

    price: Decimal | None  # the cheaper of the two; None = unknown
    itemised: Decimal | None  # sum of count x rate; None when a deliverable has no rate
    bundle: int | None = None  # index into ``bundle_prices`` of the bundle used, else None


def package_choice(
    deliverables: Sequence[Deliverable],
    active_rates: Mapping[RateKey, Decimal],
    bundle_prices: Iterable[tuple[Mapping[RateKey, int], Decimal]] = (),
) -> PackageChoice:
    """``package_price`` with its working: the itemised sum and which bundle (if any) won."""
    if not deliverables:
        return PackageChoice(None, None)
    need: dict[RateKey, int] = {}
    for d in deliverables:
        key = (d.platform, d.content_type)
        need[key] = need.get(key, 0) + max(int(d.count), 1)
    itemised: Decimal | None = Decimal(0)
    for key, n in need.items():
        if key not in active_rates:
            itemised = None
            break
        itemised += Decimal(active_rates[key]) * n
    best, used = itemised, None
    for index, (items, price) in enumerate(bundle_prices):
        # A bundle counts only if it covers the whole package.
        if all(items.get(k, 0) >= n for k, n in need.items()):
            p = Decimal(price)
            if best is None or p < best:
                best, used = p, index
    return PackageChoice(best, itemised, used)


def package_price(
    deliverables: Sequence[Deliverable],
    active_rates: Mapping[RateKey, Decimal],
    bundle_prices: Iterable[tuple[Mapping[RateKey, int], Decimal]] = (),
) -> Decimal | None:
    """Price of the full required package from the creator's own ACTIVE rates.

    active_rates : {(platform, content_type): rate_amount}  (INR only; the caller drops non-INR)
    bundle_prices: [({(platform, content_type): quantity}, price_inr)] from active rate_card_bundles
    Returns None (unknown) when any required deliverable has no active rate and no bundle covers
    it. Never invents a price and never writes to the rate card.
    """
    return package_choice(deliverables, active_rates, bundle_prices).price


class PriceBand(StrEnum):
    WITHIN_BUDGET = "WITHIN_BUDGET"
    ABOVE_BUDGET = "ABOVE_BUDGET"  # inside the suggested stretch -> REVIEW
    OVER_LIMIT = "OVER_LIMIT"  # above the stretch limit -> FAIL
    PRICE_UNKNOWN = "PRICE_UNKNOWN"  # no comparable price -> never called affordable
    NO_BUDGET = "NO_BUDGET"  # B not set -> rule SKIPPED


@dataclass(frozen=True)
class PriceCheck:
    band: PriceBand
    ask: Decimal | None
    budget: Decimal | None
    limit: Decimal | None
    overrun_inr: Decimal | None
    overrun_pct: Decimal | None
    budget_fit: float | None
    strict: bool
    policy_version: str = BUDGET_POLICY_VERSION


def classify_price(
    package: Decimal | None,
    creator_minimum: Decimal | None,
    budget: Any,
    *,
    strict: bool = False,
) -> PriceCheck:
    ask = effective_ask(package, creator_minimum) if package is not None else None
    if budget is None:
        # No cap: no band to judge, but her price is still her price (E01 / E02 / E04 show it).
        return PriceCheck(PriceBand.NO_BUDGET, ask, None, None, None, None, None, strict)
    b = validate_budget(budget)
    limit = b if strict else budget_stretch(b).limit
    if ask is None:
        return PriceCheck(PriceBand.PRICE_UNKNOWN, None, b, limit, None, None, None, strict)
    over = ask - b
    pct = (over / b * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if ask <= b:
        return PriceCheck(PriceBand.WITHIN_BUDGET, ask, b, limit, Decimal(0), Decimal(0), 1.0, strict)
    if ask <= limit:
        fit = budget_fit(ask, b) if not strict else 1.0
        return PriceCheck(PriceBand.ABOVE_BUDGET, ask, b, limit, over, pct, fit, strict)
    return PriceCheck(PriceBand.OVER_LIMIT, ask, b, limit, over, pct, 0.0, strict)


def shortlist_total(
    asks: Sequence[Decimal | None], total_budget: Any, *, strict: bool = False
) -> PriceCheck:
    """Whole-campaign scope: the SUM of the shortlisted creators' asks against the campaign total.
    Any unknown ask makes the total unknown. Passing per-creator checks never implies this passes."""
    if any(a is None for a in asks):
        b = validate_budget(total_budget) if total_budget is not None else None
        return PriceCheck(PriceBand.PRICE_UNKNOWN, None, b, None, None, None, None, strict)
    total = sum((Decimal(a) for a in asks), Decimal(0))
    return classify_price(total, None, total_budget, strict=strict)
