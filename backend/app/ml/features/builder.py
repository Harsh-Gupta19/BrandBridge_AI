"""The feature contract (Build Manual F7 stage 3): one function, one version string, used
identically by training and by inference. If those two ever diverge, every reported metric
becomes fiction, so they call this code.

``build_pair_features(campaign, creator)`` takes two plain bundles and returns the 24
``feat-v1`` features, every one a float in a known range, in a fixed order
(``FEATURE_NAMES``). Missing data is information, not noise: the missingness flags say what
was not there instead of silently filling a zero.

feat-v1 as built here already compares categories, formats and platforms through the shared
vocabulary (``app.domain.vocab``), because no model was trained on the literal-string version
the v1.1 manual sketched; the supplement's "fix" rows therefore apply to v1. The product and
cluster features it lists are ``feat-v2`` and are not here.

Layer rule: pure Python over dataclasses; never a database, never a service.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain import vocab

FEATURE_VERSION = "feat-v1"

FEATURE_NAMES: tuple[str, ...] = (
    # profile fit
    "category_overlap",
    "topic_overlap",
    # audience fit
    "age_overlap",
    "country_match",
    "language_overlap",
    # channel fit
    "platform_coverage",
    "format_coverage",
    # commercial fit
    "budget_headroom",
    "rate_ratio",
    "model_compatibility",
    # performance
    "engagement_rate",
    "log_followers",
    "views_consistency",
    "posting_frequency",
    # semantic
    "semantic_overall",
    "semantic_best_cluster",
    # reciprocity inputs
    "category_accepted",
    "meets_min_rate",
    # trust
    "profile_completeness",
    "verified_account",
    # missingness
    "has_verified_audience",
    "has_api_metrics",
    "metric_age_days",
    "has_collab_history",
)

METRIC_AGE_UNKNOWN_DAYS = 999.0
POSTING_FREQUENCY_CAP = 60.0


@dataclass(frozen=True)
class Snapshot:
    """The creator's latest social metrics across accounts (largest reach account)."""

    captured_at: datetime | None = None
    followers: int | None = None
    engagement_rate: float | None = None  # a fraction, never a percent
    average_views: float | None = None
    median_views: float | None = None
    posts_last_30_days: int | None = None


@dataclass(frozen=True)
class CampaignBundle:
    campaign_id: object
    category: str | None = None
    preferred_categories: tuple[str, ...] = ()
    topics: tuple[str, ...] = ()  # interests, product category words
    age_range: tuple[int, int] | None = None
    countries: frozenset[str] = frozenset()  # resolved from geographies ('IN')
    languages: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    content_types: tuple[str, ...] = ()  # deliverables or plain types
    max_rate: float | None = None  # ₹ per creator
    collaboration_model: str = "PAID"
    objective: str | None = None


@dataclass(frozen=True)
class CreatorBundle:
    creator_id: object
    categories: tuple[str, ...] = ()
    content_topics: tuple[str, ...] = ()
    age_range: tuple[int, int] | None = None  # audience age band when known
    country_code: str | None = None
    languages: tuple[str, ...] = ()
    active_platforms: tuple[str, ...] = ()  # platforms with an active rate card
    content_formats: tuple[str, ...] = ()
    rate_pairs: frozenset[tuple[str, str]] = frozenset()  # (platform, content_type) rates
    min_quote: float | None = None  # cheapest matching rate for the campaign's deliverables
    min_rate: float | None = None  # the creator's own floor (creator_preferences.min_rate_inr)
    preferred_models: tuple[str, ...] = ()
    accepted_categories: tuple[str, ...] = ()
    snapshot: Snapshot | None = None
    semantic_score: float = 0.0  # cosine with the campaign vector (stage 2)
    best_cluster_score: float = 0.0  # feat-v2 fills this; 0 until clusters exist
    completeness_score: float = 0.0
    has_oauth_account: bool = False
    audience_source: str | None = None  # AUTHORIZED_API when demographics are verified
    past_collaborations: int = 0
    extra: dict[str, object] = field(default_factory=dict)


# ---- small, named helpers ---------------------------------------------------------------


def clamp(x: float, low: float, high: float) -> float:
    return max(low, min(high, x))


def safe_div(a: float | None, b: float | None) -> float:
    if a is None or b is None or b == 0:
        return 0.0
    return float(a) / float(b)


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = {x for x in a if x}, {x for x in b if x}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def coverage(wanted: Iterable[str], have: Iterable[str]) -> float:
    """Share of the wanted items that are covered. 1.0 when nothing is wanted."""
    w, h = {x for x in wanted if x}, {x for x in have if x}
    if not w:
        return 1.0
    return len(w & h) / len(w)


def interval_overlap(a: tuple[int, int] | None, b: tuple[int, int] | None) -> float:
    """Overlap of two closed ranges as a share of the first. 0.0 when either is unknown."""
    if a is None or b is None:
        return 0.0
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    width = a[1] - a[0]
    if width <= 0:
        return 1.0 if a[0] >= b[0] and a[0] <= b[1] else 0.0
    return clamp((hi - lo) / width, 0.0, 1.0) if hi >= lo else 0.0


