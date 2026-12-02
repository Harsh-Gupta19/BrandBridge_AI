"""A stored match's price, re-read from today's rate card (decision of 1 Dec 2026).

A match row keeps ``components.price`` (her ask and its band against the campaign's cap) as it was
when the pair was scored. Rates, bundles and her minimum change after that, and rows stored before
the card-price rule (one of each content type, ``card_price``) still hold the cheapest single
rate. So every reader that shows or uses the ask (E01, E02, E04, B11, B12, the E05 shortlist
check, the match explanation and the AI draft) replaces it with this one, computed on read:

- the campaign's deliverables at her card (``card_price``: rates, a covering bundle, her minimum),
- classified against the cap exactly as the matcher does (``budget_policy.classify_price``).

Deterministic and read-only: nothing is written back; the stored row is refreshed by the next run.
A campaign without deliverables or content types keeps its stored price (the matcher then uses
the cheapest rate on the campaign's platforms, which this module does not repeat).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.content_types import current_content_type
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.schemas.discovery import ReviewReason
from app.services.budget_policy import BudgetInputError, PriceBand, classify_price
from app.services.card_price import CardPrice, card_price
from app.services.eligibility_v4 import budget_texts

BUDGET_RULE = "BUDGET"
# Bands R5 has something to say about; within the budget (or with no cap) there is no flag.
FLAGGED_BANDS = (PriceBand.ABOVE_BUDGET.value, PriceBand.OVER_LIMIT.value,
                 PriceBand.PRICE_UNKNOWN.value)


def deliverable_lines(requirements: Any) -> list[tuple[str, int]]:
    """(deliverable, count): the confirmed deliverables, else each content type once. The same
    lines the matcher prices (``eligibility_v4.required_deliverables``)."""
    if requirements is None:
        return []
    if requirements.deliverables:
        return [(current_content_type(line.get("content_type")),
                 int(line.get("count") or line.get("quantity") or 1))
                for line in requirements.deliverables]
    seen: list[str] = []
    for value in requirements.content_types or []:
        try:
            name = current_content_type(value)
        except ValueError:
            continue
        if name not in seen:
            seen.append(name)
    return [(name, 1) for name in seen]


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def price_component(card: CardPrice, requirements: Any) -> dict[str, Any]:
    """``components.price`` for a pair, from her card for the campaign and its cap."""
    cap = requirements.max_rate_inr if requirements is not None else None
    strict = bool(getattr(requirements, "strict_budget", False)) if requirements else False
    # card.total already has her minimum applied (effective_ask), as the matcher's ask has.
    ask = Decimal(str(card.total)) if card.total is not None else None
    try:
        check = classify_price(ask, None, cap, strict=strict)
    except BudgetInputError:  # a cap that is not a positive amount reads as no cap
        check = classify_price(ask, None, None, strict=strict)
    return {"band": check.band.value, "ask": _float(check.ask), "budget": _float(check.budget),
            "limit": _float(check.limit), "overrun_inr": _float(check.overrun_inr),
            "overrun_pct": _float(check.overrun_pct), "strict": check.strict}


class LivePrices:
    """Loads what pricing needs for many pairs at once (a fixed number of queries) and prices
    them. One instance per request; it caches what it read."""

    def __init__(self, db: Session, *, today: date | None = None) -> None:
        self._campaigns = CampaignRepository(db)
        self._creators = CreatorRepository(db)
        self._matches = MatchRepository(db)
        self._today = today
        self._requirements: dict[UUID, Any] = {}
        self._rates: dict[UUID, list[Any]] = {}
        self._bundles: dict[UUID, list[Any]] = {}
        self._minimums: dict[UUID, Any] = {}
        self._loaded_creators: set[UUID] = set()
        self._loaded_campaigns: set[UUID] = set()

    def _load(self, campaign_ids: Iterable[UUID], creator_ids: Iterable[UUID]) -> None:
        campaigns = [c for c in dict.fromkeys(campaign_ids) if c not in self._loaded_campaigns]
        if campaigns:
            self._requirements.update(self._campaigns.requirements_for(campaigns))
            self._loaded_campaigns.update(campaigns)
        creators = [c for c in dict.fromkeys(creator_ids) if c not in self._loaded_creators]
        if creators:
            self._rates.update(self._creators.active_rates_for(creators))
            self._bundles.update(self._matches.active_bundles_for(creators))
            for creator_id, prefs in self._creators.preferences_for(creators).items():
                self._minimums[creator_id] = prefs.min_rate_inr
            self._loaded_creators.update(creators)

    def requirements(self, campaign_id: UUID) -> Any:
        self._load([campaign_id], [])
        return self._requirements.get(campaign_id)

    def card(self, campaign_id: UUID, creator_id: UUID,
             lines: list[tuple[str, int]] | None = None) -> CardPrice:
        """Her card for the campaign's deliverables (or for ``lines``)."""
        self._load([campaign_id], [creator_id])
        wanted = deliverable_lines(self._requirements.get(campaign_id)) if lines is None else lines
        return card_price(wanted, self._rates.get(creator_id, []),
                          self._bundles.get(creator_id, []),
                          minimum=self._minimums.get(creator_id), today=self._today)

    def prices(self, pairs: Iterable[tuple[UUID, UUID]]) -> dict[tuple[UUID, UUID], dict]:
        """{(campaign_id, creator_id): components.price} for the pairs that can be priced from the
        campaign's terms; a pair whose campaign names no deliverable is left out (keep stored)."""
        pairs = list(dict.fromkeys(pairs))
        self._load([c for c, _ in pairs], [k for _, k in pairs])
        out = {}
        for campaign_id, creator_id in pairs:
            requirements = self._requirements.get(campaign_id)
            if not deliverable_lines(requirements):
                continue
            out[(campaign_id, creator_id)] = price_component(
                self.card(campaign_id, creator_id), requirements)
        return out


def with_live_budget_reason(reasons: Sequence[Any], fresh: Mapping[str, Any] | None
                             ) -> list[Any]:
    """A pair's REVIEW reasons with the BUDGET one (R5) following the re-read price: the stored
    flag ("ask ₹41,000 ... above budget") is dropped and, when today's band still needs a word
    (above the budget, over the limit, price unknown), R5's own text is rebuilt from it. Without
    a re-read price the reasons are kept as they are."""
    if fresh is None:
        return list(reasons)
    kept = [r for r in reasons if getattr(r, "rule", None) != BUDGET_RULE]
    band = fresh.get("band")
    if band not in FLAGGED_BANDS or fresh.get("budget") is None:
        return kept
    reason, snapshot = budget_texts(band, fresh.get("ask"), fresh.get("budget"),
                                    fresh.get("limit"), fresh.get("overrun_inr"),
                                    fresh.get("overrun_pct"), bool(fresh.get("strict")))
    return [*kept, ReviewReason(rule=BUDGET_RULE, detail=f"{reason}: {snapshot}")]


def with_live_price(components: Mapping[str, Any] | None, fresh: Mapping[str, Any] | None
                    ) -> dict[str, Any]:
    """A copy of a row's components with ``price`` replaced by ``fresh`` (when there is one)."""
    components = components or {}
    out = dict(components)
    if fresh is not None:
        out["price"] = {**(components.get("price") or {}), **fresh}
    return out
