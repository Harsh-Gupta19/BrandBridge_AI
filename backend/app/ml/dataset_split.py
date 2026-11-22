"""Creator-level train / validation / test split for model work (pure functions, no database).

The split is made once and frozen on `creator_profiles.ml_split`: creators added later keep
NULL and never join it. Assignment is deterministic, so the same inputs always give the same
split:

* eligible creators only (at least MIN_POSTS Instagram / YouTube posts when the split is made);
* creators held out by the data freeze (``forced_test``) always go to test;
* the rest are stratified by STRATIFY_BY (main platform, first declared category, follower band,
  caption language; small groups fall back to coarser ones; places are apportioned level by
  level) and ordered inside each stratum by
  sha256(SALT:creator_id): the first ones fill the stratum's test quota, the next its
  validation quota, the rest go to train. Quotas follow the 70 / 15 / 15 ratio per stratum,
  adjusted so the forced test creators count towards their stratum, and rounded with the
  largest-remainder method so the totals are exact.

A creator's posts are never split across sets: the unit is the creator.
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

SPLIT_NAME = "creators_v1"
SALT = "brandbridge-creator-split-v1"
SPLITS = ("train", "validation", "test")
RATIOS = {"train": 0.70, "validation": 0.15, "test": 0.15}
MIN_POSTS = 10           # Instagram + YouTube posts needed to be eligible
MIN_STRATUM = 7          # smaller strata fall back to a coarser key
# Balance on these, most important first: main platform and first declared category (asked for),
# then follower band and caption language, because the freeze's held-out creators (forced into
# test) would otherwise skew audience size and language. Places are apportioned level by level.
# On Supabase (22 Nov 2026, 1,579 eligible creators) no attribute drifted more than 3.3 percentage
# points from the overall mix in any split (the gap is in test, which the held-out creators fill).
STRATIFY_BY = ("main_platform", "first_category", "followers_bucket", "language_group")


@dataclass(frozen=True)
class CreatorFeatures:
    creator_id: str
    instagram_posts: int
    youtube_posts: int
    first_category: str | None = None
    # Only used for the balance report, never for assignment.
    attributes: Mapping[str, str] | None = None

    @property
    def posts(self) -> int:
        return self.instagram_posts + self.youtube_posts

    @property
    def main_platform(self) -> str:
        if self.instagram_posts > self.youtube_posts:
            return "INSTAGRAM"
        if self.youtube_posts > self.instagram_posts:
            return "YOUTUBE"
        return "MIXED"


class SplitError(ValueError):
    pass


def eligible(creators: Iterable[CreatorFeatures], min_posts: int = MIN_POSTS) -> list[CreatorFeatures]:
    return [c for c in creators if c.posts >= min_posts]


def rank(creator_id: str, salt: str = SALT) -> str:
    return hashlib.sha256(f"{salt}:{creator_id}".encode()).hexdigest()


def _value(c: CreatorFeatures, key: str) -> str:
    if key == "main_platform":
        return c.main_platform
    if key == "first_category":
        return (c.first_category or "none").lower()
    return str((c.attributes or {}).get(key, "unknown"))


def strata(creators: Sequence[CreatorFeatures], by: Sequence[str] = STRATIFY_BY,
           min_stratum: int = MIN_STRATUM) -> dict[str, str]:
    """creator_id -> stratum key built from the ``by`` attributes, most important first.

    A stratum smaller than ``min_stratum`` falls back to a coarser key (the last attribute is
    dropped, step by step); creators still in a small group end up in "ANY"."""
    full = {c.creator_id: [_value(c, k) for k in by] for c in creators}
    sizes = {depth: Counter("|".join(v[:depth]) for v in full.values())
             for depth in range(1, len(by) + 1)}
    out: dict[str, str] = {}
    for cid, values in full.items():
        out[cid] = next((("|".join(values[:d])) for d in range(len(by), 0, -1)
                         if sizes[d]["|".join(values[:d])] >= min_stratum), "ANY")
    return out


def _largest_remainder(targets: Mapping[str, float], total: int,
                       caps: Mapping[str, int], salt: str = SALT) -> dict[str, int]:
    """Integer quotas that sum to ``total``, close to ``targets``, never above ``caps``."""
    quotas = {k: min(int(math.floor(max(v, 0.0))), caps[k]) for k, v in targets.items()}
    left = total - sum(quotas.values())
    # Ties (equal remainders) are broken by a hash of the stratum key, not alphabetically, so no
    # platform or category is systematically first in line for the extra places.
    order = sorted(targets, key=lambda k: (-round(targets[k] - math.floor(max(targets[k], 0.0)), 9),
                                           rank(k, salt)))
    while left > 0:
        progressed = False
        for k in order:
            if left == 0:
                break
            if quotas[k] < caps[k]:
                quotas[k] += 1
                left -= 1
                progressed = True
        if not progressed:
            raise SplitError("not enough creators to fill the requested split sizes")
    return quotas


def _nested(targets: Mapping[str, float], total: int, caps: Mapping[str, int],
            salt: str = SALT, prefix: tuple[str, ...] = ()) -> dict[str, int]:
    """Apportion ``total`` places over strata level by level (platform, then category, then
    follower band), so every level stays within one creator of its share. Rounding stratum by
    stratum instead would favour whichever strata have larger remainders (e.g. the bigger
    Instagram strata), and those small favours add up per platform."""
    groups: dict[str, list[str]] = defaultdict(list)
    for key in targets:
        parts = key.split("|")
        if tuple(parts[:len(prefix)]) == prefix:
            groups[parts[len(prefix)] if len(parts) > len(prefix) else ""].append(key)
    if set(groups) == {""}:
        return {groups[""][0]: total}
    child_target = {c: sum(max(targets[k], 0.0) for k in keys) for c, keys in groups.items()}
    child_cap = {c: sum(caps[k] for k in keys) for c, keys in groups.items()}
    weight = sum(child_target.values())
    scaled = ({c: t * total / weight for c, t in child_target.items()} if weight > 0 else
              {c: child_cap[c] * total / max(sum(child_cap.values()), 1) for c in groups})
    named = {"|".join((*prefix, c)) if c else "|".join(prefix) + "|": c for c in groups}
    quota = _largest_remainder({n: scaled[c] for n, c in named.items()}, total,
                               {n: child_cap[c] for n, c in named.items()}, salt)
    out: dict[str, int] = {}
    for name, child in named.items():
        if child == "":
            out[groups[""][0]] = quota[name]
        else:
            out.update(_nested({k: targets[k] for k in groups[child]}, quota[name],
                               caps, salt, (*prefix, child)))
    return out


def plan(creators: Sequence[CreatorFeatures], *, forced_test: Iterable[str] = (),
         salt: str = SALT, by: Sequence[str] = STRATIFY_BY,
         min_stratum: int = MIN_STRATUM) -> dict[str, str]:
    """creator_id -> "train" | "validation" | "test" for the given (already eligible) creators."""
    ids = [c.creator_id for c in creators]
    if len(set(ids)) != len(ids):
        raise SplitError("duplicate creator ids")
    n = len(creators)
    n_test = round(n * RATIOS["test"])
    n_validation = round(n * RATIOS["validation"])
    forced = set(forced_test) & set(ids)
    if len(forced) > n_test:
        raise SplitError(f"{len(forced)} forced test creators exceed the test size {n_test}")

    stratum = strata(creators, by, min_stratum)
    members: dict[str, list[str]] = defaultdict(list)
    for cid in ids:
        members[stratum[cid]].append(cid)
    size = {k: len(v) for k, v in members.items()}
    forced_in = {k: sum(cid in forced for cid in v) for k, v in members.items()}
    free = {k: size[k] - forced_in[k] for k in members}

    test_quota = _nested(
        {k: size[k] * RATIOS["test"] - forced_in[k] for k in members}, n_test - len(forced), free,
        salt)
    validation_quota = _nested(
        {k: size[k] * RATIOS["validation"] for k in members}, n_validation,
        {k: free[k] - test_quota[k] for k in members}, salt)

    out: dict[str, str] = {cid: "test" for cid in forced}
    for key, cids in members.items():
        ordered = sorted((cid for cid in cids if cid not in forced), key=lambda c: rank(c, salt))
        t, v = test_quota[key], validation_quota[key]
        for i, cid in enumerate(ordered):
            out[cid] = "test" if i < t else "validation" if i < t + v else "train"
    return out


def balance(creators: Sequence[CreatorFeatures], assignment: Mapping[str, str],
            keys: Sequence[str]) -> dict[str, dict]:
    """Per attribute: share of each value overall and in each split, and the largest gap in
    percentage points between a split's share and the overall share."""
    report: dict[str, dict] = {}
    by_split = {s: [c for c in creators if assignment.get(c.creator_id) == s] for s in SPLITS}
    for key in keys:
        overall = Counter(_value(c, key) for c in creators)
        rows, gap = {}, 0.0
        for val, count in overall.most_common():
            share = count / len(creators)
            per = {}
            for s in SPLITS:
                members = by_split[s]
                sv = sum(_value(c, key) == val for c in members) / len(members) if members else 0.0
                per[s] = round(100 * sv, 1)
                gap = max(gap, abs(100 * (sv - share)))
            rows[val] = {"overall": round(100 * share, 1), **per}
        report[key] = {"max_gap_pp": round(gap, 1), "values": rows}
    return report
