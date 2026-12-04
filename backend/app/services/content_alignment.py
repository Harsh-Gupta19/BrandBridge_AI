"""Content alignment (CA) of a creator with a campaign's content requirements, for HY matching.

A production port of the formula validated in Matching v3 (docs/matching/hy_matching.md). Pure:
the loader (app/repositories/content_alignment_repo.py) reads the rows, this module computes.

Per post, only a COMPLETED Output01 row of the active generation gives subcategory, editorial
format, intent and subject tags; commercial intent comes from its own COMPLETED row. A post counts
in a dimension when its top value has a confidence > 0 (formats: the highest-confidence format).

- n = posts counting in the dimension; e(n) = min(1, n / 10); shrink(x) = e*x + (1 - e)*0.5;
  n = 0 -> the component is missing.
- sub / intent / commercial: shrink(sum q*[value wanted] / sum q), q = the value's confidence.
- format: shrink(clip(share wanted - share not wanted, 0, 1)), confidence-weighted.
- tags: shrink(share of tagged posts with >= 1 wanted tag); n = posts with any tag.
- best_post: the mean of the creator's 3 highest cosines between post vectors and the campaign's
  requirement vector (>= 3 posts, else missing), as a percentile within the campaign's eligible
  pool (fewer than 5 values in the pool -> missing).
- A component whose campaign field is empty is left out; CA = sum w*c / sum w over the present
  components (w: sub .30, best_post .25, format .15, intent .10, commercial .10, tags .10).
- No component present (a creator without usable posts) -> CA = the lowest CA among the pool's
  creators with at least one component present; 0.5 only when no one in the pool has one.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

WEIGHTS: dict[str, float] = {"sub": 0.30, "best_post": 0.25, "format": 0.15, "intent": 0.10,
                             "commercial": 0.10, "tags": 0.10}
COMPONENTS = tuple(WEIGHTS)
NEUTRAL = 0.5
EVIDENCE_POSTS = 10
MIN_POSTS_BEST = 3
MIN_POOL = 5
DIMENSIONS = ("subcategory", "editorial_formats", "intent", "subject_tags", "commercial_intent")
# the campaign_requirements fields CA reads
FIELDS = ("subcategories", "subject_tags", "formats_wanted", "formats_not_wanted", "intents",
          "commercial_intents")
# HY was validated on the predictions of these content models (Matching v3; bundles v1.1). CA is
# computed only while they are the active versions; any other generation leaves HY off.
HY_MODELS = {"OUTPUT01": "output01-bundle-v1.1@29276c590fae",
             "COMMERCIAL_INTENT": "commercial_intent-bundle-v1.1@02d4c414dd92"}


def requirement_fields(row: Any) -> dict[str, list[str]]:
    """The content requirement fields of a campaign_requirements row."""
    return {name: list(getattr(row, name, None) or []) for name in FIELDS}


@dataclass(frozen=True)
class PostValues:
    """One post's predicted values: (value, confidence) per dimension; tags as a set."""

    completed: bool  # its Output01 row is COMPLETED
    subcategory: tuple[str, float | None] | None = None
    editorial_formats: tuple[tuple[str, float | None], ...] = ()
    intent: tuple[str, float | None] | None = None
    subject_tags: frozenset[str] = frozenset()
    commercial_intent: tuple[str, float | None] | None = None


@dataclass(frozen=True)
class Alignment:
    """CA of one pair and how it was made."""

    value: float
    components: Mapping[str, float | None]
    no_posts: bool = False  # no component present: value is the pool minimum (or 0.5)
    best_post_raw: float | None = None
    note: str | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)


# ---- reading stored predictions ---------------------------------------------------------------


def _scored(items: Any) -> tuple[tuple[str, float | None], ...]:
    out = []
    for item in items or []:
        if isinstance(item, Mapping):
            score = item.get("score")
            out.append((str(item["id"]), None if score is None else float(score)))
        else:
            out.append((str(item), None))
    return tuple(out)


def post_values(output01: Mapping[str, Any] | None,
                commercial: Mapping[str, Any] | None) -> PostValues:
    """One post's values from its current rows ({status, label, label_score, sublabel, result})
    of the active Output01 and commercial-intent versions (either may be None)."""
    completed = output01 is not None and output01.get("status") == "COMPLETED"
    kwargs: dict[str, Any] = {}
    if completed:
        result = output01.get("result") or {}
        if output01.get("sublabel"):
            kwargs["subcategory"] = (str(output01["sublabel"]),
                                     _num(result.get("subcategory_score")))
        kwargs["editorial_formats"] = _scored(result.get("editorial_formats"))
        intent = result.get("intent")
        if intent:
            kwargs["intent"] = _scored([intent])[0]
        kwargs["subject_tags"] = frozenset(v for v, _ in _scored(result.get("subject_tags")))
    if commercial is not None and commercial.get("status") == "COMPLETED" and commercial.get("label"):
        kwargs["commercial_intent"] = (str(commercial["label"]), _num(commercial.get("label_score")))
    return PostValues(completed=completed, **kwargs)


def _num(value: Any) -> float | None:
    return None if value is None else float(value)


def _top(values: Iterable[tuple[str, float | None]]) -> tuple[str, float] | None:
    scored = [(v, float(s)) for v, s in values if s is not None and s > 0]
    return max(scored, key=lambda vs: (vs[1], vs[0])) if scored else None


