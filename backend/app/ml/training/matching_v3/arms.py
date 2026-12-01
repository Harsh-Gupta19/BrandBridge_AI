"""Matching v3 arm scoring (spec v1.1 section 7). Pure.

B0: production scoring-v2 brand weights per objective and production creator weights, unchanged; Sr = harmonic mean
of Sb and Sc (production's `reciprocal`), creator gate 0.5. The CF / HY arms are added in P2 on the same rows.
Feature mapping frozen in P0: RQ = mean(reach_fit, engagement); AFF = category_pref; OTHER = mean(deal_model_fit,
rules_fit, workload_fit); constant features (authenticity, values_fit, brand_pref) left out.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from app.ml.training.matching_experiment.scoring import combine

GATE = 0.5
RQ = ("reach_fit", "engagement")
AFF = ("category_pref",)
OTHER = ("deal_model_fit", "rules_fit", "workload_fit")
CONSTANT_LEFT_OUT = ("authenticity", "values_fit", "brand_pref")


def production_weights(config: Any) -> dict[str, Any]:
    """{brand: {objective: weights}, creator: weights} of a production matching config."""
    return {"brand": {o: dict(w) for o, w in config.scoring.brand_side.items()},
            "creator": dict(config.scoring.creator_side), "combine": config.scoring.combine,
            "gate": config.gate.creator_side_gate}


def side(row: Mapping[str, Any], weights: Mapping[str, float]) -> float:
    return math.fsum(w * float(row[f"{f}__value"]) for f, w in weights.items())


def score_b0(row: Mapping[str, Any], weights: Mapping[str, Any]) -> dict[str, Any]:
    """Sb, Sc, Sr and the gate of one scored row under B0."""
    sb = side(row, weights["brand"][row["objective"]])
    sc = side(row, weights["creator"])
    return {"sb": sb, "sc": sc, "sr": combine(sb, sc, weights["combine"], 0.6), "gate_pass": sc >= weights["gate"]}


def mean_of(row: Mapping[str, Any], names: tuple[str, ...]) -> float:
    """Equal-weight mean of feature values (a missing feature carries its prior 0.5 in the cache)."""
    return math.fsum(float(row[f"{n}__value"]) for n in names) / len(names)
