"""Matching v3 eligibility (spec section 5, v1.1). Pure.

The 13 production rules run through v1's cache builder (R4 on the M36 mapping, the D1 fix); this module adds the
experiment's budget filter and the pool counts. Budget filter: drop the creator if her floor (min_rate_inr) is above
the offer (the campaign's max_rate_inr, else budget_max), with no stretch; a missing floor (or no offer) passes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

POOL_STATUSES = ("ELIGIBLE", "REVIEW")


def offer(max_rate_inr: float | None, budget_max: float | None) -> float | None:
    """The campaign's offer per creator: max_rate_inr, else budget_max."""
    for value in (max_rate_inr, budget_max):
        if value is not None and float(value) > 0:
            return float(value)
    return None


def budget_pass(floor: float | None, offered: float | None) -> bool:
    """False only when both are known and the floor is above the offer."""
    return floor is None or offered is None or float(floor) <= offered


def pool_counts(statuses: Sequence[tuple[str, str, str]], floors: Mapping[str, float | None],
                offers: Mapping[str, float | None]) -> dict[str, dict[str, int]]:
    """Per campaign: pairs, eligible by the 13 rules, and eligible after the budget filter.
    `statuses`: (campaign, creator, status)."""
    out: dict[str, dict[str, int]] = {}
    for campaign, creator, status in statuses:
        c = out.setdefault(campaign, {"pairs": 0, "rules_eligible": 0, "eligible": 0})
        c["pairs"] += 1
        if status in POOL_STATUSES:
            c["rules_eligible"] += 1
            if budget_pass(floors.get(creator), offers.get(campaign)):
                c["eligible"] += 1
    return out


def summary(counts: Mapping[str, Mapping[str, int]], threshold: int) -> dict[str, Any]:
    values = sorted(c["eligible"] for c in counts.values())
    n = len(values)
    return {"campaigns": n, "min": values[0] if n else None, "median": values[n // 2] if n else None,
            "max": values[-1] if n else None, f"under_{threshold}": sum(v < threshold for v in values),
            "rules_only_median": sorted(c["rules_eligible"] for c in counts.values())[n // 2] if n else None}
