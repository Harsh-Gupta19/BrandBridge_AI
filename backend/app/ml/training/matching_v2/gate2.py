"""Gate 2 (N09: cross-model) and RQ2 part 1. Pure.

Agreement of two raters on the same pairs, per side: quadratic-weighted kappa (v1's `judge.quadratic_kappa`) with a
95 % percentile CI from resampling pairs, exact and within-one agreement, and the rating distributions. Gate 2 passes
when the Claude judge vs second-judge kappa is >= the v1 human-human kappa on both sides (point estimates).
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from app.ml.training.matching_experiment.judge import quadratic_kappa

SIDES = ("brand", "creator")
V1_HUMAN_KAPPA = {"brand": 0.17, "creator": 0.29}
RESAMPLES = 2000
SEED = 20261201


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def kappa_ci(a: Sequence[int], b: Sequence[int], resamples: int = RESAMPLES, seed: int = SEED) -> list | None:
    """95 % percentile CI of the quadratic kappa from resampling pairs (undefined resamples skipped)."""
    rng = random.Random(seed)
    n = len(a)
    stats = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        k = quadratic_kappa([a[i] for i in idx], [b[i] for i in idx])
        if k is not None and math.isfinite(k):
            stats.append(k)
    if not stats:
        return None
    stats.sort()
    return [_r(stats[int(0.025 * (len(stats) - 1))]), _r(stats[math.ceil(0.975 * (len(stats) - 1))])]


def agreement(a: Sequence[int], b: Sequence[int], resamples: int = RESAMPLES, seed: int = SEED) -> dict[str, Any]:
    """Kappa with CI, exact, within-one, mean difference (b - a) and both distributions."""
    n = len(a)
    return {"n": n, "quadratic_kappa": _r(quadratic_kappa(list(a), list(b))),
            "kappa_ci95": kappa_ci(a, b, resamples, seed),
            "exact": _r(sum(x == y for x, y in zip(a, b, strict=True)) / n),
            "within_1": _r(sum(abs(x - y) <= 1 for x, y in zip(a, b, strict=True)) / n),
            "mean_difference_b_minus_a": _r(sum(y - x for x, y in zip(a, b, strict=True)) / n),
            "distribution_a": dict(sorted(Counter(a).items())), "distribution_b": dict(sorted(Counter(b).items()))}


def compare(a: Mapping[str, Mapping[str, int]], b: Mapping[str, Mapping[str, int]], keys: Sequence[str],
            resamples: int = RESAMPLES, seed: int = SEED) -> dict[str, Any]:
    """Per side agreement of rater a vs rater b over `keys` ({key: {brand, creator}})."""
    return {side: agreement([a[k][side] for k in keys], [b[k][side] for k in keys], resamples, seed)
            for side in SIDES}


def gate_2(result: Mapping[str, Any], thresholds: Mapping[str, float] = V1_HUMAN_KAPPA) -> dict[str, Any]:
    """Pass when the kappa is >= the v1 human-human kappa on both sides."""
    per = {s: {"kappa": result[s]["quadratic_kappa"], "threshold": thresholds[s],
               "pass": result[s]["quadratic_kappa"] is not None and result[s]["quadratic_kappa"] >= thresholds[s]}
           for s in SIDES}
    return {"sides": per, "pass": all(v["pass"] for v in per.values())}


def profile_categories(creator_card: str) -> list[str]:
    """The categories written on a creator card ("categories a, b · languages ...")."""
    for line in creator_card.splitlines():
        if line.startswith("categories "):
            value = line[len("categories "):].split(" · ")[0].strip()
            return [] if value == "-" else [v.strip() for v in value.split(",") if v.strip()]
    return []


def dominant_category(subcategory_shares: Mapping[str, float]) -> str | None:
    """The category with the largest summed subcategory share (ties by id); None without shares."""
    by: dict[str, float] = {}
    for sub, share in subcategory_shares.items():
        cat = sub.split("__")[0]
        by[cat] = by.get(cat, 0.0) + float(share)
    return min(by, key=lambda c: (-by[c], c)) if by else None
