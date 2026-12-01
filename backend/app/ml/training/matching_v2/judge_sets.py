"""The judge's pair sets from the v1 usable train pairs (plan spec section 8). Pure and seeded.

- Check set: 100 pairs, stratified by source (v4 / v5 train labels) x v1 rating level (mutual = the lower of the two
  side ratings, 0-3), as evenly as the strata allow (a stratum's shortfall goes to the largest remaining strata);
  at most 2 pairs per campaign and per creator.
- Judge development: 30 pairs and the prompt's 6 worked examples, drawn from pairs whose campaign and creator are
  both outside the check set (and outside each other's set).
"""

from __future__ import annotations

import hashlib
import random
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

SOURCES = ("pairs-v4-ai-train", "pairs-v5-ai-train")
LEVELS = (0, 1, 2, 3)


def _rng(*parts: str) -> random.Random:
    return random.Random(hashlib.sha256("|".join(parts).encode()).hexdigest())


def level(row: Mapping[str, Any]) -> int:
    return min(int(row["brand_rating"]), int(row["creator_rating"]))


def stratum(row: Mapping[str, Any]) -> tuple[str, int]:
    return row["label_source"], level(row)


def quotas(available: Mapping[Any, int], total: int) -> dict[Any, int]:
    """Equal shares capped by availability; leftovers go one at a time to the strata with the most left."""
    keys = sorted(available)
    out = {k: 0 for k in keys}
    left = total
    while left > 0:
        open_ = [k for k in keys if out[k] < available[k]]
        if not open_:
            raise ValueError("not enough pairs")
        share = max(1, left // len(open_))
        for k in sorted(open_, key=lambda k: (-(available[k] - out[k]), str(k))):
            take = min(share, available[k] - out[k], left)
            out[k] += take
            left -= take
            if left == 0:
                break
    return out


def _take(rows: Sequence[Mapping[str, Any]], n: int, rng: random.Random, per_campaign: Counter, per_creator: Counter,
          cap: int) -> list[Mapping[str, Any]]:
    pool = sorted(rows, key=lambda r: (r["campaign_id"], r["creator_id"]))
    rng.shuffle(pool)
    chosen = []
    for r in pool:
        if len(chosen) == n:
            break
        if per_campaign[r["campaign_id"]] >= cap or per_creator[r["creator_id"]] >= cap:
            continue
        chosen.append(r)
        per_campaign[r["campaign_id"]] += 1
        per_creator[r["creator_id"]] += 1
    if len(chosen) < n:
        raise ValueError("the per-campaign / per-creator cap leaves too few pairs")
    return chosen


def check_set(rows: Sequence[Mapping[str, Any]], seed: str, size: int = 100, cap: int = 2) -> list[Mapping[str, Any]]:
    """The seeded, stratified check set."""
    by: dict[tuple[str, int], list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        by[stratum(r)].append(r)
    want = quotas({k: len(v) for k, v in by.items()}, size)
    per_campaign, per_creator = Counter(), Counter()
    out: list[Mapping[str, Any]] = []
    for key in sorted(want, key=lambda k: (len(by[k]), k)):  # smallest strata first, so the cap bites the large ones
        out += _take(by[key], want[key], _rng(seed, "check", key[0], str(key[1])), per_campaign, per_creator, cap)
    return out


def outside(rows: Sequence[Mapping[str, Any]], used: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Rows whose campaign and creator both differ from every used pair's."""
    campaigns = {r["campaign_id"] for r in used}
    creators = {r["creator_id"] for r in used}
    return [r for r in rows if r["campaign_id"] not in campaigns and r["creator_id"] not in creators]


def dev_and_examples(rows: Sequence[Mapping[str, Any]], check: Sequence[Mapping[str, Any]], seed: str,
                     dev_size: int = 30, examples: int = 6) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """(dev pairs, example pairs): examples spread over the rating levels (2, 1, 1, 2 for levels 0-3 where
    possible), then dev pairs from what is left, both outside the check set and each other."""
    rest = outside(rows, check)
    by_level: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rest:
        by_level[level(r)].append(r)
    plan = {0: 2, 1: 1, 2: 2, 3: 1}
    ex: list[Mapping[str, Any]] = []
    pc, pk = Counter(), Counter()
    for lv in LEVELS:
        if by_level[lv]:
            ex += _take(by_level[lv], min(plan[lv], len(by_level[lv])), _rng(seed, "examples", str(lv)), pc, pk, 1)
    if len(ex) != examples:
        raise ValueError("could not draw the worked examples")
    rest = outside(rest, ex)
    dev = _take(rest, dev_size, _rng(seed, "dev"), Counter(), Counter(), 1)
    return dev, ex


def strata_table(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return {f"{s.removeprefix('pairs-').removesuffix('-ai-train')}/level{lv}": n
            for (s, lv), n in sorted(Counter(stratum(r) for r in rows).items())}
