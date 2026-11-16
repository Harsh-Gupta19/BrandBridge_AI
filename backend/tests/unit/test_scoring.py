"""feat-v1 feature contract, Sb / Sc / Sr, the rules ranker and MMR (all pure)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.ml.features.builder import (
    FEATURE_NAMES,
    FEATURE_VERSION,
    CampaignBundle,
    CreatorBundle,
    Snapshot,
    build_pair_features,
    coverage,
    feature_vector,
    format_coverage,
    interval_overlap,
    jaccard,
)
from app.ml.inference.ranker import RulesRanker, load_ranker
from app.ml.inference.reciprocal import (
    SCORING_PROFILES,
    brand_side,
    creator_side,
    profile_for,
    reciprocal,
)
from app.ml.inference.rerank import RerankItem, mmr

NOW = datetime(2026, 11, 16, tzinfo=UTC)


def campaign(**overrides) -> CampaignBundle:
    base = dict(
        campaign_id="c", category="food", preferred_categories=("Health",),
        topics=("millets", "snacks"), age_range=(18, 35), countries=frozenset({"IN"}),
        languages=("hi", "mr"), platforms=("INSTAGRAM",), content_types=("INSTAGRAM_REEL", "INSTAGRAM_POST"),
        max_rate=18000.0, collaboration_model="PAID", objective="LAUNCH",
    )  # fmt: skip
    base.update(overrides)
    return CampaignBundle(**base)


def creator(**overrides) -> CreatorBundle:
    base = dict(
        creator_id="p", categories=("food", "lifestyle"), content_topics=("millets", "recipes"),
        age_range=(18, 30), country_code="IN", languages=("hi", "en"),
        active_platforms=("INSTAGRAM",), content_formats=("INSTAGRAM_REEL", "INSTAGRAM_CAROUSEL"),
        rate_pairs=frozenset({("INSTAGRAM", "REEL"), ("INSTAGRAM", "CAROUSEL")}),
        min_quote=12000.0, min_rate=10000.0, preferred_models=("PAID", "BARTER"),
        accepted_categories=("food",),
        snapshot=Snapshot(captured_at=NOW - timedelta(days=3), followers=84200,
                          engagement_rate=0.0573, average_views=10000, median_views=8000,
                          posts_last_30_days=12),
        semantic_score=0.91, completeness_score=0.95, has_oauth_account=True,
        audience_source="AUTHORIZED_API", past_collaborations=2,
    )  # fmt: skip
    base.update(overrides)
    return CreatorBundle(**base)


# ---- features -------------------------------------------------------------------------------


def test_feature_contract_has_24_named_features_in_order() -> None:
    f = build_pair_features(campaign(), creator(), now=NOW)
    assert FEATURE_VERSION == "feat-v1"
    assert tuple(f) == FEATURE_NAMES and len(FEATURE_NAMES) == 24
    assert all(isinstance(v, float) for v in f.values())
    assert len(feature_vector(f)) == 24


def test_feature_values_for_priya() -> None:
    f = build_pair_features(campaign(), creator(), now=NOW)
    assert f["category_overlap"] == pytest.approx(1 / 3)  # {food, nutrition} vs {food, lifestyle}
    assert f["topic_overlap"] == pytest.approx(1 / 3)
    assert f["age_overlap"] == pytest.approx(12 / 17)
    assert f["country_match"] == 1.0
    assert f["language_overlap"] == pytest.approx(1 / 3)
    assert f["platform_coverage"] == 1.0
    assert f["format_coverage"] == 1.0  # REEL by rate, POST by the CAROUSEL equivalence
    assert f["budget_headroom"] == pytest.approx((18000 - 12000) / 18000)
    assert f["rate_ratio"] == pytest.approx(12000 / 18000)
    assert f["model_compatibility"] == 1.0
    assert f["engagement_rate"] == pytest.approx(0.0573)
    assert f["log_followers"] == pytest.approx(11.341, abs=1e-3)
    assert f["views_consistency"] == pytest.approx(0.8)
    assert f["posting_frequency"] == 12.0
    assert f["semantic_overall"] == 0.91 and f["semantic_best_cluster"] == 0.0
    assert f["category_accepted"] == 1.0 and f["meets_min_rate"] == 1.0
    assert f["profile_completeness"] == 0.95 and f["verified_account"] == 1.0
    assert f["has_verified_audience"] == 1.0 and f["has_api_metrics"] == 1.0
    assert f["metric_age_days"] == pytest.approx(3.0)
    assert f["has_collab_history"] == 1.0


def test_missingness_is_information() -> None:
    f = build_pair_features(
        campaign(), creator(snapshot=None, audience_source=None, past_collaborations=0), now=NOW
    )
    assert f["has_api_metrics"] == 0.0 and f["metric_age_days"] == 999.0
    assert f["engagement_rate"] == 0.0 and f["log_followers"] == 0.0
    assert f["has_verified_audience"] == 0.0 and f["has_collab_history"] == 0.0
    # no max rate: headroom and ratio are 0, meets_min_rate is false
    g = build_pair_features(campaign(max_rate=None), creator(), now=NOW)
    assert g["budget_headroom"] == 0.0 and g["rate_ratio"] == 0.0 and g["meets_min_rate"] == 0.0


def test_vocabulary_equivalences_in_features() -> None:
    long_form = creator(
        content_formats=("YOUTUBE_LONG_FORM",), rate_pairs=frozenset({("YOUTUBE", "VIDEO")})
    )
    assert format_coverage(["YOUTUBE_VIDEO"], long_form) == 1.0
    assert format_coverage(["INSTAGRAM_STORY"], long_form) == 0.0
    assert format_coverage([], long_form) == 1.0
    tech = creator(categories=("technology",))
    assert (
        build_pair_features(campaign(category="tech", preferred_categories=()), tech, now=NOW)[
            "category_overlap"
        ]
        == 1.0
    )
    # accepted categories empty: falls back to the creator's own categories
    assert (
        build_pair_features(campaign(), creator(accepted_categories=()), now=NOW)[
            "category_accepted"
        ]
        == 1.0
    )


def test_helpers() -> None:
    assert jaccard(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)
    assert jaccard([], ["a"]) == 0.0
    assert coverage([], ["x"]) == 1.0 and coverage(["a", "b"], ["a"]) == 0.5
    assert interval_overlap((18, 35), (25, 44)) == pytest.approx(10 / 17)
    assert interval_overlap((18, 35), (40, 50)) == 0.0
    assert interval_overlap(None, (1, 2)) == 0.0
    assert interval_overlap((30, 30), (25, 35)) == 1.0


# ---- scoring ---------------------------------------------------------------------------------


def test_profiles_and_the_sides() -> None:
    assert profile_for("SALES") == "DIRECT_RESPONSE"
    assert profile_for("CONSIDERATION") == "NICHE_CREDIBILITY"
    assert profile_for(None) == "NICHE_CREDIBILITY"
    assert profile_for("AWARENESS", universal=True) == "UNIVERSAL"
    for weights in SCORING_PROFILES.values():
        assert sum(weights.values()) == pytest.approx(1.0)

    f = build_pair_features(campaign(), creator(), now=NOW)
    sb = brand_side(f, structured_score=0.89, profile="NICHE_CREDIBILITY")
    assert 0 < sb.score <= 1
    assert sb.components["sb_engagement"] == pytest.approx(min(1, 0.0573 / 0.08), abs=1e-4)
    assert sb.components["sb_budget"] == pytest.approx(1 - 12000 / 18000, abs=1e-4)
    with_review = brand_side(f, structured_score=0.89, profile="NICHE_CREDIBILITY", review=True)
    assert with_review.score == pytest.approx(sb.score - 0.10, abs=1e-5)
    assert with_review.components["sb_penalty"] == 0.10

    sc = creator_side(f, values_fit=1.0, active_collaborations=1)
    assert sc.components["sc_accepted"] == 1.0 and sc.components["sc_model"] == 1.0
    assert sc.components["sc_pay"] == 1.0  # the campaign pays above the quote
    assert sc.components["sc_workload"] == pytest.approx(2 / 3, abs=1e-4)
    assert sc.score == pytest.approx(
        0.30 + 0.25 + 0.15 + 0.10 + 0.10 * 2 / 3 + 0.10 * 12 / 17, abs=1e-4
    )
    expensive = creator_side({**f, "rate_ratio": 2.0}, values_fit=0.5)
    assert expensive.components["sc_pay"] == 0.5


def test_reciprocal_inversion_example() -> None:
    # Pair A: brand loves, creator would decline. Pair B: both sides decent.
    a = reciprocal(0.95, 0.20)
    b = reciprocal(0.76, 0.74)
    assert a == pytest.approx(0.33, abs=0.01) and b == pytest.approx(0.75, abs=0.01)
    assert b > a  # the inversion that is the research contribution
    assert reciprocal(0.812, 0.746) == pytest.approx(0.7776, abs=1e-4)  # MS-PRIYA
    assert reciprocal(0.0, 0.9) == 0.0
    assert reciprocal(0.8, 0.4, "arithmetic") == pytest.approx(0.6)
    assert reciprocal(0.8, 0.4, "min") == 0.4
    assert reciprocal(0.8, 0.4, "weighted") == pytest.approx(0.64)
    with pytest.raises(ValueError):
        reciprocal(0.5, 0.5, "geometric")


def test_rules_ranker_is_bounded_and_monotone() -> None:
    ranker = RulesRanker()
    assert sum(ranker.WEIGHTS.values()) == pytest.approx(1.0)
    f = build_pair_features(campaign(), creator(), now=NOW)
    good = ranker.score(f)
    worse = ranker.score({**f, "category_overlap": 0.0, "semantic_overall": 0.2})
    assert 0 <= worse < good <= 1
    assert ranker.score_many([f, f]) == [good, good]
    assert ranker.model_version == "rules-v1"
    assert isinstance(load_ranker(None, None, None), RulesRanker)
    assert isinstance(load_ranker("xgb-1", "xgboost", "/nowhere/model.joblib"), RulesRanker)


# ---- re-rank -------------------------------------------------------------------------------


def test_mmr_promotes_diversity_but_respects_the_floor() -> None:
    v1, v2, v3 = [1.0, 0.0], [0.99, 0.1], [0.0, 1.0]
    items = [
        RerankItem("a", 0.90, v1, "micro"),
        RerankItem("b", 0.89, v2, "micro"),  # near-duplicate of a
        RerankItem("c", 0.80, v3, "nano"),  # different content and band
        RerankItem("d", 0.30, v3, "nano"),  # under the floor
    ]
    order = [item_id for item_id, _ in mmr(items, lam=0.5, floor=0.5)]
    assert order == ["a", "c", "b", "d"]
    # λ = 1 is plain relevance order
    assert [i for i, _ in mmr(items, lam=1.0, floor=0.0)] == ["a", "b", "c", "d"]
    assert mmr([], lam=0.3) == []
