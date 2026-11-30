"""Re-scoring from the feature cache with any weights and combination, without recomputing features. Pure.

Sb = sum of brand weight x feature value (the objective's weights), Sc = sum of creator weight x value,
as `PairEngine.score` computes them (a missing feature carries its prior as its value). Sr combines them:
harmonic, minimum and weighted mean through production's `reciprocal.reciprocal` (the weighted mean with
a configurable brand share), and the product. The creator gate is `Sc >= threshold`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.ml.training.matching_experiment.features_cache import BRAND_FEATURES, CREATOR_FEATURES

COMBINATIONS = ("harmonic", "product", "min", "weighted")


@dataclass(frozen=True)
class Weights:
    """Brand weights per objective and creator weights."""

    brand: Mapping[str, Mapping[str, float]]
    creator: Mapping[str, float]


def weights_from_config(config: Any) -> Weights:
    """The weights of a production matching config."""
    return Weights({o: dict(w) for o, w in config.scoring.brand_side.items()}, dict(config.scoring.creator_side))


def side_score(row: Mapping[str, Any], weights: Mapping[str, float], names: Sequence[str]) -> float:
    """Sum of weight x value over one side's features."""
    return math.fsum(weights.get(name, 0.0) * row[f"{name}__value"] for name in names)


def side_coverage(row: Mapping[str, Any], weights: Mapping[str, float], names: Sequence[str]) -> float:
    """Sum of weight x confidence over one side's features (the engine's evidence coverage)."""
    return math.fsum(weights.get(name, 0.0) * row[f"{name}__confidence"] for name in names)


def combine(s_brand: float, s_creator: float, method: str, brand_share: float) -> float:
    """Sr from the two side scores."""
    from app.ml.inference.reciprocal import reciprocal

    if method in ("harmonic", "min"):
        return reciprocal(s_brand, s_creator, method)
    if method == "weighted":
        return brand_share * s_brand + (1.0 - brand_share) * s_creator
    if method == "product":
        return s_brand * s_creator
    raise ValueError(f"unknown combination {method!r}")


def rescore(rows: Sequence[Mapping[str, Any]], weights: Weights, *, method: str = "harmonic",
            gate_threshold: float, brand_share: float = 0.6) -> list[dict[str, Any]]:
    """Copies of the rows with sb, sc, sr, gate_pass and coverage recomputed (excluded rows unchanged)."""
    out = []
    for row in rows:
        new = dict(row)
        if row["scored"]:
            sb = side_score(row, weights.brand[row["objective"]], BRAND_FEATURES)
            sc = side_score(row, weights.creator, CREATOR_FEATURES)
            new.update(sb=sb, sc=sc, sr=combine(sb, sc, method, brand_share), gate_pass=sc >= gate_threshold,
                       coverage_brand=side_coverage(row, weights.brand[row["objective"]], BRAND_FEATURES),
                       coverage_creator=side_coverage(row, weights.creator, CREATOR_FEATURES))
        out.append(new)
    return out


def max_difference(a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]],
                   keys: Sequence[str] = ("sb", "sc", "sr")) -> float:
    """Largest absolute difference of the scores between two equally ordered row lists (scored rows)."""
    diffs = [abs(x[k] - y[k]) for x, y in zip(a, b, strict=True) if x["scored"] for k in keys]
    return max(diffs, default=0.0)
