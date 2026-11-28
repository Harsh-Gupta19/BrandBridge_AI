"""Brand-side, creator-side and reciprocal scoring (Build Manual F7 stage 4, F8).

Layer rule (Build Manual section 3.1): takes plain data; never queries the database or imports
a service. Every weight here is a hypothesis to validate on pair_labels, not a fact.

Semantic fit is cluster-based: the campaign vector is compared with each of the creator's
content clusters (one per Output01 category, E5 centroids) and with the creator's overall
vector. A creator with a strong secondary area (say 22% millet recipes) can match a millet
campaign even when most of their posts are about fitness.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

RECIPROCAL_VERSION = "reciprocal-v1"
CREATOR_SIDE_GATE = 0.5
# E5 cosine similarities of related texts sit roughly between these; rescaled to 0..1.
SIM_FLOOR = 0.70
SIM_CEIL = 0.92

SCORING_PROFILES: dict[str, dict[str, float]] = {  # hypotheses to validate, NOT facts
    "AWARENESS": {"ml": .30, "sem": .20, "reach": .30, "engagement": .10, "budget": .10},
    "NICHE_CREDIBILITY": {"ml": .30, "sem": .30, "reach": .05, "engagement": .25, "budget": .10},
    "DIRECT_RESPONSE": {"ml": .40, "sem": .15, "reach": .10, "engagement": .20, "budget": .15},
    "UGC": {"ml": .25, "sem": .30, "reach": .05, "engagement": .15, "budget": .25},
}
DEFAULT_PROFILE = "NICHE_CREDIBILITY"

CREATOR_SIDE_WEIGHTS: dict[str, float] = {
    "category_fit": .30,     # the campaign sits in an area the creator accepts / posts in
    "pay_fit": .30,          # offered pay against the creator's own floor
    "model_match": .15,      # paid / affiliate / barter as the creator prefers
    "values_fit": .10,       # brand text against the creator's values statement
    "workload_fit": .10,     # room under the creator's monthly campaign limit
    "brand_fit": .05,        # not a brand the creator excluded (hard block runs earlier)
}


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def rescale_similarity(sim: float | None, floor: float = SIM_FLOOR,
                       ceil: float = SIM_CEIL) -> float:
    """A cosine as 0..1 between ``floor`` and ``ceil`` (the pair engine passes the config's)."""
    if sim is None:
        return 0.0
    return clamp((sim - floor) / (ceil - floor))


@dataclass(frozen=True)
class ClusterHit:
    """One creator content cluster compared with the campaign vector."""

    label: str
    share: float
    similarity: float
    exemplar_item_ids: Sequence[str] = ()


@dataclass(frozen=True)
class SemanticFit:
    score: float
    best_cluster: str | None
    best_cluster_similarity: float | None
    best_cluster_share: float | None
    overall_similarity: float | None
    category_share: float
    evidence_item_ids: tuple[str, ...]


def semantic_fit(
    clusters: Sequence[ClusterHit],
    *,
    overall_similarity: float | None,
    campaign_categories: Sequence[str] = (),
    category_shares: Mapping[str, float] | None = None,
    weights: tuple[float, float, float] = (0.60, 0.25, 0.15),
    floor: float = SIM_FLOOR,
    ceil: float = SIM_CEIL,
    digits: int | None = 5,
) -> SemanticFit:
    """0.6 best cluster (similarity, damped by a tiny share) + 0.25 overall + 0.15 category share.

    ``campaign_categories`` are Output01 codes (via the crosswalk); ``category_shares`` come
    from creator_profiles.content_analysis["output01"]["category_shares"].
    """
    shares = category_shares or {}
    category_share = max((shares.get(c, 0.0) for c in campaign_categories), default=0.0)
    best = None
    best_value = -1.0
    for hit in clusters:
        # A cluster covering 10% of posts counts at 0.8 of one covering 40%+.
        value = rescale_similarity(hit.similarity, floor, ceil) * (
            0.8 + 0.2 * clamp(hit.share / 0.4))
        if value > best_value:
            best, best_value = hit, value
    overall = rescale_similarity(overall_similarity, floor, ceil)
    cluster_part = best_value if best else overall
    score = clamp(weights[0] * cluster_part + weights[1] * overall + weights[2] * category_share)
    return SemanticFit(
        score=round(score, digits) if digits is not None else score,
        best_cluster=best.label if best else None,
        best_cluster_similarity=best.similarity if best else None,
        best_cluster_share=best.share if best else None,
        overall_similarity=overall_similarity,
        category_share=round(category_share, 4),
        evidence_item_ids=tuple(best.exemplar_item_ids) if best else (),
    )


@dataclass(frozen=True)
class BrandSideInputs:
    semantic: float
    reach: float          # log-followers scaled to 0..1 within the eligible pool
    engagement: float     # engagement rate scaled to 0..1 within the eligible pool
    budget: float         # budget_fit from eligibility R5 (1.0 at or under the cap)
    ml: float | None = None  # structured ranker probability; None until a model is active
    authenticity: float = 1.0  # 1 - excess sponsored share (Output01 commercial intent)


@dataclass(frozen=True)
class SideScore:
    score: float
    components: dict[str, float] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)


