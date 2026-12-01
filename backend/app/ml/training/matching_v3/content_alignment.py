"""Content alignment CA(creator, campaign) (spec v1.1 section 6). Pure.

Per post (NEW bundle v1.1, `matching_v2.posts.post_values`), only a COMPLETED Output01 row gives subcategory, format,
intent and tags; commercial intent comes from its own row. A post counts in a dimension when it has a value with a
confidence > 0 (as v2's profiles); the top value of a multi-valued dimension (formats) is the one with the highest
confidence. Commercial intent counts every post, `organic` included (the spec names no exclusion; R02).

- n = posts counting in the dimension; e(n) = min(1, n / 10); shrink(x) = e·x + (1 − e)·0.5; n = 0 -> missing.
- sub / intent / commercial: shrink(Σ q·1[v ∈ W] / Σ q).
- format: shrink(clip(share_wanted − share_not_wanted, 0, 1)), confidence-weighted over the top format.
- tags: shrink(share of posts with >= 1 predicted tag in W); n = posts with any tag; not confidence-weighted.
- best_post: the v2 S8 recipe (`matching_v2.signals.best_post_similarity`): mean of the 3 highest cosines between the
  requirement vector and the creator's post vectors (>= 3 posts, else missing), then the within-pool percentile over
  the campaign's eligible pool (`matching_v2.signals.pool_percentiles`; < 5 values -> missing). Pre-registration
  amendment R03 (the spec's "max cosine" contradicted its own "v2 S8 recipe").
- A component whose campaign field is empty is left out; CA = Σ w·c / Σ w over the present ones; none -> 0.5.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np

from app.ml.training.matching_v2.signals import (
    NEUTRAL,
    best_post_similarity,
    pool_percentiles,
    shrink,
)

WEIGHTS: dict[str, float] = {"sub": 0.30, "best_post": 0.25, "format": 0.15, "intent": 0.10, "commercial": 0.10,
                             "tags": 0.10}
COMPONENTS = tuple(WEIGHTS)
WITHOUT_FI = tuple(k for k in COMPONENTS if k not in ("format", "intent"))  # ablation CF1−FI
WITHOUT_COMMERCIAL = tuple(k for k in COMPONENTS if k != "commercial")  # descriptive ablation CF1−NC (R03)
# component -> the requirement field(s) that switch it on
FIELD = {"sub": ("subcategories",), "best_post": (), "format": ("formats_wanted", "formats_not_wanted"),
         "intent": ("intents",), "commercial": ("commercial_intents",), "tags": ("subject_tags",)}
# component -> the post dimension it reads (matching_v2.posts.DIMENSIONS)
DIMENSION = {"sub": "subcategory", "format": "editorial_formats", "intent": "intent",
             "commercial": "commercial_intent", "tags": "subject_tags"}


def _top(values: Sequence[tuple[str, float | None]]) -> tuple[str, float] | None:
    scored = [(v, float(s)) for v, s in values if s is not None and s > 0]
    return max(scored, key=lambda vs: (vs[1], vs[0])) if scored else None


def creator_evidence(posts: Iterable[Mapping[str, Any]]) -> dict[str, list]:
    """Per dimension: the (top value, confidence) of each counting post; for tags, each tagged post's tag set."""
    out: dict[str, list] = {d: [] for d in DIMENSION.values()}
    for post in posts:
        values = post["values"]
        if post["status"] == "COMPLETED":
            for dimension in ("subcategory", "editorial_formats", "intent"):
                top = _top(values[dimension])
                if top is not None:
                    out[dimension].append(top)
            tags = {v for v, _ in values["subject_tags"]}
            if tags:
                out["subject_tags"].append(tags)
        top = _top(values["commercial_intent"])
        if top is not None:
            out["commercial_intent"].append(top)
    return out


def weighted_share(items: Sequence[tuple[str, float]], wanted: Iterable[str]) -> float:
    keep = set(wanted)
    total = math.fsum(q for _, q in items)
    return math.fsum(q for v, q in items if v in keep) / total


def share_component(items: Sequence[tuple[str, float]], wanted: Sequence[str]) -> float | None:
    """sub / intent / commercial; None when the campaign field is empty or n = 0."""
    if not wanted or not items:
        return None
    return shrink(weighted_share(items, wanted), len(items))


def format_component(items: Sequence[tuple[str, float]], wanted: Sequence[str],
                     not_wanted: Sequence[str]) -> float | None:
    if (not wanted and not not_wanted) or not items:
        return None
    raw = weighted_share(items, wanted) - weighted_share(items, not_wanted)
    return shrink(min(1.0, max(0.0, raw)), len(items))


def tags_component(tag_sets: Sequence[set[str]], wanted: Sequence[str]) -> float | None:
    if not wanted or not tag_sets:
        return None
    keep = set(wanted)
    return shrink(sum(bool(t & keep) for t in tag_sets) / len(tag_sets), len(tag_sets))


def best_post_raw(post_vectors: np.ndarray | None, requirement: np.ndarray) -> float | None:
    """v2 S8 raw: mean of the 3 highest cosines with the requirement vector (None with < 3 posts)."""
    return best_post_similarity(post_vectors, requirement)


def best_post_pool(raw: Mapping[str, float | None]) -> dict[str, float | None]:
    """The within-pool percentile of every pool creator's raw best_post value."""
    return pool_percentiles(raw)


def components(evidence: Mapping[str, list], fields: Mapping[str, Sequence[str]],
               best_post: float | None) -> dict[str, float | None]:
    """The six components of one pair (None = left out)."""
    return {
        "sub": share_component(evidence["subcategory"], fields.get("subcategories") or []),
        "best_post": best_post,
        "format": format_component(evidence["editorial_formats"], fields.get("formats_wanted") or [],
                                   fields.get("formats_not_wanted") or []),
        "intent": share_component(evidence["intent"], fields.get("intents") or []),
        "commercial": share_component(evidence["commercial_intent"], fields.get("commercial_intents") or []),
        "tags": tags_component(evidence["subject_tags"], fields.get("subject_tags") or []),
    }


def combine(parts: Mapping[str, float | None], keys: Sequence[str] = COMPONENTS,
            weights: Mapping[str, float] = WEIGHTS) -> float:
    """CA over the present components of `keys`, weights renormalised; 0.5 when none is present."""
    present = [k for k in keys if parts.get(k) is not None]
    if not present:
        return NEUTRAL
    total = math.fsum(weights[k] for k in present)
    return math.fsum(weights[k] * float(parts[k]) for k in present) / total
