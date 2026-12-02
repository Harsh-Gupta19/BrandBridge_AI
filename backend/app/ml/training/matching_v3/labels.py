"""Matching v3 labels (spec v1.1 section 9): candidate pools, judge pair sets, and the judges' answers. Pure, seeded.

Candidate pool per campaign: the union of the top 10 of B0, CF1, CF2 and HY in both conditions (8 lists),
deduplicated; random eligible fill (seed 20261202) up to 20; cap 25: when the union is larger, the top 10 of B0 and
CF1 in the normal (warm) condition are kept first, then the other six lists in a seeded order, taken round-robin by
rank, until 25.

Check set: 100 pairs of the validation pools, stratified by B0 rank band (the warm B0 rank in the campaign's whole
eligible pool), as evenly as the bands allow, at most 3 pairs per campaign and 2 per creator; a band's shortfall goes
one pair at a time to the band with the most pairs left.

Judges answer in two passes (R04): `content` (reduced card) -> {pair_key, content_fit, reason}; `full` (full card)
-> {pair_key, brand_overall, creator_accept, reason}. Both are validated all or nothing and merged per pair into
{pair_key, content_fit, brand_overall, creator_accept, reason}.
"""

from __future__ import annotations

import hashlib
import random
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_v2.judge_sets import quotas

POOL_ARMS = ("B0", "CF1", "CF2", "HY")
CONDITIONS = ("warm", "cold")
TOP = 10
FILL_TO = 20
CAP = 25
FIRST = (("B0", "warm"), ("CF1", "warm"))
BANDS = ((1, 10), (11, 50), (51, 200), (201, None))
CHECK_SIZE = 100
MAX_PER_CAMPAIGN = 3
MAX_PER_CREATOR = 2
SCALE = (1, 2, 3, 4, 5)
REASON_MAX = 300
PASSES = {"content": ("content_fit",), "full": ("brand_overall", "creator_accept")}
MERGED_KEYS = ("pair_key", "content_fit", "brand_overall", "creator_accept", "reason")
_FORBIDDEN = re.compile(r"@\w|https?://|www\.|\S+@\S+\.\w+", re.IGNORECASE)


def rng(*parts: str) -> random.Random:
    return random.Random(hashlib.sha256("|".join(parts).encode()).hexdigest())


# ---- candidate pools -------------------------------------------------------------------------------------------------
def candidate_pool(lists: Mapping[tuple[str, str], Sequence[str]], eligible: Sequence[str], seed: str,
                   campaign: str) -> list[dict[str, Any]]:
    """[{creator_pid, sources}] for one campaign; `lists` = (arm, condition) -> ranked creators."""
    sources: dict[str, list[str]] = defaultdict(list)
    for arm in POOL_ARMS:
        for cond in CONDITIONS:
            for pid in lists[(arm, cond)][:TOP]:
                sources[pid].append(f"{arm}:{cond}")
    union = list(sources)
    if len(union) > CAP:
        chosen: list[str] = []
        for key in FIRST:
            chosen += [p for p in lists[key][:TOP] if p not in chosen]
        rest = [k for k in ((a, c) for a in POOL_ARMS for c in CONDITIONS) if k not in FIRST]
        rng(seed, campaign, "round-robin").shuffle(rest)
        for rank in range(TOP):
            for key in rest:
                tops = lists[key][:TOP]
                if rank < len(tops) and tops[rank] not in chosen and len(chosen) < CAP:
                    chosen.append(tops[rank])
        union = chosen
    elif len(union) < FILL_TO:
        others = sorted(p for p in eligible if p not in sources)
        rng(seed, campaign, "fill").shuffle(others)
        for pid in others[:FILL_TO - len(union)]:
            sources[pid].append("fill")
            union.append(pid)
    return [{"creator_pid": p, "sources": sources[p]} for p in union]


# ---- judge sets ------------------------------------------------------------------------------------------------------
def band(rank: int) -> str:
    for lo, hi in BANDS:
        if rank >= lo and (hi is None or rank <= hi):
            return f"{lo}-{hi}" if hi else f"{lo}+"
    raise ValueError(f"rank {rank}")


