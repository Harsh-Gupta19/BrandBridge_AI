"""The creator's price for a set of deliverables, read from their own rate card.

One rule for every screen that shows "their card" / "your card" or her ask: E01 / E02 / E04 (the
stored match's ask is re-read through ``live_price``), B11 / B12, E05 invite (pre-filled offer),
C01 apply, C02 / E06 proposal detail and the LangGraph draft invitation. The matcher prices the
same way (``eligibility_v4.package_for`` -> ``budget_policy.package_price`` ->
``classify_price``, which applies her minimum through ``stretch_policy.effective_ask``).

- Each deliverable (e.g. ``INSTAGRAM_REEL`` x 2) is priced at the creator's cheapest ACTIVE INR
  rate for that platform and content type (``rate_card_key``), times its count. A rate counts
  whether or not that platform's account is connected (decision of 1 Dec 2026).
- An active rate-card bundle that covers the whole package and costs less is used instead
  (bundles are on the creator's profile too).
- Her minimum per collaboration (``creator_preferences.min_rate_inr``) raises a lower total to it.
- A deliverable with no rate (and no covering bundle) makes the total unknown (None): never a
  partial sum.

``adjustments`` are the lines that take the itemised table to the total, so a screen that lists
the lines can always add them up: a bundle's saving (negative) and the minimum's top-up
(positive). When a line has no rate but a bundle covers everything, the bundle is the priced
line itself (``covers_lines``).

Pure: no database access; the caller passes the rows it read.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from app.core.content_types import rate_card_key
from app.services.budget_policy import Deliverable, package_choice
from app.services.eligibility_v4 import _bundle_items
from app.services.stretch_policy import effective_ask


@dataclass(frozen=True)
class CardAdjustment:
    kind: Literal["BUNDLE", "MINIMUM"]
    label: str | None  # the bundle's name; None for the minimum
    amount: float  # added to the lines' sum: negative for a bundle saving
    covers_lines: bool = False  # the bundle prices lines that have no rate of their own


@dataclass(frozen=True)
class CardPrice:
    units: list[float | None]  # per line: the creator's rate for one of it; None = not on the card
    total: float | None  # what the creator asks for all the lines; None = price unknown
    package: float | None = None  # the lines (or bundle) before her minimum
    itemised: float | None = None  # count x rate summed; None when a line has no rate
    adjustments: list[CardAdjustment] = field(default_factory=list)


def _text(value: Any) -> str:
    return str(getattr(value, "value", value) or "").upper()


def _rates(rows: Iterable[Any], today: date) -> dict[tuple[str, str], Decimal]:
    """{(platform, content_type): lowest active INR rate} as of ``today``."""
    out: dict[tuple[str, str], Decimal] = {}
    for row in rows:
        if getattr(row, "active", True) is False or row.rate_amount is None:
            continue
        if _text(getattr(row, "currency", None) or "INR") != "INR":
            continue
        starts, ends = getattr(row, "effective_from", None), getattr(row, "effective_to", None)
        if (starts is not None and starts > today) or (ends is not None and ends < today):
            continue
        key = (_text(row.platform), _text(row.content_type))
        amount = Decimal(row.rate_amount)
        if key not in out or amount < out[key]:
            out[key] = amount
    return out


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def card_price(
    lines: Sequence[tuple[str, int]],
    rates: Iterable[Any],
    bundles: Iterable[Any] = (),
    *,
    minimum: Any = None,
    today: date | None = None,
) -> CardPrice:
    """``lines``: (deliverable, count), e.g. ``("INSTAGRAM_REEL", 1)``. ``rates``: the creator's
    rate_card_items; ``bundles``: their active rate_card_bundles; ``minimum``: her
    ``min_rate_inr`` (None: no minimum)."""
    table = _rates(rates, today or date.today())
    keys = [rate_card_key(str(kind)) for kind, _ in lines]
    units = [float(table[k]) if k in table else None for k in keys]
    wanted = [Deliverable(platform, content_type, max(int(count or 1), 1))
              for (platform, content_type), (_, count) in zip(keys, lines, strict=True)]
    usable = [b for b in bundles
              if getattr(b, "active", True) is not False and b.price_inr is not None]
    offers = [(dict(_bundle_items(b.items)), Decimal(b.price_inr)) for b in usable]
    choice = package_choice(wanted, table, offers)
    floor = Decimal(str(minimum)) if minimum is not None else None
    total = effective_ask(choice.price, floor) if choice.price is not None else None

    adjustments: list[CardAdjustment] = []
    if choice.bundle is not None:
        bundle = usable[choice.bundle]
        price = Decimal(bundle.price_inr)
        if choice.itemised is not None:
            adjustments.append(CardAdjustment("BUNDLE", getattr(bundle, "name", None),
                                              float(price - choice.itemised)))
        else:  # some line has no rate of its own: the bundle prices them all
            priced = sum((Decimal(str(u)) * w.count for u, w in zip(units, wanted, strict=True)
                          if u is not None), Decimal(0))
            adjustments.append(CardAdjustment("BUNDLE", getattr(bundle, "name", None),
                                              float(price - priced),
                                              covers_lines=True))
    if total is not None and choice.price is not None and total > choice.price:
        adjustments.append(CardAdjustment("MINIMUM", None, float(total - choice.price)))
    return CardPrice(units=units, total=_float(total), package=_float(choice.price),
                     itemised=_float(choice.itemised), adjustments=adjustments)
