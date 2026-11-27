"""The freeze split carried into the live database (pure functions).

The Docker freeze images v1 and v2 made one train / validation / test split, ``splits_v1.json``
(sha256 FREEZE_SPLITS_SHA256). Only the FILE is used; no freeze database is needed. It carries:

* brands → ``brand_profiles.ml_split`` (0018): 231 train, 51 validation, 44 test;
* campaigns → their brand's split (checked: a campaign whose brand disagrees blocks the import);
* creators → ``creator_profiles.ml_split`` (0016 column), revised to match v2: the v2 creators
  (1,475 pool + 173 held-out) are split 70 / 15 / 15 train / validation / test, every held-out
  creator in test, the pool stratified by size band (deterministic). Creators added after v2 get
  NULL. Held-out creators may appear only in test pairs.

* Brands created after the freeze are not in the file and stay NULL (inference and demo only).
* The file is checked before use: its SHA-256, no brand or campaign in two splits, and every
  campaign in its brand's split. A campaign whose brand in the database disagrees with the file
  blocks the import (it would leak a brand across splits).
* The human pair labels (pairs-v1-human, pairs-v2-human-adj, pairs-v2-rubric) all sit on test
  campaigns: they are the final test labels. Train and validation pairs are sampled by
  scripts/label_pairs_rubric.py plan and labelled by Claude Code (AI labels, pairs-v4-ai-*).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SPLIT_NAME = "splits_v1"
SPLITS = ("train", "validation", "test")
FREEZE_SPLITS_SHA256 = "6a159db8ec6a5e874665e6468297567c2faf42d1510023ff723c065999d444e8"
FREEZE_BRAND_COUNTS = {"train": 231, "validation": 51, "test": 44}
FREEZE_CAMPAIGN_COUNTS = {"train": 397, "validation": 87, "test": 164}


class FreezeSplitError(ValueError):
    pass


@dataclass(frozen=True)
class FreezeSplits:
    brand: dict[str, str]
    campaign: dict[str, str]
    sha256: str
    seed: Any = None
    rules_version: Any = None
    test_only_creators: frozenset[str] = field(default_factory=frozenset)
    pool_creators: frozenset[str] = field(default_factory=frozenset)

    def counts(self) -> dict[str, dict[str, int]]:
        return {
            "brands": dict(Counter(self.brand.values())),
            "campaigns": dict(Counter(self.campaign.values())),
        }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ids(doc: Mapping[str, Any], split: str, key: str) -> list[str]:
    part = doc.get(split)
    if not isinstance(part, Mapping) or not isinstance(part.get(key), list):
        raise FreezeSplitError(f"splits file has no {split}.{key} list")
    return [str(x) for x in part[key]]


def parse(doc: Mapping[str, Any], sha256: str) -> FreezeSplits:
    brand: dict[str, str] = {}
    campaign: dict[str, str] = {}
    for split in SPLITS:
        for bid in _ids(doc, split, "brand_ids"):
            if bid in brand:
                raise FreezeSplitError(f"brand {bid} is in {brand[bid]} and {split}")
            brand[bid] = split
        for cid in _ids(doc, split, "campaign_ids"):
            if cid in campaign:
                raise FreezeSplitError(f"campaign {cid} is in {campaign[cid]} and {split}")
            campaign[cid] = split
    # Creator roles: splits_v1.json nests them as creators.test_only / creators.pool, each a list
    # of ids or of {"id": ..., "reason": ...} objects. Older shapes are accepted too.
    test_only: set[str] = set()
    pool: set[str] = set()
    creators = doc.get("creators")
    if isinstance(creators, Mapping):
        test_only |= _creator_ids(creators.get("test_only"))
        pool |= _creator_ids(creators.get("pool"))
    roles = doc.get("creator_roles")
    if isinstance(roles, Mapping):
        test_only |= {str(c) for c, r in roles.items() if r == "test_only"}
        pool |= {str(c) for c, r in roles.items() if r == "pool"}
    for key in ("test_only_creator_ids", "test_only"):
        test_only |= _creator_ids(doc.get(key))
    if test_only & pool:
        raise FreezeSplitError(f"{len(test_only & pool)} creators are both test_only and pool")
    return FreezeSplits(
        brand,
        campaign,
        sha256,
        doc.get("seed"),
        doc.get("rules_version"),
        frozenset(test_only),
        frozenset(pool),
    )


def _creator_ids(items: Any) -> set[str]:
    if not isinstance(items, list):
        return set()
    out = set()
    for x in items:
        if isinstance(x, Mapping):
            cid = x.get("id") or x.get("creator_id")
            if cid:
                out.add(str(cid))
        elif x:
            out.add(str(x))
    return out


def load(path: str | Path, expected_sha256: str | None = FREEZE_SPLITS_SHA256) -> FreezeSplits:
    """Read splits_v1.json; refuse a file whose SHA-256 differs from the freeze's."""
    path = Path(path)
    actual = sha256_file(path)
    if expected_sha256 and actual != expected_sha256:
        raise FreezeSplitError(
            f"{path.name} sha256 {actual} is not the freeze's {expected_sha256}: wrong file"
        )
    return parse(json.loads(path.read_text(encoding="utf-8")), actual)