def creator_evidence(posts: Iterable[PostValues]) -> dict[str, list]:
    """Per dimension: the (top value, confidence) of each counting post; tags: each tagged post's
    tag set. Commercial intent counts every post with a value (organic included)."""
    out: dict[str, list] = {d: [] for d in DIMENSIONS}
    for post in posts:
        if post.completed:
            for name, values in (("subcategory", [post.subcategory] if post.subcategory else []),
                                 ("editorial_formats", post.editorial_formats),
                                 ("intent", [post.intent] if post.intent else [])):
                top = _top(values)
                if top is not None:
                    out[name].append(top)
            if post.subject_tags:
                out["subject_tags"].append(set(post.subject_tags))
        top = _top([post.commercial_intent] if post.commercial_intent else [])
        if top is not None:
            out["commercial_intent"].append(top)
    return out


# ---- components --------------------------------------------------------------------------------


def shrink(raw: float, n: int) -> float:
    e = min(1.0, n / EVIDENCE_POSTS)
    return e * raw + (1.0 - e) * NEUTRAL


def _weighted_share(items: Sequence[tuple[str, float]], wanted: Iterable[str]) -> float:
    keep = set(wanted)
    total = math.fsum(q for _, q in items)
    return math.fsum(q for v, q in items if v in keep) / total


def share_component(items: Sequence[tuple[str, float]], wanted: Sequence[str]) -> float | None:
    if not wanted or not items:
        return None
    return shrink(_weighted_share(items, wanted), len(items))


def format_component(items: Sequence[tuple[str, float]], wanted: Sequence[str],
                     not_wanted: Sequence[str]) -> float | None:
    if (not wanted and not not_wanted) or not items:
        return None
    raw = _weighted_share(items, wanted) - _weighted_share(items, not_wanted)
    return shrink(min(1.0, max(0.0, raw)), len(items))


def tags_component(tag_sets: Sequence[set[str]], wanted: Sequence[str]) -> float | None:
    if not wanted or not tag_sets:
        return None
    keep = set(wanted)
    return shrink(sum(bool(t & keep) for t in tag_sets) / len(tag_sets), len(tag_sets))


def _unit(m: np.ndarray) -> np.ndarray:
    m = np.atleast_2d(np.asarray(m, dtype=np.float64))
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def best_post_raw(post_vectors: np.ndarray | None, requirement: np.ndarray | None) -> float | None:
    """Mean of the 3 highest cosines with the requirement vector (None with < 3 posts)."""
    if requirement is None or post_vectors is None or len(post_vectors) < MIN_POSTS_BEST:
        return None
    cos = _unit(post_vectors) @ _unit(requirement)[0]
    return float(np.sort(cos)[-3:].mean())


def pool_percentiles(raw: Mapping[Any, float | None]) -> dict[Any, float | None]:
    """Within-pool percentile (ties count half; None without a value or with < 5 values)."""
    valid = {k: v for k, v in raw.items() if v is not None}
    n = len(valid)
    if n < MIN_POOL:
        return {k: None for k in raw}
    values = sorted(valid.values())
    out: dict[Any, float | None] = {}
    for k, v in raw.items():
        if v is None:
            out[k] = None
            continue
        below = bisect.bisect_left(values, v)
        equal = bisect.bisect_right(values, v) - below - 1
        out[k] = (below + 0.5 * equal) / (n - 1)
    return out


def components(evidence: Mapping[str, list], fields: Mapping[str, Sequence[str]],
               best_post: float | None) -> dict[str, float | None]:
    """The six components of one pair (None = left out)."""
    return {
        "sub": share_component(evidence["subcategory"], fields.get("subcategories") or []),
        "best_post": best_post,
        "format": format_component(evidence["editorial_formats"], fields.get("formats_wanted") or [],
                                   fields.get("formats_not_wanted") or []),
        "intent": share_component(evidence["intent"], fields.get("intents") or []),
        "commercial": share_component(evidence["commercial_intent"],
                                      fields.get("commercial_intents") or []),
        "tags": tags_component(evidence["subject_tags"], fields.get("subject_tags") or []),
    }


def combine(parts: Mapping[str, float | None]) -> float | None:
    """CA over the present components, weights renormalised; None when none is present."""
    present = [k for k in COMPONENTS if parts.get(k) is not None]
    if not present:
        return None
    total = math.fsum(WEIGHTS[k] for k in present)
    return math.fsum(WEIGHTS[k] * float(parts[k]) for k in present) / total


def pool_alignment(evidence: Mapping[Any, Mapping[str, list] | None],
                   best_raw: Mapping[Any, float | None],
                   fields: Mapping[str, Sequence[str]]) -> dict[Any, Alignment]:
    """CA for every creator of one campaign's eligible pool (keys of ``evidence``; None = no
    usable posts), from each one's raw best_post value (``best_post_raw``), with the best_post
    percentile and the no-posts rule taken over that pool."""
    empty: dict[str, list] = {d: [] for d in DIMENSIONS}
    keys = list(evidence)
    raw = {k: best_raw.get(k) for k in keys}
    pct = pool_percentiles(raw)
    parts = {k: components(evidence.get(k) or empty, fields, pct[k]) for k in keys}
    values = {k: combine(p) for k, p in parts.items()}
    with_posts = [v for v in values.values() if v is not None]
    floor = min(with_posts) if with_posts else NEUTRAL
    out = {}
    for k in keys:
        v = values[k]
        if v is None:
            out[k] = Alignment(floor, parts[k], no_posts=True, best_post_raw=raw[k],
                               note="no usable posts: the pool's lowest alignment" if with_posts
                               else "no creator in the pool has usable posts")
        else:
            out[k] = Alignment(v, parts[k], best_post_raw=raw[k])
    return out


def hy_brand_side(b0_brand: float, b0_weight_sum: float, ca: float,
                  b0_share: float = 0.65, ca_share: float = 0.35) -> float:
    """HY's brand side: b0_share x B0's brand side (weights rescaled to sum 1) + ca_share x CA."""
    return b0_share * b0_brand / b0_weight_sum + ca_share * ca
