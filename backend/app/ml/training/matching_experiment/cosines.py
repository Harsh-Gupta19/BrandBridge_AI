"""Raw profile and cluster cosines of labelled pairs against the similarity rescale (Phase 4, step 0). Pure.

The engine rescales a raw cosine linearly from [low, high] to [0, 1] and clips outside it
(`reciprocal.rescale_similarity`, scoring config `similarity_rescale`). This module reports, per group of
pairs, the cosine percentiles and the share that falls below `low` (clipped to 0) or above `high`
(clipped to 1).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

PERCENTILES = (5, 25, 50, 75, 95)


def cosine(a: Any, b: Any) -> float | None:
    """Cosine of two vectors (None when either is missing or all zeros)."""
    if a is None or b is None:
        return None
    x, y = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    norm = float(np.linalg.norm(x) * np.linalg.norm(y))
    return float(x @ y / norm) if norm > 0 else None


def best_cluster_cosine(centroids: Sequence[Any], campaign: Any) -> float | None:
    """The highest cosine of the creator's cluster centroids with the campaign vector."""
    values = [c for c in (cosine(v, campaign) for v in centroids) if c is not None]
    return max(values) if values else None


def distribution(values: Sequence[float], low: float, high: float) -> dict[str, Any]:
    """n, percentiles and the shares clipped below `low` and above `high`."""
    if not values:
        return {"n": 0}
    data = np.asarray(values, dtype=float)
    return {"n": len(data), **{f"p{p}": round(float(np.percentile(data, p)), 4) for p in PERCENTILES},
            "below_low": round(float((data < low).mean()), 4), "above_high": round(float((data > high).mean()), 4)}


def grouped(values: Mapping[str, Sequence[float]], low: float, high: float) -> dict[str, Any]:
    """distribution() for each named group."""
    return {name: distribution(list(v), low, high) for name, v in values.items()}