def days_since(when: datetime | None, now: datetime | None = None) -> float:
    if when is None:
        return METRIC_AGE_UNKNOWN_DAYS
    now = now or datetime.now(UTC)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (now - when).total_seconds() / 86400.0)


def _categories(values: Iterable[str]) -> set[str]:
    return set(vocab.normalise_categories(values))


def _lower(values: Iterable[str]) -> set[str]:
    return {str(v).strip().lower() for v in values if v}


def _upper(values: Iterable[str]) -> set[str]:
    return {str(v).strip().upper() for v in values if v}


def format_coverage(content_types: Iterable[str], creator: CreatorBundle) -> float:
    """Share of wanted deliverables the creator can deliver, through the vocabulary: a
    deliverable is covered by an equivalent profile format or a matching rate-card pair."""
    wanted = [d for d in content_types if d]
    if not wanted:
        return 1.0
    formats = _upper(creator.content_formats)
    covered = 0
    for raw in wanted:
        deliverable = vocab.normalise_deliverable(raw)
        if deliverable:
            if vocab.FORMAT_EQUIV[deliverable] & formats or (
                vocab.RATE_PAIRS[deliverable] & creator.rate_pairs
            ):
                covered += 1
            continue
        plain = vocab.normalise_content_type(raw)
        types = vocab.PLAIN_TYPE_EQUIV.get(plain or "", frozenset({str(raw).upper()}))
        if any(t in types for _, t in creator.rate_pairs):
            covered += 1
    return covered / len(wanted)


# ---- the contract -----------------------------------------------------------------------


def build_pair_features(
    campaign: CampaignBundle, creator: CreatorBundle, *, now: datetime | None = None
) -> dict[str, float]:
    latest = creator.snapshot  # may be None -> the missingness flags fire
    campaign_categories = _categories([campaign.category, *campaign.preferred_categories])
    creator_categories = _categories(creator.categories)
    max_rate = float(campaign.max_rate) if campaign.max_rate else None
    quote = float(creator.min_quote) if creator.min_quote is not None else None
    followers = latest.followers if latest and latest.followers is not None else None

    features = {
        # profile fit
        "category_overlap": jaccard(campaign_categories, creator_categories),
        "topic_overlap": jaccard(_lower(campaign.topics), _lower(creator.content_topics)),
        # audience fit
        "age_overlap": interval_overlap(campaign.age_range, creator.age_range),
        "country_match": float(
            bool(campaign.countries) and (creator.country_code or "").upper() in campaign.countries
        ),
        "language_overlap": jaccard(_lower(campaign.languages), _lower(creator.languages)),
        # channel fit
        "platform_coverage": coverage(_upper(campaign.platforms), _upper(creator.active_platforms)),
        "format_coverage": format_coverage(campaign.content_types, creator),
        # commercial fit
        "budget_headroom": (
            clamp((max_rate - quote) / max(max_rate, 1.0), -1.0, 1.0)
            if max_rate is not None and quote is not None
            else 0.0
        ),
        "rate_ratio": clamp(safe_div(quote, max_rate), 0.0, 5.0),
        "model_compatibility": float(
            campaign.collaboration_model.upper() in _upper(creator.preferred_models)
        ),
        # performance
        "engagement_rate": clamp(float(latest.engagement_rate or 0.0), 0.0, 1.0) if latest else 0.0,
        "log_followers": math.log1p(followers) if followers else 0.0,
        "views_consistency": (
            clamp(safe_div(latest.median_views, latest.average_views), 0.0, 2.0) if latest else 0.0
        ),
        "posting_frequency": (
            clamp(float(latest.posts_last_30_days or 0), 0.0, POSTING_FREQUENCY_CAP)
            if latest
            else 0.0
        ),
        # semantic
        "semantic_overall": clamp(float(creator.semantic_score), -1.0, 1.0),
        "semantic_best_cluster": clamp(float(creator.best_cluster_score), -1.0, 1.0),
        # reciprocity inputs
        "category_accepted": float(
            bool(campaign_categories & _categories(creator.accepted_categories))
            or (not creator.accepted_categories and bool(campaign_categories & creator_categories))
        ),
        "meets_min_rate": float(
            max_rate is not None and max_rate >= float(creator.min_rate or 0.0)
        ),
        # trust
        "profile_completeness": clamp(float(creator.completeness_score), 0.0, 1.0),
        "verified_account": float(creator.has_oauth_account),
        # missingness
        "has_verified_audience": float((creator.audience_source or "").upper() == "AUTHORIZED_API"),
        "has_api_metrics": float(latest is not None),
        "metric_age_days": days_since(latest.captured_at, now)
        if latest
        else METRIC_AGE_UNKNOWN_DAYS,
        "has_collab_history": float(creator.past_collaborations > 0),
    }
    assert tuple(features) == FEATURE_NAMES, "feature order drifted from FEATURE_NAMES"
    return features


def feature_vector(features: Mapping[str, float]) -> list[float]:
    """The features as a list in FEATURE_NAMES order, for models."""
    return [float(features[name]) for name in FEATURE_NAMES]
