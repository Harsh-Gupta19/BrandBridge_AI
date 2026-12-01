"""Matching v3 sample and split (spec section 4). Pure and seeded.

- Sample: every gold campaign, plus the rest drawn from the remaining campaigns stratified by declared category
  (the first declared category), proportional with at least one per category where possible (largest remainder).
- A campaign is replaced (and logged) if its eligible pool is under the minimum or it fails Gate 1; the replacement is
  the next campaign of the same stratum in seeded order (another stratum's next if that one is exhausted).
- Split: validation / test stratified by gold flag and by category (largest remainder per category within each flag).
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any


def rank(seed: str, *parts: str) -> str:
    return hashlib.sha256("|".join((seed, *parts)).encode()).hexdigest()


def largest_remainder(sizes: Mapping[str, int], total: int, at_least_one: bool = False) -> dict[str, int]:
    """Integer shares of `total` proportional to `sizes`, capped by size; >= 1 per non-empty stratum if possible."""
    keys = sorted(k for k, v in sizes.items() if v > 0)
    whole = sum(sizes[k] for k in keys)
    if not keys or total <= 0:
        return {k: 0 for k in sizes}
    out = {k: 0 for k in keys}
    if at_least_one and total >= len(keys):
        out = {k: 1 for k in keys}
    left = total - sum(out.values())
    quota = {k: total * sizes[k] / whole - out[k] for k in keys}
    for k in keys:
        add = min(max(0, math.floor(quota[k])), sizes[k] - out[k], left)
        out[k] += add
        left -= add
    for k in sorted(keys, key=lambda k: (-(quota[k] - math.floor(quota[k])), k)):
        if left == 0:
            break
        if out[k] < sizes[k]:
            out[k] += 1
            left -= 1
    while left > 0:  # caps left room elsewhere
        open_ = [k for k in keys if out[k] < sizes[k]]
        if not open_:
            raise ValueError("not enough campaigns")
        out[min(open_, key=lambda k: (out[k] / sizes[k], k))] += 1
        left -= 1
    return out


def draw(campaigns: Mapping[str, Mapping[str, Any]], seed: str, size: int,
         usable: Callable[[str], str | None]) -> tuple[list[str], list[dict[str, str]]]:
    """(sample, replacements). `campaigns`: id -> {category, gold}; `usable(id)` returns None when the campaign can be
    used, else the reason it is replaced."""
    log: list[dict[str, str]] = []
    chosen: list[str] = []
    for cid in sorted((c for c, v in campaigns.items() if v["gold"]), key=lambda c: rank(seed, "gold", c)):
        reason = usable(cid)
        if reason:
            log.append({"campaign": "gold", "reason": reason, "replaced_by": "non-gold draw"})
        else:
            chosen.append(cid)
    rest: dict[str, list[str]] = defaultdict(list)
    for cid, v in campaigns.items():
        if not v["gold"]:
            rest[v["category"]].append(cid)
    for cat in rest:
        rest[cat].sort(key=lambda c: rank(seed, "rest", c))
    want = largest_remainder({k: len(v) for k, v in rest.items()}, size - len(chosen), at_least_one=True)
    pending = 0
    for cat in sorted(want):
        need = want[cat]
        while need and rest[cat]:
            cid = rest[cat].pop(0)
            reason = usable(cid)
            if reason:
                log.append({"campaign": f"stratum {cat}", "reason": reason, "replaced_by": "next in stratum"})
                continue
            chosen.append(cid)
            need -= 1
        pending += need
    for cat in sorted(rest, key=lambda k: (-len(rest[k]), k)):  # strata ran out: take the next elsewhere
        while pending and rest[cat]:
            cid = rest[cat].pop(0)
            if not usable(cid):
                chosen.append(cid)
                pending -= 1
    if pending:
        raise ValueError("not enough usable campaigns")
    return sorted(chosen), log


def split(sample: Sequence[str], campaigns: Mapping[str, Mapping[str, Any]], seed: str,
          validation_by_flag: Mapping[bool, int]) -> dict[str, str]:
    """campaign -> 'validation' / 'test', stratified by gold flag and category."""
    out = {}
    for flag, n_val in validation_by_flag.items():
        group = [c for c in sample if campaigns[c]["gold"] == flag]
        by_cat: dict[str, list[str]] = defaultdict(list)
        for c in group:
            by_cat[campaigns[c]["category"]].append(c)
        want = largest_remainder({k: len(v) for k, v in by_cat.items()}, n_val)
        for cat, members in by_cat.items():
            ordered = sorted(members, key=lambda c: rank(seed, "split", c))
            for i, c in enumerate(ordered):
                out[c] = "validation" if i < want.get(cat, 0) else "test"
    return out
