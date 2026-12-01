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


# ---- CF / HY arms (P2) -----------------------------------------------------------------------------------------------
NEUTRAL = 0.5
CF1_BRAND = {"CA": 0.65, "category_fit": 0.15, "RQ": 0.10, "budget_fit": 0.10}
CF2_BRAND = {"CA": 0.75, "category_fit": 0.15, "RQ": 0.10}
CF_CREATOR = {"DA": 0.45, "AFF": 0.35, "OTHER": 0.20}
HY_B0_SHARE = 0.65
HY_CA_SHARE = 0.35
ARMS = ("B0", "CF1", "CF2", "HY", "CF1-FI", "CF1-NC")  # CF1-NC: descriptive only (R03)


def da(offered: float | None, ask: float | None) -> float:
    """DA = min(1, offered / ask); either missing (or an ask <= 0) -> 0.5."""
    if offered is None or ask is None or ask <= 0:
        return NEUTRAL
    return min(1.0, float(offered) / float(ask))


def _sides(sb: float, sc: float, weights: Mapping[str, Any]) -> dict[str, Any]:
    return {"sb": sb, "sc": sc, "sr": combine(sb, sc, weights["combine"], 0.6), "gate_pass": sc >= weights["gate"]}


def cf_creator(row: Mapping[str, Any], da_value: float) -> float:
    parts = {"DA": da_value, "AFF": mean_of(row, AFF), "OTHER": mean_of(row, OTHER)}
    return math.fsum(w * parts[k] for k, w in CF_CREATOR.items())


def score_cf(row: Mapping[str, Any], ca: float, da_value: float, weights: Mapping[str, Any],
             brand: Mapping[str, float]) -> dict[str, Any]:
    """CF1 (brand = CF1_BRAND) or CF2 (CF2_BRAND); one Sb for every objective."""
    parts = {"CA": ca, "category_fit": float(row["category_fit__value"]), "RQ": mean_of(row, RQ),
             "budget_fit": float(row["budget_fit__value"])}
    sb = math.fsum(w * parts[k] for k, w in brand.items())
    return _sides(sb, cf_creator(row, da_value), weights)


def score_hy(row: Mapping[str, Any], ca: float, weights: Mapping[str, Any]) -> dict[str, Any]:
    """HY: 0.65 × the B0 brand side (its objective's weights rescaled to sum 1) + 0.35·CA; creator side as B0."""
    brand = weights["brand"][row["objective"]]
    sb = HY_B0_SHARE * side(row, brand) / math.fsum(brand.values()) + HY_CA_SHARE * ca
    return _sides(sb, side(row, weights["creator"]), weights)