@dataclass
class SplitPlan:
    assignment: dict[str, str]  # brand_id -> split, brands present in the database
    missing_in_db: list[str]  # freeze brands not in this database
    not_in_freeze: list[str]  # database brands created after the freeze (stay NULL)
    campaign_mismatches: list[dict[str, str]]  # campaigns whose database brand has another split
    campaigns_checked: int

    @property
    def ok(self) -> bool:
        return not self.campaign_mismatches


def plan(
    freeze: FreezeSplits, db_brands: Iterable[str], db_campaign_brand: Mapping[str, str]
) -> SplitPlan:
    db = {str(b) for b in db_brands}
    assignment = {b: s for b, s in freeze.brand.items() if b in db}
    mismatches, checked = [], 0
    for cid, split in freeze.campaign.items():
        owner = db_campaign_brand.get(cid)
        if owner is None:
            continue
        checked += 1
        if freeze.brand.get(str(owner)) != split:
            mismatches.append(
                {
                    "campaign_id": cid,
                    "campaign_split": split,
                    "brand_id": str(owner),
                    "brand_split": freeze.brand.get(str(owner)) or "not in freeze",
                }
            )
    return SplitPlan(
        assignment=assignment,
        missing_in_db=sorted(set(freeze.brand) - db),
        not_in_freeze=sorted(db - set(freeze.brand)),
        campaign_mismatches=mismatches,
        campaigns_checked=checked,
    )


CREATOR_SHARES = {"train": 0.70, "validation": 0.15, "test": 0.15}
CREATOR_SEED = "splits_v1-creators-70-15-15"
BANDS = ("none", "nano", "micro", "mid", "macro", "mega")


def size_band(reach: int | None) -> str:
    r = reach or 0
    if r <= 0:
        return "none"
    return (
        "nano"
        if r < 10_000
        else "micro"
        if r < 100_000
        else "mid"
        if r < 500_000
        else "macro"
        if r < 1_000_000
        else "mega"
    )


def _h(cid: str) -> str:
    return hashlib.sha256(f"{CREATOR_SEED}|{cid}".encode()).hexdigest()


@dataclass
class CreatorSplitPlan:
    """creator_profiles.ml_split for every creator: v2 creators 70 / 15 / 15 (held-out -> test),
    creators not in v2 -> NULL."""

    target: dict[str, str | None]
    changes: dict[str, tuple[str | None, str | None]]  # creator_id -> (before, after)
    counts: dict[str, int]
    missing_in_db: int
    held_out_in_db: int
    pool_by_band: dict[str, dict[str, int]]