def brand_side(inputs: BrandSideInputs, objective: str | None = None) -> SideScore:
    """Sb: profile-weighted blend. Without a trained ranker the ml weight is redistributed."""
    weights = dict(SCORING_PROFILES.get(objective or DEFAULT_PROFILE,
                                        SCORING_PROFILES[DEFAULT_PROFILE]))
    values = {"ml": inputs.ml, "sem": inputs.semantic, "reach": inputs.reach,
              "engagement": inputs.engagement, "budget": inputs.budget}
    if inputs.ml is None:
        weights.pop("ml")
    total = sum(weights.values())
    weights = {k: w / total for k, w in weights.items()}
    raw = sum(weights[k] * clamp(float(values[k])) for k in weights)
    score = clamp(raw * clamp(inputs.authenticity))
    components = {k: round(clamp(float(values[k])), 5) for k in weights}
    components["authenticity"] = round(clamp(inputs.authenticity), 5)
    return SideScore(round(score, 5), components, {k: round(w, 4) for k, w in weights.items()})


def authenticity(sponsored_share: float | None, *, tolerated: float = 0.35) -> float:
    """1.0 up to ``tolerated`` sponsored posts, falling to 0.7 for an all-ads feed."""
    if sponsored_share is None:
        return 1.0
    excess = clamp((sponsored_share - tolerated) / (1 - tolerated))
    return round(1.0 - 0.3 * excess, 5)


@dataclass(frozen=True)
class CreatorSideInputs:
    category_accepted: bool | None   # None: the creator listed no accepted categories
    campaign_category_share: float   # share of the creator's own posts in the campaign area
    offered_pay: float | None        # campaign max_rate_inr
    min_rate: float | None           # creator_preferences.min_rate_inr
    model_match: bool | None         # campaign model in preferred_models (None: not stated)
    values_similarity: float | None = None  # brand text vs values_statement (E5 cosine)
    active_campaigns: int = 0
    max_campaigns_month: int | None = None
    brand_excluded: bool = False


def creator_side(inputs: CreatorSideInputs) -> SideScore:
    """Sc: transparent rule score a creator can read. Missing preferences are neutral (0.5)."""
    if inputs.category_accepted is None:
        accepted = 0.5
    else:
        accepted = 1.0 if inputs.category_accepted else 0.0
    # Accepting the category matters most; posting in it already adds up to 0.4.
    category_fit = clamp(0.6 * accepted + 0.4 * clamp(inputs.campaign_category_share / 0.3))
    if inputs.offered_pay is None or not inputs.min_rate:
        pay_fit = 0.5
    else:
        ratio = inputs.offered_pay / inputs.min_rate
        pay_fit = 0.0 if ratio < 1 else clamp(0.6 + 0.4 * clamp(ratio - 1))
    model = 0.5 if inputs.model_match is None else float(inputs.model_match)
    values = 0.5 if inputs.values_similarity is None else rescale_similarity(
        inputs.values_similarity)
    if not inputs.max_campaigns_month:
        workload = 0.5
    else:
        workload = clamp(1 - inputs.active_campaigns / inputs.max_campaigns_month)
    components = {
        "category_fit": category_fit, "pay_fit": pay_fit, "model_match": model,
        "values_fit": values, "workload_fit": workload,
        "brand_fit": 0.0 if inputs.brand_excluded else 1.0,
    }
    score = sum(CREATOR_SIDE_WEIGHTS[k] * v for k, v in components.items())
    if inputs.brand_excluded or pay_fit == 0.0:
        score = min(score, 0.2)  # the creator's own hard boundary
    return SideScore(round(clamp(score), 5), {k: round(v, 5) for k, v in components.items()},
                     dict(CREATOR_SIDE_WEIGHTS))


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


def passes_creator_gate(s_creator: float, threshold: float = CREATOR_SIDE_GATE) -> bool:
    """Direction B: a campaign the creator would refuse never appears (Build Manual F8)."""
    return s_creator >= threshold
