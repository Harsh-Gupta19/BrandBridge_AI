"""Stage 4: two utilities computed independently, then combined (Build Manual F7, v1.2 §4).

    Sb (brand side)   = Σ w_k(objective) · x_k  − 0.10 · [REVIEW],  clipped to [0, 1]
        x: ml = Sml (the structured ranker), sem = semantic cosine (feat-v2 will take the
        max with the product cluster), reach = log1p(followers) / log1p(1e6),
        engagement = min(ER / 0.08, 1), budget = clamp((cap − quote) / cap, 0, 1)
    Sc (creator side) = 0.30·accepted + 0.25·pay + 0.15·model + 0.10·values
                        + 0.10·workload + 0.10·audience
    Sr (reciprocal)   = harmonic mean of Sb and Sc by default; arithmetic, min and weighted
                        are the compared alternatives.

The weights are hypotheses under test, not facts: the ladder compares objective-aware
profiles with one universal profile and reports the difference. Every component is kept in
``components`` so a score can be explained and re-derived. Pure functions.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

RECIPROCAL_METHODS = ("harmonic", "arithmetic", "min", "weighted")
SAFETY_PENALTY_REVIEW = 0.10
REACH_CEILING = 1_000_000
ENGAGEMENT_CEILING = 0.08  # 8 % engagement scores 1.0
ACTIVE_COLLABORATION_CAP = 3

# hypotheses to validate, NOT facts
SCORING_PROFILES: dict[str, dict[str, float]] = {
    "AWARENESS": {"ml": 0.30, "sem": 0.20, "reach": 0.30, "engagement": 0.10, "budget": 0.10},
    "NICHE_CREDIBILITY": {"ml": 0.30, "sem": 0.30, "reach": 0.05, "engagement": 0.25, "budget": 0.10},
    "DIRECT_RESPONSE": {"ml": 0.40, "sem": 0.15, "reach": 0.10, "engagement": 0.20, "budget": 0.15},
    "UGC": {"ml": 0.25, "sem": 0.30, "reach": 0.05, "engagement": 0.15, "budget": 0.25},
    "UNIVERSAL": {"ml": 0.30, "sem": 0.25, "reach": 0.15, "engagement": 0.15, "budget": 0.15},
}  # fmt: skip

# campaigns.objective -> profile. CONSIDERATION comes from the research briefs.
OBJECTIVE_PROFILES: dict[str, str] = {
    "AWARENESS": "AWARENESS",
    "CONSIDERATION": "NICHE_CREDIBILITY",
    "LAUNCH": "NICHE_CREDIBILITY",
    "SALES": "DIRECT_RESPONSE",
    "CONTENT": "UGC",
}
DEFAULT_PROFILE = "NICHE_CREDIBILITY"

SC_WEIGHTS = {
    "accepted": 0.30,
    "pay": 0.25,
    "model": 0.15,
    "values": 0.10,
    "workload": 0.10,
    "audience": 0.10,
}


def profile_for(objective: str | None, *, universal: bool = False) -> str:
    if universal:
        return "UNIVERSAL"
    return OBJECTIVE_PROFILES.get((objective or "").upper(), DEFAULT_PROFILE)


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


@dataclass(frozen=True)
class SideScore:
    score: float
    components: dict[str, float]


def brand_side(
    features: Mapping[str, float],
    *,
    structured_score: float,
    profile: str,
    review: bool = False,
) -> SideScore:
    """Sb under ``profile``. ``structured_score`` is Sml from the active ranker."""
    weights = SCORING_PROFILES[profile]
    quote_ratio = float(features.get("rate_ratio", 0.0))
    x = {
        "ml": clamp01(structured_score),
        "sem": clamp01(float(features.get("semantic_overall", 0.0))),
        "reach": clamp01(float(features.get("log_followers", 0.0)) / math.log1p(REACH_CEILING)),
        "engagement": clamp01(float(features.get("engagement_rate", 0.0)) / ENGAGEMENT_CEILING),
        # budget = clamp((cap - quote) / cap, 0, 1) = clamp(1 - quote / cap, 0, 1)
        "budget": clamp01(1.0 - quote_ratio) if features.get("meets_min_rate", 1.0) else 0.0,
    }
    raw = sum(weights[k] * x[k] for k in weights)
    penalty = SAFETY_PENALTY_REVIEW if review else 0.0
    components = {f"sb_{k}": round(v, 5) for k, v in x.items()}
    components["sb_penalty"] = penalty
    return SideScore(score=round(clamp01(raw - penalty), 5), components=components)


def creator_side(
    features: Mapping[str, float],
    *,
    values_fit: float = 0.5,  # 1 no conflict / 0.5 unknown / 0 conflict
    active_collaborations: int = 0,
) -> SideScore:
    """Sc, transparent by design: a creator must be able to read why."""
    quote_ratio = float(features.get("rate_ratio", 0.0))
    x = {
        "accepted": clamp01(float(features.get("category_accepted", 0.0))),
        # pay = min(1, cap / max(min_rate, quote)); rate_ratio = quote / cap already folds the
        # creator's floor in (min_quote is the higher of the cheapest rate and the floor).
        "pay": clamp01(1.0 / quote_ratio) if quote_ratio > 0 else 1.0,
        "model": clamp01(float(features.get("model_compatibility", 0.0))),
        "values": clamp01(values_fit),
        "workload": clamp01(1.0 - min(1.0, active_collaborations / ACTIVE_COLLABORATION_CAP)),
        "audience": clamp01(float(features.get("age_overlap", 0.0))),
    }
    score = sum(SC_WEIGHTS[k] * x[k] for k in SC_WEIGHTS)
    return SideScore(
        score=round(clamp01(score), 5), components={f"sc_{k}": round(v, 5) for k, v in x.items()}
    )


def reciprocal(s_brand: float, s_creator: float, method: str = "harmonic") -> float:
    if method == "harmonic":
        if s_brand <= 0 or s_creator <= 0:
            return 0.0
        return 2 * s_brand * s_creator / (s_brand + s_creator)
    if method == "arithmetic":
        return (s_brand + s_creator) / 2
    if method == "min":
        return min(s_brand, s_creator)
    if method == "weighted":
        return 0.6 * s_brand + 0.4 * s_creator
    raise ValueError(method)
