"""Content signals S1-S10 (plan spec section 5; Gate 1 drops S2-S4, N05/N06). Pure.

- `W_d(c)`: campaign values of dimension d (confidence >= 0.5, deal-type commercial dropped; `campaign_text`).
- Share signals (S1, S5, S6, S10): `raw = Σ_{v ∈ W} share_d(k, v)` (the confidence-weighted shares of P2's profiles),
  then evidence scaling `e(n) = min(1, n / 10)`, `signal = e · raw + (1 − e) · 0.5`. Missing when W is empty or n = 0;
  S10 uses the last-90-day profile and needs n >= 3.
- Pool signals (S7, S8, S9): a raw value per creator, then the within-pool percentile
  `pct(x) = (#{y < x} + 0.5 · #{y = x, other creators}) / (N_valid − 1)` over the campaign's pool creators with a value;
  N_valid < 5 makes the signal missing for the whole pool. S7 raw = mean engagement rate of k's posts whose
  subcategory ∈ W_subcategory (>= 3 such posts); S8 raw = mean of the 3 highest cosines between k's post vectors and
  the campaign vector (>= 3 posts); S9 raw = max cosine between k's cluster centres and the campaign vector.
- Missing -> 0.5 (production's prior); a missing flag is kept for reporting only, never fed to a model (M55).
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

NEUTRAL = 0.5
EVIDENCE_POSTS = 10
MIN_POOL = 5
MIN_POSTS_POOL = 3
MIN_POSTS_WINDOW = 3
SIGNALS = ("S1", "S5", "S6", "S7", "S8", "S9", "S10")  # S2-S4 dropped at Gate 1


def evidence(n: int) -> float:
    return min(1.0, n / EVIDENCE_POSTS)


def shrink(raw: float, n: int) -> float:
    """Evidence scaling toward the neutral 0.5."""
    e = evidence(n)
    return e * raw + (1.0 - e) * NEUTRAL


def share_signal(profile: Mapping[str, Any] | None, wanted: Sequence[str], min_posts: int = 1) -> float | None:
    """S1 / S5 / S6 / S10 from a profile {shares: {value: share}, n}; None when missing."""
    if not wanted or not profile or profile.get("n", 0) < max(1, min_posts):
        return None
    raw = math.fsum(float(profile["shares"].get(v, 0.0)) for v in set(wanted))
    return shrink(min(1.0, raw), int(profile["n"]))


def relevant_engagement(posts: Sequence[tuple[str | None, float | None]], wanted: Sequence[str]) -> float | None:
    """S7 raw: mean engagement rate of the posts (subcategory, rate) whose subcategory is wanted (>= 3 with a rate)."""
    if not wanted:
        return None
    keep = set(wanted)
    rates = [r for sub, r in posts if sub in keep and r is not None and math.isfinite(r)]
    return math.fsum(rates) / len(rates) if len(rates) >= MIN_POSTS_POOL else None


def _unit(m: np.ndarray) -> np.ndarray:
    m = np.atleast_2d(np.asarray(m, dtype=np.float64))
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def best_post_similarity(post_vectors: np.ndarray | None, campaign: np.ndarray | None) -> float | None:
    """S8 raw: mean of the 3 highest cosines (>= 3 posts)."""
    if campaign is None or post_vectors is None or len(post_vectors) < MIN_POSTS_POOL:
        return None
    cos = _unit(post_vectors) @ _unit(campaign)[0]
    return float(np.sort(cos)[-3:].mean())


def cluster_similarity(centres: np.ndarray | None, campaign: np.ndarray | None) -> float | None:
    """S9 raw: max cosine between the creator's cluster centres and the campaign vector (>= 1 centre)."""
    if campaign is None or centres is None or len(centres) == 0:
        return None
    return float((_unit(centres) @ _unit(campaign)[0]).max())


def pool_percentiles(raw: Mapping[str, float | None]) -> dict[str, float | None]:
    """Within-pool percentile per creator (None when the creator has no value or the pool has < 5 values)."""
    valid = {k: v for k, v in raw.items() if v is not None}
    n = len(valid)
    if n < MIN_POOL:
        return {k: None for k in raw}
    values = sorted(valid.values())
    out: dict[str, float | None] = {}
    for k, v in raw.items():
        if v is None:
            out[k] = None
            continue
        below = bisect.bisect_left(values, v)
        equal = bisect.bisect_right(values, v) - below - 1  # other creators with the same value
        out[k] = (below + 0.5 * equal) / (n - 1)
    return out


def value_or_neutral(x: float | None) -> tuple[float, bool]:
    """(feature value, missing flag): missing -> 0.5."""
    return (NEUTRAL, True) if x is None else (float(x), False)


# ---- weights (spec section 7) ----------------------------------------------------------------------------------------
CONTENT_TOTAL = 0.35
REMOVED = ("content_fit", "cluster_engagement")


def hand_weights(base_brand: Mapping[str, Mapping[str, float]], signals: Sequence[str]) -> dict[str, dict[str, float]]:
    """Per objective: content_fit and cluster_engagement removed, the other brand features rescaled to sum 0.65 (their
    scoring-v2 proportions kept), the content signals 0.35 split evenly."""
    out = {}
    for objective, weights in base_brand.items():
        rest = {k: float(v) for k, v in weights.items() if k not in REMOVED}
        total = math.fsum(rest.values())
        if total <= 0:
            raise ValueError(f"{objective}: no non-content brand weight to rescale")
        scaled = {k: v * (1.0 - CONTENT_TOTAL) / total for k, v in rest.items()}
        scaled.update({s: CONTENT_TOTAL / len(signals) for s in signals})
        out[objective] = dict(sorted(scaled.items()))
    return out
