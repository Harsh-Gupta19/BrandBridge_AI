"""Ranking metrics for the matching evaluation (Phase 9). Pure: plain lists in, numbers out.

Each campaign is one ranked list of its labelled pairs. Ratings are the pair rubric's 0-3; a
rating of 2 or more is a positive. The bootstrap resamples campaigns (the unit the labels were
sampled by), 1,000 times with a fixed seed.

Layer rule (Build Manual §3.1): takes plain lists; never queries the database.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

POSITIVE = 2  # a rating of 2 or 3 is a positive
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 20261126

# Follower bands for exposure (upper bounds, exclusive).
FOLLOWER_BANDS: tuple[tuple[str, float], ...] = (
    ("nano (<10k)", 10_000),
    ("micro (10k-50k)", 50_000),
    ("mid (50k-500k)", 500_000),
    ("macro (500k-1M)", 1_000_000),
    ("mega (1M+)", math.inf),
)


def follower_band(followers: float | None) -> str:
    if followers is None:
        return "unknown"
    return next(name for name, upper in FOLLOWER_BANDS if followers < upper)


def dcg(gains: Sequence[float], k: int) -> float:
    """Discounted cumulative gain of the first k items: sum (2^g - 1) / log2(i + 2)."""
    return math.fsum((2.0 ** g - 1.0) / math.log2(i + 2) for i, g in enumerate(gains[:k]))


def ndcg_at_k(ranked: Sequence[float], k: int = 5) -> float | None:
    """NDCG@k of ratings in ranked order. None when no item has any gain (undefined: such a
    campaign is left out of the mean and counted)."""
    ideal = dcg(sorted(ranked, reverse=True), k)
    if ideal <= 0:
        return None
    return dcg(ranked, k) / ideal


def random_ndcg_at_k(ratings: Sequence[float], k: int = 5, *, exact_up_to: int = 7,
                     samples: int = 2000, seed: int = BOOTSTRAP_SEED) -> float | None:
    """Expected NDCG@k of a random order (exact over every order for short lists, sampled
    otherwise): the floor a ranking has to beat on the same labels."""
    if dcg(sorted(ratings, reverse=True), k) <= 0:
        return None
    if len(ratings) <= exact_up_to:
        orders = list(itertools.permutations(ratings))
    else:
        rng = random.Random(seed)
        orders = [tuple(rng.sample(list(ratings), len(ratings))) for _ in range(samples)]
    return math.fsum(ndcg_at_k(order, k) or 0.0 for order in orders) / len(orders)


def mismatch_at_k(brand: Sequence[float], creator: Sequence[float], k: int = 5) -> float | None:
    """One-sided mismatch@k: the share of the top k (in ranked order) that is a positive for
    exactly one side. None for an empty list."""
    top = list(zip(brand[:k], creator[:k], strict=True))
    if not top:
        return None
    return sum((b >= POSITIVE) != (c >= POSITIVE) for b, c in top) / len(top)


def exposure(bands_in_order: Sequence[Sequence[str]], k: int = 5) -> dict[str, float]:
    """Share of the top-k slots, over all campaigns, that goes to each follower band."""
    counts: dict[str, int] = {}
    for bands in bands_in_order:
        for band in bands[:k]:
            counts[band] = counts.get(band, 0) + 1
    total = sum(counts.values())
    return {band: round(counts[band] / total, 4) for band in sorted(counts)} if total else {}


@dataclass(frozen=True)
class Estimate:
    mean: float | None
    low: float | None
    high: float | None
    n: int  # campaigns with a defined value

    def as_dict(self) -> dict[str, object]:
        def r(x: float | None) -> float | None:
            return None if x is None else round(x, 4)

        return {"mean": r(self.mean), "ci95": [r(self.low), r(self.high)], "n": self.n}


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def bootstrap(values: Mapping[str, float | None], *, resamples: int = BOOTSTRAP_RESAMPLES,
              seed: int = BOOTSTRAP_SEED) -> Estimate:
    """Mean over campaigns with a 95 % percentile CI from resampling campaigns. Campaigns whose
    value is None (undefined) are left out first."""
    data = [float(values[k]) for k in sorted(values) if values[k] is not None]  # type: ignore[arg-type]
    if not data:
        return Estimate(None, None, None, 0)
    rng = random.Random(seed)
    n = len(data)
    means = sorted(_mean([data[rng.randrange(n)] for _ in range(n)]) for _ in range(resamples))
    low = means[int(0.025 * (resamples - 1))]
    high = means[math.ceil(0.975 * (resamples - 1))]
    return Estimate(_mean(data), low, high, n)


def paired_difference(a: Mapping[str, float | None], b: Mapping[str, float | None], *,
                      resamples: int = BOOTSTRAP_RESAMPLES,
                      seed: int = BOOTSTRAP_SEED) -> Estimate:
    """Mean of b - a over the campaigns where both are defined, with a paired bootstrap CI
    (each resample draws the same campaigns for both)."""
    diffs: dict[str, float | None] = {
        k: float(b[k]) - float(a[k])  # type: ignore[arg-type]
        for k in a if a.get(k) is not None and b.get(k) is not None
    }
    return bootstrap(diffs, resamples=resamples, seed=seed)
