"""Stage 5 of the dataset (M16): which new pairs the judge labels, and the v5 label rows.

Sampling works on eligibility-v4 statuses that the caller computes (ELIGIBLE / REVIEW / EXCLUDED
per campaign and creator). Everything here is seeded and pure, so it is tested without a database.
"""

from __future__ import annotations

import random
import uuid
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_experiment.judge import sha256_text

STATUSES = ("ELIGIBLE", "REVIEW", "EXCLUDED")
MIX = {"ELIGIBLE": 3, "REVIEW": 2, "EXCLUDED": 2}
RATER_ID = "claude-code:claude-sonnet-5-5"
RUBRIC_VERSION = "pair-rubric-v1"
SOURCES = {"validation": "pairs-v5-ai-val", "train": "pairs-v5-ai-train"}
MAX_PER_CREATOR = {"validation": 4, "train": 2}
UNSURE_PREFIX = "[unsure] "
NAMESPACE = uuid.UUID("6f1c3c1e-2b1a-5d39-9a51-7a1e0c0d5e11")


def _rng(*parts: str) -> random.Random:
    return random.Random(sha256_text("|".join(parts)))


def slot_statuses(n: int, seed: str) -> list[str]:
    """n statuses in the 3 : 2 : 2 mix (largest remainder), in a seeded order."""
    total = sum(MIX.values())
    raw = {s: n * MIX[s] / total for s in STATUSES}
    out = {s: int(raw[s]) for s in STATUSES}
    for s in sorted(STATUSES, key=lambda s: -(raw[s] - out[s]))[: n - sum(out.values())]:
        out[s] += 1
    slots = [s for s in STATUSES for _ in range(out[s])]
    _rng(seed, "slots").shuffle(slots)
    return slots


def campaign_slots(campaigns: Sequence[str], split: str, seed: str, validation_per: int = 7,
                   train_total: int = 450) -> dict[str, list[str]]:
    """{campaign: wanted statuses}. Validation: 3 + 2 + 2 each. Train: 1 each, plus a second for
    a seeded set of campaigns, statuses dealt from one seeded 3 : 2 : 2 list."""
    camps = sorted(campaigns)
    if split == "validation":
        per = [s for s in STATUSES for _ in range(MIX[s])][:validation_per]
        return {c: list(per) for c in camps}
    if train_total < len(camps) or train_total > 2 * len(camps):
        raise ValueError("train needs 1-2 pairs per campaign")
    second = set(_rng(seed, "second").sample(camps, train_total - len(camps)))
    slots = iter(slot_statuses(train_total, seed))
    return {c: [next(slots) for _ in range(2 if c in second else 1)] for c in camps}


def sample(statuses: Mapping[str, Mapping[str, str]], wanted: Mapping[str, Sequence[str]],
           taken: set[tuple[str, str]], seed: str, max_per_creator: int) -> list[dict[str, Any]]:
    """Pick the pairs: statuses = {campaign: {creator: status}} (candidate creators only).

    Per campaign, each wanted status is drawn from that status's candidates (seeded); a status the
    campaign lacks is filled from the others in STATUSES order. Already labelled pairs and creators
    at their cap are skipped. Campaigns are processed in a seeded order so no campaign always wins."""
    used: Counter[str] = Counter()
    order = sorted(wanted)
    _rng(seed, "campaign-order").shuffle(order)
    picked: list[dict[str, Any]] = []
    for camp in order:
        by_status: dict[str, list[str]] = defaultdict(list)
        for creator, st in sorted(statuses.get(camp, {}).items()):
            if (camp, creator) not in taken:
                by_status[st].append(creator)
        for st in STATUSES:
            _rng(seed, camp, st).shuffle(by_status[st])
        chosen: set[str] = set()
        for want in wanted[camp]:
            got, status = None, want
            for st in (want, *[s for s in STATUSES if s != want]):
                got = _draw(by_status[st], chosen, used, max_per_creator)
                if got:
                    status = st
                    break
            if got is None:
                continue
            chosen.add(got)
            used[got] += 1
            picked.append({"campaign_id": camp, "creator_id": got, "status": status, "wanted": want})
    return picked


def _draw(candidates: Sequence[str], chosen: set[str], used: Counter[str], cap: int) -> str | None:
    for creator in candidates:
        if creator not in chosen and used[creator] < cap:
            return creator
    return None


def label_id(campaign_id: str, creator_id: str, source: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"pair-label:{campaign_id}:{creator_id}:{RATER_ID}:{source}")


def label_rows(ratings: Mapping[str, Mapping[str, Any]], pairs: Mapping[str, Sequence[str]],
               repeats: Mapping[str, str], split: str) -> list[dict[str, Any]]:
    """pair_labels rows for the original cards (repeats stay in files)."""
    source = SOURCES[split]
    rows = []
    for cid in sorted(pairs):
        if cid in repeats:
            continue
        r = ratings[cid]
        camp, creator = pairs[cid]
        why = r["rationale"]
        rows.append({"id": str(label_id(camp, creator, source)), "campaign_id": camp,
                     "creator_id": creator, "rater_id": RATER_ID,
                     "brand_rating": int(r["brand_rating"]), "creator_rating": int(r["creator_rating"]),
                     "rationale": (UNSURE_PREFIX + why) if r.get("unsure") else why,
                     "label_source": source, "rubric_version": RUBRIC_VERSION, "ml_split": split})
    return rows
