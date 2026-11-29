"""The creator's price for a set of deliverables, read from their own rate card.

One rule for every screen that shows "their card" / "your card": E05 invite (pre-filled offer),
C01 apply, C02 / E06 proposal detail and the LangGraph draft invitation. The matcher prices the
same way (``eligibility_v4.package_for``, through ``budget_policy.package_price``).

- Each deliverable (e.g. ``INSTAGRAM_REEL`` x 2) is priced at the creator's cheapest ACTIVE INR
  rate for that platform and content type (``rate_card_key``), times its count.
- An active rate-card bundle that covers the whole package and costs less is used instead
  (bundles are on the creator's profile too).
- A deliverable with no rate makes the total unknown (None): never a partial sum.

Pure: no database access; the caller passes the rows it read.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.content_types import rate_card_key
from app.services.budget_policy import Deliverable, package_price
from app.services.eligibility_v4 import _bundle_items


@dataclass(frozen=True)
class CardPrice:
    units: list[float | None]  # per line: the creator's rate for one of it; None = not on the card
    total: float | None  # what the creator asks for all the lines; None = price unknown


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


def card_price(
    lines: Sequence[tuple[str, int]],
    rates: Iterable[Any],
    bundles: Iterable[Any] = (),
    *,
    today: date | None = None,
) -> CardPrice:
    """``lines``: (deliverable, count), e.g. ``("INSTAGRAM_REEL", 1)``. ``rates``: the creator's
    rate_card_items; ``bundles``: their active rate_card_bundles."""
    table = _rates(rates, today or date.today())
    keys = [rate_card_key(str(kind)) for kind, _ in lines]
    units = [float(table[k]) if k in table else None for k in keys]
    wanted = [Deliverable(platform, content_type, max(int(count or 1), 1))
              for (platform, content_type), (_, count) in zip(keys, lines, strict=True)]
    offers = [(dict(_bundle_items(b.items)), Decimal(b.price_inr))
              for b in bundles
              if getattr(b, "active", True) is not False and b.price_inr is not None]
    total = package_price(wanted, table, offers)
    return CardPrice(units=units, total=float(total) if total is not None else None)
