"""The judge's pair sets from the v1 usable train pairs (plan spec section 8). Pure and seeded.

- Check set: 100 pairs, stratified by source (v4 / v5 train labels) x v1 rating level (mutual = the lower of the two
  side ratings, 0-3), as evenly as the strata allow (a stratum's shortfall goes to the largest remaining strata);
  at most 2 pairs per campaign and per creator.
- Judge development: 30 pairs and the prompt's 6 worked examples, drawn from pairs whose campaign and creator are
  both outside the check set (and outside each other's set).
"""

from __future__ import annotations

import hashlib
import math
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


# ---- P3-B step 2 (N11): validation pool pairs and the labelling queue -----------------------------------------------
POOL_PLAN = (("top", 2), ("middle", 2), ("bottom", 1))


def terciles(rows: Sequence[Mapping[str, Any]], score: str = "b0") -> dict[str, list[Mapping[str, Any]]]:
    """A campaign's pool split into score terciles by rank (ties by creator), highest first."""
    ranked = sorted(rows, key=lambda r: (-float(r[score]), str(r["creator_pid"])))
    n = len(ranked)
    a, b = math.ceil(n / 3), math.ceil(2 * n / 3)
    return {"top": ranked[:a], "middle": ranked[a:b], "bottom": ranked[b:]}


def pool_draw(pool: Mapping[str, Sequence[Mapping[str, Any]]], seed: str) -> list[Mapping[str, Any]]:
    """5 pool pairs per campaign (2 top, 2 middle, 1 bottom B0 tercile), seeded; all of them when fewer than 5."""
    out: list[Mapping[str, Any]] = []
    for campaign in sorted(pool):
        rows = list(pool[campaign])
        if len(rows) <= 5:
            out += sorted(rows, key=lambda r: str(r["creator_pid"]))
            continue
        parts = terciles(rows)
        for name, n in POOL_PLAN:
            group = sorted(parts[name], key=lambda r: str(r["creator_pid"]))
            out += _rng(seed, campaign, name).sample(group, min(n, len(group)))
    return out


def label_queue(card_ids: Sequence[str], seed: str, repeat_share: float, batch: int) -> tuple[list[list[str]],
                                                                                            dict[str, str]]:
    """(batches, {repeat id: original id}): originals in a seeded order cut into batches; ~repeat_share of them
    re-rated under a new id, each placed in a later batch than its original."""
    order = sorted(card_ids)
    _rng(seed, "order").shuffle(order)
    batches = [order[i:i + batch] for i in range(0, len(order), batch)]
    n_rep = math.ceil(len(order) * repeat_share)
    chosen = sorted(_rng(seed, "repeats").sample(order, n_rep))
    where = {cid: b for b, ids in enumerate(batches) for cid in ids}
    repeats = {}
    rng = _rng(seed, "place")
    for n, orig in enumerate(chosen, 1):
        rid = f"R{n:04d}"
        repeats[rid] = orig
        later = [b for b in range(len(batches)) if b > where[orig]]
        if not later:  # an original in the last batch: its repeat goes into a new final batch
            batches.append([])
            later = [len(batches) - 1]
        batches[rng.choice(later)].append(rid)
    for b in batches:
        _rng(seed, "within", str(len(b)), b[0] if b else "").shuffle(b)
    return [b for b in batches if b], repeats


# ---- P8 test draw (N02, fixed in the selection record N17) ------------------------------------------------------------
def test_draw(gold: Sequence[str], labelled: Sequence[tuple[str, str]], vertical_of: Mapping[str, str], seed: str,
              extra: int = 10, per_campaign: int = 10) -> tuple[list[str], list[tuple[str, str]]]:
    """(campaigns, pairs): every gold test campaign + `extra` more from the other labelled test campaigns,
    stratified by vertical (equal shares capped by availability); `per_campaign` pairs each from its labelled pairs
    (all when fewer). Keys only; seeded."""
    by_campaign: dict[str, list[str]] = defaultdict(list)
    for c, k in sorted(set(labelled)):
        by_campaign[c].append(k)
    gold_set = [c for c in sorted(set(gold)) if c in by_campaign]
    if len(gold_set) != len(set(gold)):
        raise ValueError("a gold test campaign has no labelled pairs")
    rest: dict[str, list[str]] = defaultdict(list)
    for c in sorted(by_campaign):
        if c not in gold_set:
            rest[vertical_of.get(c) or "unknown"].append(c)
    want = quotas({v: len(cs) for v, cs in rest.items()}, extra)
    chosen = list(gold_set)
    for v in sorted(want):
        chosen += _rng(seed, "campaigns", v).sample(rest[v], want[v])
    pairs = []
    for c in sorted(chosen):
        creators = by_campaign[c]
        take = creators if len(creators) <= per_campaign else _rng(seed, "pairs", c).sample(creators, per_campaign)
        pairs += [(c, k) for k in sorted(take)]
    return sorted(chosen), pairs
