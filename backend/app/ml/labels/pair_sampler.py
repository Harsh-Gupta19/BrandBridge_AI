"""Which (campaign, creator) pairs to label: the pairs-v2 recipe, for train and validation campaigns.

Per campaign, 9 creators: 5 "fit" (pass every coarse rule), 1 "near_size" (two size bands above the
campaign tier), 1 "near_rate" (lowest rate between 1x and 3x the cap) and 2 "far" (category
mismatch or no account on the campaign's platforms). A short group is backfilled from the next most
plausible group (fit, near_rate, near_size, other, far). A creator is used in at most `max_use`
pairs per run. Deterministic: the order inside a group comes from sha256("pairs-v3", campaign_id).

This is the same rule that built pairs_set_v2 (the labelled test pairs), so train / validation
pairs have the same mix of easy and hard cases as the test pairs.
"""

from __future__ import annotations

import hashlib
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

BANDS = ["nano", "micro", "mid", "macro", "mega"]
TIER_IDX = {"nano": 0, "micro": 1, "mid": 2, "macro": 3}
RATE_KEYS = {
    "INSTAGRAM": {
        "REEL": "INSTAGRAM_REEL",
        "STORY": "INSTAGRAM_STORY",
        "POST": "INSTAGRAM_POST",
        "CAROUSEL": "INSTAGRAM_CAROUSEL",
    },
    "YOUTUBE": {
        "SHORT": "YOUTUBE_SHORT",
        "VIDEO": "YOUTUBE_VIDEO",
        "INTEGRATION": "YOUTUBE_INTEGRATION",
    },
}
QUOTA = {"fit": 5, "near_size": 1, "near_rate": 1, "far": 2}  # pairs-v2 recipe (9 per campaign)
# Train / validation sets for the AI labels (pairs-v4): 4 per campaign, half plausible like test
QUOTA_V4 = {"fit": 2, "near_rate": 1, "far": 1}
ORDER = ["fit", "near_rate", "near_size", "other", "far"]
SEED = "pairs-v3"


def rng_for(*parts: Any) -> random.Random:
    return random.Random(
        int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16], 16)
    )


def band(reach: float) -> str:
    return (
        "nano"
        if reach < 10_000
        else "micro"
        if reach < 100_000
        else "mid"
        if reach < 500_000
        else "macro"
        if reach < 1_000_000
        else "mega"
    )


@dataclass(frozen=True)
class PoolCreator:
    id: str
    reach: int
    snap: Mapping[str, Any]  # the creator half of a card (rubric_v2 shape)


def lowest_rate(snap: Mapping[str, Any], platforms: list[str], content_types: list[str]):
    keys = []
    for p in platforms or ["INSTAGRAM", "YOUTUBE"]:
        for ct in content_types or RATE_KEYS.get(p, {}).keys():
            k = RATE_KEYS.get(p, {}).get(ct)
            if k and k in snap["rates"]:
                keys.append(snap["rates"][k])
    if not keys:
        for p in platforms or ["INSTAGRAM", "YOUTUBE"]:
            keys += [v for k, v in snap["rates"].items() if k.startswith(p)]
    return min(keys) if keys else (snap.get("min_rate_inr") or None)


def classify(camp: Mapping[str, Any], cr: PoolCreator) -> tuple[str, list[str]]:
    """The group a creator falls in for this campaign, with the coarse rules it fails."""
    s = cr.snap
    plats = camp.get("platforms") or []
    has_plat = (not plats) or any(
        (p == "INSTAGRAM" and s.get("instagram")) or (p == "YOUTUBE" and s.get("youtube"))
        for p in plats
    )
    reach_on = (
        max(
            [(s.get("instagram") or {}).get("followers") or 0 for p in plats if p == "INSTAGRAM"]
            + [(s.get("youtube") or {}).get("subscribers") or 0 for p in plats if p == "YOUTUBE"]
            + [0]
        )
        if plats
        else cr.reach
    )
    wanted = camp.get("creator_categories") or []
    cats_ok = (not wanted) or bool(set(s.get("categories") or []) & set(wanted))
    langs = camp.get("languages") or []
    langs_ok = (not langs) or (not s.get("languages")) or bool(set(s["languages"]) & set(langs))
    minf_ok = reach_on >= (camp.get("min_followers") or 0)
    tier = camp.get("tier") or "micro"
    dist = BANDS.index(band(reach_on)) - TIER_IDX.get(tier, 1)
    size_ok = -1 <= dist <= 1
    rate = lowest_rate(s, plats, camp.get("content_types") or [])
    mr = camp.get("max_rate_inr")
    rate_ok = (not mr) or rate is None or rate <= mr
    rate_near = bool(mr) and rate is not None and mr < rate <= 3 * mr
    fails = [
        n
        for n, ok in (
            ("platform", has_plat),
            ("category", cats_ok),
            ("language", langs_ok),
            ("min_followers", minf_ok),
            ("size", size_ok),
            ("rate", rate_ok),
        )
        if not ok
    ]
    if not fails:
        return "fit", fails
    if fails == ["size"] and dist == 2:
        return "near_size", fails
    if fails == ["rate"] and rate_near:
        return "near_rate", fails
    if "platform" in fails or "category" in fails:
        return "far", fails
    return "other", fails


@dataclass
class Choice:
    campaign_id: str
    creator_id: str
    group: str
    fails: list[str]


@dataclass
class Sampler:
    max_use: int = 3
    per_campaign: int = 9
    quota: dict = field(default_factory=lambda: dict(QUOTA))
    use: Counter = field(default_factory=Counter)

    def choose(
        self,
        campaign_id: str,
        camp: Mapping[str, Any],
        pool: Iterable[PoolCreator],
        skip: Iterable[str] = (),
    ) -> list[Choice]:
        skip = set(skip)
        rng = rng_for(SEED, campaign_id)
        groups: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
        for cr in sorted(pool, key=lambda c: c.id):
            if cr.id in skip:
                continue
            g, fails = classify(camp, cr)
            groups[g].append((cr.id, fails))
        chosen: list[Choice] = []
        carry = max(0, self.per_campaign - sum(self.quota.values()))
        for g in ORDER:
            cands = [
                (k, f)
                for k, f in groups[g]
                if k not in {c.creator_id for c in chosen} and self.use[k] < self.max_use
            ]
            rng.shuffle(cands)
            cands.sort(key=lambda x: self.use[x[0]])  # spread creators across campaigns
            take = min(len(cands), self.quota.get(g, 0) + carry)
            for k, fails in cands[:take]:
                chosen.append(Choice(campaign_id, k, g, fails))
                self.use[k] += 1
            carry = self.quota.get(g, 0) + carry - take
        return chosen