def check_set(pairs: Sequence[Mapping[str, Any]], seed: str, size: int = CHECK_SIZE) -> list[dict[str, Any]]:
    """`pairs`: validation pool pairs {campaign_id, creator_pid, b0_rank}. Seeded, stratified by B0 rank band."""
    by_band: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for p in sorted(pairs, key=lambda p: (p["campaign_id"], p["creator_pid"])):
        by_band[band(int(p["b0_rank"]))].append(p)
    for name, rows in by_band.items():
        rng(seed, name).shuffle(rows)
    want = quotas({b: len(v) for b, v in by_band.items()}, size)
    chosen: list[dict[str, Any]] = []
    per_campaign: Counter = Counter()
    per_creator: Counter = Counter()
    used: set[tuple[str, str]] = set()

    def take(name: str, limit: int) -> int:
        taken = 0
        for p in by_band[name]:
            if taken == limit:
                break
            if ((p["campaign_id"], p["creator_pid"]) in used or per_campaign[p["campaign_id"]] >= MAX_PER_CAMPAIGN
                    or per_creator[p["creator_pid"]] >= MAX_PER_CREATOR):
                continue
            chosen.append({**p, "band": name})
            used.add((p["campaign_id"], p["creator_pid"]))
            per_campaign[p["campaign_id"]] += 1
            per_creator[p["creator_pid"]] += 1
            taken += 1
        return taken

    for name in sorted(want):
        take(name, want[name])
    # a shortfall (the caps) goes one at a time to the band with the most pairs left
    while len(chosen) < size:
        left = {b: len(v) - sum(1 for x in chosen if x["band"] == b) for b, v in by_band.items()}
        for name in sorted(left, key=lambda b: (-left[b], b)):
            if take(name, 1):
                break
        else:
            break
    if len(chosen) != size:
        raise ValueError(f"check set has {len(chosen)} pairs, wanted {size}")
    return chosen


def outside_pairs(pools: Mapping[str, Sequence[tuple[str, int]]], seed: str, n: int) -> list[dict[str, Any]]:
    """n pairs from n different campaigns (pools: campaign -> [(creator, B0 rank)]), one each, cycling the B0 rank
    bands so the set spans good and poor pairs; for judge development and worked examples."""
    campaigns = sorted(pools)
    rng(seed, "campaigns").shuffle(campaigns)
    out, used = [], set()
    for i, cid in enumerate(campaigns):
        if len(out) == n:
            break
        lo, hi = BANDS[i % len(BANDS)]
        options = sorted(p for p, r in pools[cid] if r >= lo and (hi is None or r <= hi) and p not in used)
        if not options:
            continue
        pid = rng(seed, cid).choice(options)
        used.add(pid)
        out.append({"campaign_id": cid, "creator_pid": pid, "band": band(dict(pools[cid])[pid])})
    if len(out) != n:
        raise ValueError(f"only {len(out)} outside pairs, wanted {n}")
    return out


# ---- judge answers ---------------------------------------------------------------------------------------------------
def answer_problems(items: Any, pass_name: str, keys: set[str]) -> list[str]:
    """Every reason a pass answer is refused (empty: accepted): exactly the batch's keys, each once, valid values."""
    if pass_name not in PASSES:
        return [f"unknown pass {pass_name!r}"]
    if not isinstance(items, list) or not items:
        return ["the answer must be a non-empty JSON list"]
    wanted = {"pair_key", *PASSES[pass_name], "reason"}
    errors, seen = [], Counter()
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            errors.append(f"item {i}: not an object")
            continue
        key = it.get("pair_key")
        where = str(key or f"item {i}")
        seen[key] += 1
        if set(it) != wanted:
            errors.append(f"{where}: keys must be exactly {sorted(wanted)}")
        if key not in keys:
            errors.append(f"{where}: not a key of this batch")
        for name in PASSES[pass_name]:
            v = it.get(name)
            if not (isinstance(v, int) and not isinstance(v, bool) and v in SCALE):
                errors.append(f"{where}: {name} must be an integer 1-5")
        reason = it.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"{where}: reason missing")
        elif len(reason) > REASON_MAX:
            errors.append(f"{where}: reason longer than {REASON_MAX} characters")
        elif _FORBIDDEN.search(reason):
            errors.append(f"{where}: reason contains a handle, URL or email")
    errors += [f"{k}: appears {n} times" for k, n in seen.items() if n > 1]
    missing = sorted(keys - set(seen))
    if missing:
        errors.append(f"{len(missing)} keys missing (first: {missing[:5]})")
    return errors


def merge(content: Sequence[Mapping[str, Any]], full: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One {pair_key, content_fit, brand_overall, creator_accept, reason} per pair (both passes validated first)."""
    by_key = {it["pair_key"]: it for it in full}
    if set(by_key) != {it["pair_key"] for it in content}:
        raise ValueError("the two passes cover different pairs")
    return [{"pair_key": c["pair_key"], "content_fit": c["content_fit"],
             "brand_overall": by_key[c["pair_key"]]["brand_overall"],
             "creator_accept": by_key[c["pair_key"]]["creator_accept"],
             "reason": f"Content: {c['reason'].strip()} | Overall: {by_key[c['pair_key']]['reason'].strip()}"}
            for c in sorted(content, key=lambda x: x["pair_key"])]


def parse_answer(raw: str) -> Any:
    """The JSON list in an answer (a code fence or text around the list is ignored)."""
    import json

    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end < start:
        raise ValueError("no JSON list found")
    return json.loads(raw[start:end + 1])