def creator_split(
    freeze: FreezeSplits,
    db_creator_split: Mapping[str, str | None],
    reach: Mapping[str, int] | None = None,
) -> CreatorSplitPlan:
    """70 / 15 / 15 over the v2 creators present in the database; every held-out (test_only)
    creator is test; the pool fills the rest, stratified by size band (deterministic hash order).
    Creators that are not in v2 get NULL."""
    reach = reach or {}
    v2 = freeze.test_only_creators | freeze.pool_creators
    present = sorted(c for c in v2 if c in db_creator_split)
    held = [c for c in present if c in freeze.test_only_creators]
    pool = [c for c in present if c not in freeze.test_only_creators]
    n = len(present)
    test = max(
        n - round(n * CREATOR_SHARES["train"]) - round(n * CREATOR_SHARES["validation"]), len(held)
    )
    rest = n - test
    train = round(
        rest * CREATOR_SHARES["train"] / (CREATOR_SHARES["train"] + CREATOR_SHARES["validation"])
    )
    quota = {"train": train, "validation": rest - train, "test": test - len(held)}
    target: dict[str, str | None] = {c: None for c in db_creator_split}
    for c in held:
        target[c] = "test"
    # systematic allocation over (band, hash) order keeps every size band near 70 / 15 / 15
    ordered = sorted(pool, key=lambda c: (BANDS.index(size_band(reach.get(c))), _h(c)))
    done = {s: 0 for s in SPLITS}
    total = max(len(ordered), 1)
    for i, c in enumerate(ordered, 1):
        split = max(SPLITS, key=lambda s: (quota[s] * i / total - done[s], -SPLITS.index(s)))
        if done[split] >= quota[split]:
            split = next(s for s in SPLITS if done[s] < quota[s])
        target[c] = split
        done[split] += 1
    pool_by_band: dict[str, dict[str, int]] = {}
    for c in pool:
        b = pool_by_band.setdefault(size_band(reach.get(c)), {s: 0 for s in SPLITS})
        b[target[c]] += 1
    changes = {
        c: (db_creator_split.get(c), t) for c, t in target.items() if db_creator_split.get(c) != t
    }
    counts = dict(Counter(t for t in target.values() if t))
    return CreatorSplitPlan(
        target,
        changes,
        {s: counts.get(s, 0) for s in SPLITS},
        len(v2) - n,
        len(held),
        pool_by_band,
    )


def creator_report(freeze: FreezeSplits, p: CreatorSplitPlan) -> dict[str, Any]:
    moves = Counter(f"{b or 'none'}->{a or 'none'}" for b, a in p.changes.values())
    held_ok = all(p.target.get(c) == "test" for c in freeze.test_only_creators if c in p.target)
    return {
        "rule": "v2 creators 70 / 15 / 15, every held-out creator in test, others NULL",
        "v2_creators_in_file": len(freeze.test_only_creators | freeze.pool_creators),
        "test_only_creators_in_file": len(freeze.test_only_creators),
        "v2_creators_missing_in_db": p.missing_in_db,
        "held_out_in_db": p.held_out_in_db,
        "all_held_out_in_test": held_ok,
        "counts": p.counts,
        "shares": {s: round(v / max(sum(p.counts.values()), 1), 3) for s, v in p.counts.items()},
        "pool_by_size_band": p.pool_by_band,
        "rows_to_change": len(p.changes),
        "changes_by_move": dict(sorted(moves.items())),
        "non_v2_creators_cleared": sum(
            1 for c, (b, a) in p.changes.items() if a is None and b is not None
        ),
    }


def report(freeze: FreezeSplits, p: SplitPlan) -> dict[str, Any]:
    counts = dict(Counter(p.assignment.values()))
    return {
        "split_name": SPLIT_NAME,
        "splits_sha256": freeze.sha256,
        "freeze_seed": freeze.seed,
        "freeze_rules_version": freeze.rules_version,
        "freeze_counts": freeze.counts(),
        "matches_freeze_counts": freeze.counts()["brands"] == FREEZE_BRAND_COUNTS,
        "counts": {s: counts.get(s, 0) for s in SPLITS},
        "brands_to_assign": len(p.assignment),
        "freeze_brands_missing_in_db": len(p.missing_in_db),
        "db_brands_not_in_freeze_left_null": len(p.not_in_freeze),
        "campaigns_checked": p.campaigns_checked,
        "campaign_mismatches": p.campaign_mismatches[:20],
        "campaign_mismatch_count": len(p.campaign_mismatches),
        "brand_ids_sha256": {
            s: hashlib.sha256(
                ",".join(sorted(b for b, v in p.assignment.items() if v == s)).encode()
            ).hexdigest()
            for s in SPLITS
        },
    }
