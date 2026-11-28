"""The pure pair engine: contributions sum exactly to Sb and Sc, determinism, the missing-data
policy, the content path only with all models active, the gate, objective weights and the
components contract (design §6, §8).
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.core import content_policy
from app.core.matching.config import load_matching_config
from app.schemas.campaign import CampaignObjective
from app.services import eligibility_v4 as rules
from app.services import pair_engine as pe
from app.services.pair_engine import (
    ClusterSignal,
    ContentSignals,
    PairEngine,
    PairInput,
    PoolStats,
    ScoringFacts,
    Vector,
)
from tests.unit import test_eligibility_v4 as fx

CONFIG = load_matching_config()
PINNED = content_policy.ENCODER_REVISION
ENGINE = PairEngine()
RUN = "11111111-1111-4111-8111-111111111111"


def vec(*head: float, revision: str = PINNED, version: str = "v1") -> Vector:
    """A 384-d vector that starts with ``head`` (the rest zeros)."""
    return Vector([*head, *([0.0] * (384 - len(head)))], revision, version, uuid4())


def angle(cos: float) -> tuple[float, float]:
    return cos, math.sqrt(1 - cos * cos)


CAMPAIGN_VEC = vec(1.0, 0.0)


def creator(**kw) -> rules.CreatorFacts:
    base = dict(
        accounts=[rules.Account("INSTAGRAM", 30_000, id=uuid4(), snapshot_id=uuid4(),
                                engagement_rate=0.04)],
        categories=["food"], max_campaigns_month=4,
    )
    return fx.creator(**{**base, **kw})


def campaign(**kw) -> rules.CampaignFacts:
    base = dict(objective="LAUNCH", preferred_categories=["food_and_cooking"])
    return fx.full_campaign(**{**base, **kw})


def scoring(cos: float | None = 0.86, **kw) -> ScoringFacts:
    base = dict(campaign_vector=CAMPAIGN_VEC,
                creator_vector=None if cos is None else vec(*angle(cos)),
                creator_categories=["food"], preferred_categories=["food_and_cooking"])
    return ScoringFacts(**{**base, **kw})


POOL = PoolStats.build(
    [fx.creator(accounts=[rules.Account("INSTAGRAM", n, engagement_rate=er)])
     for n, er in ((12_000, 0.02), (20_000, 0.03), (30_000, 0.04), (60_000, 0.05),
                   (90_000, 0.06))],
    ["INSTAGRAM"])


def score(k=None, c=None, s=None, pool=POOL, config=CONFIG):
    return ENGINE.score(PairInput(rules.PairFacts(k or creator(), c or campaign()),
                                  s or scoring()), config, pool, run_id=RUN)


def feature(result, side: str, name: str):
    return next(f for f in getattr(result.components, side) if f.name == name)


# ---- sums, determinism ---------------------------------------------------------------------


def test_contributions_sum_exactly_to_sb_and_sc_and_sr_is_the_harmonic_mean():
    result = score()
    brand, mine = result.components.brand, result.components.creator
    assert abs(math.fsum(f.contribution for f in brand) - result.brand_side_score) < 1e-12
    assert abs(math.fsum(f.contribution for f in mine) - result.creator_side_score) < 1e-12
    assert all(f.contribution == f.weight * f.value for f in brand + mine)
    sb, sc = result.brand_side_score, result.creator_side_score
    assert result.reciprocal_score == pytest.approx(2 * sb * sc / (sb + sc), abs=1e-15)
    assert 0 < result.reciprocal_score <= min(1.0, max(sb, sc))
    assert abs(math.fsum(f.weight for f in brand) - 1) < 1e-9
    assert abs(math.fsum(f.weight for f in mine) - 1) < 1e-9
    assert [f.name for f in brand] == list(CONFIG.scoring.brand_side["LAUNCH"])
    assert [f.name for f in mine] == list(CONFIG.scoring.creator_side)
    assert "audience" not in {f.name for f in brand + mine}


def test_the_same_facts_give_the_same_result():
    k, c, s = creator(), campaign(), scoring()
    first, second = score(k, c, s), score(k, c, s)
    assert first == second
    assert first.model_dump_json() == second.model_dump_json()
    assert [e.id for e in first.evidence] == [e.id for e in second.evidence]  # stable ids


# ---- features ------------------------------------------------------------------------------


def test_profile_similarity_is_rescaled_from_the_config_and_feeds_content_fit():
    scale = CONFIG.scoring.similarity_rescale
    result = score(s=scoring(0.86))
    content = feature(result, "brand", "content_fit")
    assert content.raw == pytest.approx(0.86)
    assert content.value == pytest.approx((0.86 - scale.low) / (scale.high - scale.low))
    assert result.semantic_score == pytest.approx(content.value)
    assert result.components.content["used"] is False
    assert result.components.content["reason"] == "models not active"
    assert score(s=scoring(0.99)).semantic_score == 1.0
    assert score(s=scoring(0.40)).semantic_score == 0.0
    proof = next(e for e in result.evidence if e.kind == "SEMANTIC")
    assert proof.source_table == "creator_representations" and proof.id in content.evidence_ids


def test_a_vector_of_another_encoder_revision_counts_as_missing():
    old = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    for s in (scoring(creator_vector=vec(*angle(0.9), revision=old)),
              scoring(campaign_vector=vec(1.0, revision=old)),
              scoring(None)):
        content = feature(score(s=s), "brand", "content_fit")
        assert (content.value, content.confidence, content.raw) == (0.5, 0.0, None)
    stale = feature(score(s=scoring(creator_vector=vec(*angle(0.9), revision=old))),
                    "brand", "content_fit")
    assert "another revision is stored" in stale.note


def test_category_fit_uses_taxonomy_ids_and_the_config_relatedness():
    fit = lambda **kw: feature(score(**kw), "brand", "category_fit")  # noqa: E731
    assert fit().value == 1.0  # "food" and food_and_cooking are the same category
    yoga, fitness = ("health_and_wellness__yoga_and_meditation",
                     "health_and_wellness__fitness_and_workouts")
    sibling = fit(c=campaign(category=yoga, preferred_categories=[]),
                  s=scoring(creator_categories=[fitness], preferred_categories=[]))
    assert sibling.value == CONFIG.scoring.category_relatedness.sibling_subcategories == 0.7
    other = fit(s=scoring(creator_categories=["travel"]))
    assert (other.value, other.confidence) == (0.0, 1.0)
    # two wanted categories, one made: the average of the best match for each
    half = fit(c=campaign(category="food_and_cooking", preferred_categories=["travel"]),
               s=scoring(creator_categories=["food"], preferred_categories=["travel"]))
    assert half.value == 0.5
    none = fit(s=scoring(creator_categories=["Astrology"]))
    assert (none.value, none.confidence) == (0.5, 0.0)


def test_reach_and_engagement_are_percentiles_within_the_pool():
    result = score()  # 30,000 followers: the middle of five; 0.04 the middle of its band
    reach, engagement = feature(result, "brand", "reach_fit"), feature(result, "brand", "engagement")
    assert (reach.raw, reach.value) == (30_000.0, 0.5)
    assert engagement.raw == 0.04 and 0 < engagement.value < 1
    top = score(k=creator(accounts=[rules.Account("INSTAGRAM", 95_000, engagement_rate=0.09)]))
    assert feature(top, "brand", "reach_fit").value == 1.0
    assert feature(top, "brand", "engagement").value == 1.0
    assert PoolStats().followers_percentile(10) is None
    proof = next(e for e in result.evidence if e.kind == "REACH")
    assert proof.source_table == "social_metric_snapshots" and proof.source == "public"


def test_budget_fit_and_pay_fit_follow_the_stretch_policy():
    within = score()
    assert feature(within, "brand", "budget_fit").value == 1.0
    assert feature(within, "creator", "pay_fit").value == 1.0
    assert within.components.price.band == "WITHIN_BUDGET"
    above = score(c=campaign(max_rate_inr=Decimal(5_000)))  # ask 8,000, limit 15,000
    fit = feature(above, "brand", "budget_fit")
    assert 0.5 < fit.value < 1.0 and feature(above, "creator", "pay_fit").value == fit.value
    price = above.components.price
    assert (price.band, price.ask, price.budget, price.limit, price.overrun_inr) == (
        "ABOVE_BUDGET", 8000.0, 5000.0, 15000.0, 3000.0)
    assert above.status == "REVIEW" and above.scored
    none = feature(score(c=campaign(max_rate_inr=None)), "brand", "budget_fit")
    assert (none.value, none.confidence, none.note) == (0.5, 0.0, "no budget set")


def test_creator_side_features():
    f = lambda name, **kw: feature(score(**kw), "creator", name)  # noqa: E731
    assert f("deal_model_fit").value == 1.0
    assert f("deal_model_fit", k=creator(preferred_models=["BARTER"])).value == 0.0
    stated_none = f("deal_model_fit", k=creator(preferred_models=[]))
    assert (stated_none.value, stated_none.confidence) == (0.5, 1.0)
    assert f("deal_model_fit", c=campaign(collaboration_model=None)).confidence == 0.0
    # workload: 1 - active / limit
    busy = rules.Deal(uuid4(), "ACTIVE", date(2027, 4, 1), date(2027, 4, 9))
    assert f("workload_fit", k=creator(deals=[busy])).value == 0.75
    assert f("workload_fit", k=creator(max_campaigns_month=None)).confidence == 0.0
    # values_fit: no values vector exists; the prior, marked "not available", whatever is given
    for s_ in (scoring(), scoring(values_similarity=0.92)):
        values = f("values_fit", s=s_)
        assert (values.value, values.confidence, values.note) == (0.5, 0.0, "not available")
    assert f("brand_pref").value == 1.0


def test_rules_fit_comes_from_r11_with_the_config_values():
    f = lambda **kw: feature(score(**kw), "creator", "rules_fit")  # noqa: E731
    values = CONFIG.scoring.rules_fit
    assert (values.r11_pass, values.r11_review) == (1.0, 0.5)
    hers = ["no before/after weight-loss claims", "script approval stays with the creator"]
    # R11 passes: no conflict is 1.0, whether or not her restrictions repeat the brand's
    agree = campaign(mandatory_constraints=["no before/after transformation claims",
                                            "content must be original"])
    passing = f(k=creator(content_restrictions=hers), c=agree)
    assert (passing.value, passing.confidence, passing.raw) == (1.0, 1.0, "PASS")
    unrelated = f(k=creator(content_restrictions=hers),
                  c=campaign(mandatory_constraints=["must use the unique tracking link"]))
    assert unrelated.value == 1.0
    assert f(c=agree).value == 1.0  # she stated no restrictions: R11 passes
    # R11 asks for a review: 0.5
    clash = campaign(mandatory_constraints=["script approved by the brand before posting"])
    review = f(k=creator(content_restrictions=hers), c=clash)
    assert (review.value, review.confidence, review.raw) == (0.5, 1.0, "REVIEW")
    # the brand set no rules: R11 is SKIPPED and rules_fit is missing
    skipped = f(k=creator(content_restrictions=hers))
    assert (skipped.value, skipped.confidence) == (0.5, 0.0)


def test_category_pref_is_the_best_of_her_accepted_and_her_own_categories():
    f = lambda **kw: feature(score(**kw), "creator", "category_pref")  # noqa: E731
    food = dict(c=campaign(category="food_and_cooking", preferred_categories=[]))
    # her accepted words through preference_crosswalk.json
    accepted = f(s=scoring(creator_categories=[], accepted_categories=["Food & Beverages"]), **food)
    assert (accepted.value, accepted.confidence) == (1.0, 1.0)
    assert "accepted" in accepted.note
    # a related subcategory under the same category: 0.7 from the config
    kitchen = f(s=scoring(creator_categories=[], accepted_categories=["Restaurants & Cafes"]),
                c=campaign(category="food_and_cooking__recipes", preferred_categories=[]))
    assert kitchen.value == CONFIG.scoring.category_relatedness.sibling_subcategories
    # or her own content, whichever is closer
    own = f(s=scoring(creator_categories=["food"], accepted_categories=["Airlines"]), **food)
    assert own.value == 1.0 and "own content" in own.note
    neither = f(s=scoring(creator_categories=["travel"], accepted_categories=["Airlines"]), **food)
    assert (neither.value, neither.confidence) == (0.0, 1.0)
    # a word that maps to several ids: the closest one counts
    ott = f(s=scoring(creator_categories=[], accepted_categories=["Entertainment & OTT"]),
            c=campaign(category="comedy", preferred_categories=[]))
    assert ott.value == 1.0
    # words that don't map cleanly are missing when nothing else is known
    for words in (["Organic & Natural"], ["Pet Care", "Sustainable Products"], ["Space travel"]):
        unmapped = f(s=scoring(creator_categories=[], accepted_categories=words), **food)
        assert (unmapped.value, unmapped.confidence) == (0.5, 0.0), words
        assert "don't map" in unmapped.note
    # ... and are named in the note when another reading exists
    mixed = f(s=scoring(creator_categories=["food"], accepted_categories=["Pet Care"]), **food)
    assert mixed.value == 1.0 and "unmapped: Pet Care" in mixed.note
    # nothing to compare on the campaign side: missing; the product category stands in
    assert f(c=campaign(category=None, preferred_categories=[])).confidence == 0.0
    product = f(c=campaign(category=None, product_category="food", preferred_categories=[]),
                s=scoring(creator_categories=["food"]))
    assert (product.value, product.confidence) == (1.0, 1.0)


# ---- missing data

# ---- missing data --------------------------------------------------------------------------


def test_missing_features_take_the_prior_and_never_move_another_weight():
    full = score(s=scoring(accepted_categories=["food_and_cooking"], values_similarity=0.9))
    bare = score(k=creator(accounts=[rules.Account("INSTAGRAM", None)], max_campaigns_month=None),
                 c=campaign(max_rate_inr=None, collaboration_model=None),
                 s=scoring(None, creator_categories=[]))
    for side in ("brand", "creator"):
        assert [(f.name, f.weight) for f in getattr(full.components, side)] == [
            (f.name, f.weight) for f in getattr(bare.components, side)]
    missing = {f.name: f for f in bare.components.brand + bare.components.creator
               if f.confidence == 0}
    assert set(missing) == {
        "content_fit", "category_fit", "reach_fit", "engagement", "cluster_engagement",
        "authenticity", "budget_fit", "category_pref", "pay_fit", "deal_model_fit", "rules_fit",
        "values_fit", "workload_fit"}  # rules_fit: the brand set no content rules (R11 SKIPPED)
    assert all(f.value == 0.5 and f.contribution == f.weight * 0.5 for f in missing.values())
    # coverage = sum of weight x confidence
    assert bare.components.coverage.brand == 0.0
    assert bare.components.coverage.creator == pytest.approx(0.05)  # brand_pref only
    assert feature(bare, "creator", "rules_fit").confidence == 0.0
    brand = full.components.brand
    assert full.components.coverage.brand == pytest.approx(
        math.fsum(f.weight for f in brand if f.confidence == 1))
    assert full.components.coverage.creator > bare.components.coverage.creator
    assert abs(math.fsum(f.contribution for f in bare.components.brand)
               - bare.brand_side_score) < 1e-12


# ---- content path --------------------------------------------------------------------------


def content(**kw) -> ContentSignals:
    food = ClusterSignal("food_and_cooking", 0.6, vec(*angle(0.90)), "food_and_cooking",
                         {"lift": 2.0, "median_er": 0.08, "posts_with_counts": 9},
                         ("p1", "p2"), uuid4())
    yoga = ClusterSignal("health_and_wellness", 0.3, vec(*angle(0.75)), "health_and_wellness",
                         {"lift": 0.5}, (), uuid4())
    base = dict(category_shares={"food_and_cooking": 0.6, "health_and_wellness": 0.3},
                sponsored_share=0.2, clusters=[food, yoga], model_ids=["m1", "m2", "m3"])
    return ContentSignals(**{**base, **kw})


def test_content_signals_are_off_while_any_model_is_a_candidate():
    result = score(s=scoring(content=None, content_reason="models not active"))
    block = result.components.content
    assert (block["used"], block["reason"]) == (False, "models not active")
    assert "best_cluster" not in block
    for name in ("cluster_engagement", "authenticity"):
        off = feature(result, "brand", name)
        assert (off.value, off.confidence, off.note) == (0.5, 0.0, "models not active")
    assert result.components.versions.content_model_ids == []
    assert not [e for e in result.evidence if e.kind == "CLUSTER"]


def test_content_signals_are_used_when_all_models_are_active():
    result = score(s=scoring(0.80, content=content()))
    block = result.components.content
    assert block["used"] is True and block["best_cluster"] == "food_and_cooking"
    assert block["best_cluster_similarity"] == pytest.approx(0.90)
    assert block["category_share"] == 0.6 and block["exemplar_item_ids"] == ["p1", "p2"]
    weights, scale = CONFIG.scoring.content_fit, CONFIG.scoring.similarity_rescale
    rescale = lambda x: (x - scale.low) / (scale.high - scale.low)  # noqa: E731
    expected = (weights.best_cluster * rescale(0.90) * 1.0  # share 0.6 is not damped
                + weights.profile_sim * rescale(0.80) + weights.category_share * 0.6
                + weights.intent_fit * 0.5)  # the fixture has no intent shares: the prior
    fit = feature(result, "brand", "content_fit")
    # the fixture has no intent shares: that 0.10 of the formula is the prior
    assert fit.value == pytest.approx(expected) and fit.confidence == pytest.approx(0.9)
    engagement = feature(result, "brand", "cluster_engagement")
    assert (engagement.raw, engagement.value) == (2.0, 0.8)  # lift 2.0 -> 0.8
    assert pe.lift_value(1.0) == 0.5
    assert feature(result, "brand", "authenticity").value == 1.0  # 20 % sponsored is tolerated
    assert result.components.versions.content_model_ids == ["m1", "m2", "m3"]
    cluster = next(e for e in result.evidence if e.kind == "CLUSTER")
    assert cluster.source_table == "creator_content_clusters" and cluster.id in fit.evidence_ids
    # a cluster vector of another encoder revision is not used
    stale = replace(content().clusters[0],
                    vector=vec(*angle(0.90), revision="614241f622f53c4eeff9890bdc4f31cfecc418b3"))
    other = score(s=scoring(0.80, content=content(clusters=[stale, content().clusters[1]])))
    assert other.components.content["best_cluster"] == "health_and_wellness"
    # no engagement figures for the best area (fewer than 3 posts with counts): missing
    bare = replace(content().clusters[0], engagement=None)
    quiet = score(s=scoring(0.80, content=content(clusters=[bare])))
    assert feature(quiet, "brand", "cluster_engagement").confidence == 0.0
    ads = score(s=scoring(0.80, content=content(sponsored_share=1.0)))
    assert feature(ads, "brand", "authenticity").value == 0.7


# ---- gate ----------------------------------------------------------------------------------


def test_gate_pass_and_below_with_demote_and_badge():
    passing = score(s=scoring(accepted_categories=["food_and_cooking"]))
    assert passing.creator_side_score >= 0.5
    assert passing.components.gate.model_dump() == {
        "threshold": 0.5, "state": "PASS", "discover": None, "opportunities": None}
    refusing = score(k=creator(preferred_models=["BARTER"], max_campaigns_month=1,
                               deals=[rules.Deal(uuid4(), "ACTIVE", date(2027, 4, 1),
                                                 date(2027, 4, 9))]),
                     c=campaign(max_rate_inr=Decimal(3_000)),
                     s=scoring(creator_categories=["travel"], accepted_categories=["Airlines"]))
    assert refusing.scored and refusing.creator_side_score < 0.5
    assert refusing.components.gate.model_dump() == {
        "threshold": 0.5, "state": "BELOW", "discover": "badge", "opportunities": "demote"}
    # exactly at the threshold passes
    edge = CONFIG.model_copy(update={"gate": CONFIG.gate.model_copy(
        update={"creator_side_gate": passing.creator_side_score})})
    assert score(s=scoring(accepted_categories=["food_and_cooking"]), config=edge
                 ).components.gate.state == "PASS"


# ---- objectives ----------------------------------------------------------------------------


@pytest.mark.parametrize("objective", [o.value for o in CampaignObjective])
def test_objective_weights_are_picked_for_each_enum_value(objective):
    result = score(c=campaign(objective=objective))
    assert result.objective == objective
    assert {f.name: f.weight for f in result.components.brand} == CONFIG.scoring.brand_side[
        objective]
    # the creator side is the same for every objective
    assert {f.name: f.weight for f in result.components.creator} == dict(CONFIG.scoring.creator_side)


def test_objectives_change_sb_but_not_sc_and_a_missing_one_is_awareness():
    by = {o.value: score(c=campaign(objective=o.value)) for o in CampaignObjective}
    assert len({round(r.brand_side_score, 12) for r in by.values()}) > 1
    assert len({r.creator_side_score for r in by.values()}) == 1
    assert feature(by["CONTENT"], "brand", "reach_fit").contribution == 0.0  # weight 0
    for missing in (None, "CONSIDERATION", "virality"):
        assert score(c=campaign(objective=missing)).objective == "AWARENESS"


# ---- status, rules, info, versions ---------------------------------------------------------


def test_review_pairs_are_scored_and_excluded_pairs_are_not():
    review = score(k=creator(preferred_models=["BARTER"]))
    assert (review.status, review.eligibility_status, review.scored) == (
        "REVIEW", "REVIEW_REQUIRED", True)
    assert review.components.rules["REVIEW"] == ["DEAL_MODEL"]
    excluded = score(k=creator(country_code="AE", city="Dubai"))
    assert (excluded.status, excluded.eligibility_status, excluded.scored) == (
        "EXCLUDED", "FAIL", False)
    assert excluded.brand_side_score is excluded.creator_side_score is None
    assert excluded.reciprocal_score is None
    assert excluded.components.brand == [] and excluded.components.gate is None
    assert excluded.components.rules["FAIL"] == ["GEOGRAPHY"]
    assert excluded.components.versions.run_id == RUN


def test_info_notes_are_carried_but_never_change_a_score():
    here, away = creator(city="Pune"), creator(city="Chennai")
    inside, outside = score(k=here), score(k=away)
    assert inside.components.info == []
    [note] = outside.components.info
    assert (note["rule"], note["type"], note["text"]) == (
        "GEOGRAPHY", "info", "Creator based outside the target area")
    assert note["evidence_id"] in {e.id for e in outside.evidence if e.kind == "INFO"}
    assert outside.status == "ELIGIBLE"
    for side in ("brand", "creator"):
        assert [(f.name, f.value, f.contribution) for f in getattr(inside.components, side)] == [
            (f.name, f.value, f.contribution) for f in getattr(outside.components, side)]
    assert (inside.brand_side_score, inside.creator_side_score) == (
        outside.brand_side_score, outside.creator_side_score)


def test_oauth_status_never_changes_a_score():
    account = dict(platform="INSTAGRAM", followers=30_000, engagement_rate=0.04)
    public = score(k=creator(accounts=[rules.Account(verified=False, **account)]))
    oauth = score(k=creator(accounts=[rules.Account(verified=True, **account)]))
    for name in ("brand_side_score", "creator_side_score", "reciprocal_score"):
        assert getattr(public, name) == getattr(oauth, name)
    assert public.components.rules == oauth.components.rules
    sources = lambda r: {e.source for e in r.evidence if e.kind in ("ACCOUNT", "REACH")}  # noqa: E731
    assert (sources(public), sources(oauth)) == ({"public"}, {"oauth"})


def test_every_score_records_both_config_hashes_and_the_encoder_revision():
    versions = score().components.versions
    assert versions.rule == "eligibility-v4" and versions.scoring == "scoring-v1"
    assert versions.rule_config_sha256 == CONFIG.files["eligibility"].sha256
    assert versions.scoring_config_sha256 == CONFIG.files["scoring"].sha256
    assert len(versions.rule_config_sha256) == len(versions.scoring_config_sha256) == 64
    assert versions.encoder_revision == PINNED == "fd1525a9fd15316a2d503bf26ab031a61d056e98"
    assert versions.encoder == "intfloat/multilingual-e5-small@fd1525a9"
    assert (versions.feature, versions.gate, versions.run_id) == ("feat-v2", "gate-v1", RUN)
    assert (versions.budget, versions.followers) == ("budget_stretch_v2", "follower_floor_v1")
    assert versions.campaign_representation_version == "v1"


def test_components_follow_the_contract_and_are_json():
    data = json.loads(score(s=scoring(0.86, content=content())).components.model_dump_json())
    assert set(data) == {"versions", "brand", "creator", "coverage", "gate", "price", "rules",
                         "content", "info"}
    assert set(data["brand"][0]) == {"name", "raw", "value", "weight", "contribution",
                                     "confidence", "evidence_ids", "note"}
    assert set(data["rules"]) == {"PASS", "REVIEW", "FAIL", "SKIPPED"}
    assert set(data["coverage"]) == {"brand", "creator"} and data["gate"]["state"] in (
        "PASS", "BELOW")
    assert set(data["price"]) == {"band", "ask", "budget", "limit", "overrun_inr", "overrun_pct",
                                  "strict"}
    for item in score().evidence:
        assert UUID(item.id) and (item.source_id is None or isinstance(item.source_id, UUID))


# ---- intent (Phase 6b) ---------------------------------------------------------------------

INTENT = CONFIG.scoring.intent


def test_wanted_intents_come_from_the_objective_and_the_brief_words():
    sales, words = pe.wanted_intents("SALES", None, INTENT)
    assert sales == pytest.approx({"inform": 0.4, "teach": 0.3, "share_experience": 0.3})
    assert words == {}
    for unknown in (None, "CONSIDERATION", "virality"):
        assert pe.wanted_intents(unknown, None, INTENT)[0] == pytest.approx(
            INTENT.objectives["AWARENESS"])
    # a word found adds 0.3 to its intent, once, then the distribution is renormalised
    brief = "A quick RECIPE tutorial and an honest review. Recipes only, no skits."
    wanted, words = pe.wanted_intents("SALES", brief, INTENT)
    assert words == {"teach": ["tutorial", "RECIPE", "Recipes"], "inform": ["review"],
                     "entertain": ["skits"]}
    total = 1.0 + 3 * 0.3
    assert wanted == pytest.approx({"inform": 0.7 / total, "teach": 0.6 / total,
                                    "share_experience": 0.3 / total, "entertain": 0.3 / total})
    assert math.fsum(wanted.values()) == pytest.approx(1.0)
    # whole words only, and multi-word phrases
    assert pe.wanted_intents("SALES", "Our reviewer's preview of the specification", INTENT)[1] == {}
    assert pe.wanted_intents("SALES", "A day in the life of a baker, plus a poll", INTENT)[1] == {
        "share_experience": ["day in the life"], "engage": ["poll"]}


def test_histogram_intersection():
    wanted = {"inform": 0.4, "teach": 0.3, "share_experience": 0.3}
    assert pe.intent_overlap(wanted, wanted) == pytest.approx(1.0)
    assert pe.intent_overlap(wanted, {"entertain": 1.0}) == 0.0
    assert pe.intent_overlap(wanted, {"inform": 0.5, "entertain": 0.5}) == pytest.approx(0.4)
    assert pe.intent_overlap(wanted, {"inform": 0.2, "teach": 0.2, "inspire": 0.6}) == (
        pytest.approx(0.4))
    assert pe.intent_overlap({}, {"inform": 1.0}) == 0.0


def test_creator_intent_shares_leave_unclear_out_and_need_three_posts():
    shares = {"teach": 0.3, "inform": 0.3, "unclear": 0.4}
    assert pe.creator_intents(content(intent_shares=shares, intent_posts=5), INTENT) == (
        pytest.approx({"teach": 0.5, "inform": 0.5}))
    assert pe.creator_intents(content(intent_shares=shares, intent_posts=2), INTENT) is None
    assert pe.creator_intents(content(intent_shares={}, intent_posts=9), INTENT) is None
    assert pe.creator_intents(content(intent_shares={"unclear": 1.0}, intent_posts=9),
                              INTENT) is None
    assert pe.creator_intents(None, INTENT) is None


def test_intent_changes_content_fit_only_with_active_models():
    sales = campaign(objective="SALES", brief="Unboxing and a full review of the new whey.")
    teacher = {"teach": 0.8, "share_experience": 0.2}
    reviewer = {"inform": 0.9, "teach": 0.1}
    base = feature(score(c=sales, s=scoring(0.80, content=content())), "brand", "content_fit")
    fits = {}
    for name, shares in (("teacher", teacher), ("reviewer", reviewer)):
        result = score(c=sales, s=scoring(0.80, content=content(intent_shares=shares,
                                                                intent_posts=12)))
        intent = result.components.content["intent"]
        wanted, _ = pe.wanted_intents("SALES", sales.brief, INTENT)
        assert intent["wanted"] == pytest.approx(wanted)
        assert intent["words_found"] == {"inform": ["review", "Unboxing"]}
        assert intent["intent_fit"] == pytest.approx(pe.intent_overlap(wanted, shares))
        assert (intent["used"], intent["confidence"]) == (True, 1.0)
        fit = feature(result, "brand", "content_fit")
        # content_fit moves by exactly 0.10 x (intent_fit - prior)
        assert fit.value == pytest.approx(
            base.value + CONFIG.scoring.content_fit.intent_fit * (intent["intent_fit"] - 0.5))
        fits[name] = fit.value
    assert fits["reviewer"] > fits["teacher"]  # a review brief prefers the reviewer
    # fewer than 3 posts with an intent: the prior, confidence 0
    thin = score(c=sales, s=scoring(0.80, content=content(intent_shares=reviewer, intent_posts=2)))
    assert feature(thin, "brand", "content_fit").value == pytest.approx(base.value)
    assert thin.components.content["intent"]["confidence"] == 0.0


def test_a_missing_intent_lowers_content_fit_confidence_and_coverage_not_the_score():
    sales = campaign(objective="SALES", brief="A full review of the new whey.")
    weight = CONFIG.scoring.content_fit.intent_fit  # 0.10, read from scoring-v1.yaml
    known = score(c=sales, s=scoring(0.80, content=content(
        intent_shares={"inform": 1.0}, intent_posts=9)))
    missing = score(c=sales, s=scoring(0.80, content=content(intent_shares=None)))
    thin = score(c=sales, s=scoring(0.80, content=content(
        intent_shares={"inform": 1.0}, intent_posts=2)))
    assert feature(known, "brand", "content_fit").confidence == 1.0
    for result in (missing, thin):
        fit = feature(result, "brand", "content_fit")
        assert fit.confidence == pytest.approx(1.0 - weight) == pytest.approx(0.9)
        # coverage = sum of weight x confidence: content_fit counts for 0.9 of its weight
        brand = result.components.brand
        assert result.components.coverage.brand == pytest.approx(
            math.fsum(f.weight * f.confidence for f in brand))
        assert known.components.coverage.brand - result.components.coverage.brand == (
            pytest.approx(fit.weight * weight))
    # the score is what the prior gives: unchanged by the confidence
    assert feature(missing, "brand", "content_fit").value == pytest.approx(
        feature(thin, "brand", "content_fit").value)
    # with the models not active content_fit is the profile similarity alone, confidence 1
    assert feature(score(c=sales, s=scoring(0.80)), "brand", "content_fit").confidence == 1.0


def test_with_models_inactive_intent_is_shown_but_never_scored():
    sales = campaign(objective="SALES", brief="Unboxing and a full review of the new whey.")
    plain = score(c=sales, s=scoring(0.80))
    other = score(c=campaign(objective="SALES", brief="Skits and comedy only"), s=scoring(0.80))
    intent = plain.components.content["intent"]
    assert (intent["used"], intent["creator_shares"], intent["intent_fit"], intent["value"]) == (
        False, None, None, None)
    assert intent["note"] == "models not active" and intent["words_found"]
    # content_fit is the profile similarity alone, whatever the brief says
    for result in (plain, other):
        fit = feature(result, "brand", "content_fit")
        assert fit.value == result.semantic_score
    assert plain.brand_side_score == other.brand_side_score
    assert plain.reciprocal_score == other.reciprocal_score


# ---- profiling sub-timers ------------------------------------------------------------------


def test_a_stage_clock_never_changes_a_result_and_laps_each_stage_once():
    from app.core.profiling import StageClock

    k, c, s = creator(), campaign(), scoring()
    clock = StageClock()
    timed = ENGINE.score(PairInput(rules.PairFacts(k, c), s), CONFIG, POOL, run_id=RUN,
                         clock=clock)
    assert timed.model_dump_json() == score(k, c, s).model_dump_json()
    assert clock.counts == {"rules": 1, "features": 1, "weighted_sum": 1}
    excluded = creator(country_code="AE", city="Dubai")
    ENGINE.score(PairInput(rules.PairFacts(excluded, c), s), CONFIG, POOL, run_id=RUN,
                 clock=clock)
    assert clock.counts == {"rules": 2, "features": 1, "weighted_sum": 1, "excluded": 1}
    attrs = clock.attrs()
    assert attrs["rules_n"] == 2 and all(attrs[f"{b}_s"] >= 0 for b in clock.totals)


def test_stage_clock_is_off_without_timers():
    from app.core.profiling import stage_clock

    with stage_clock(None) as clock:
        assert clock is None


# ---- T5_BRIEF_ONCE: the brief's intents computed once per campaign --------------------------


def test_precomputed_intents_give_the_same_result_without_reading_the_brief(monkeypatch):
    k, c, s = creator(), campaign(), scoring()
    c = replace(c, brief="A how-to tutorial and an unboxing review, plus a giveaway poll.")
    plain = score(k, c, s)
    wanted = pe.wanted_intents(c.objective, c.brief, CONFIG.scoring.intent)
    before = (dict(wanted[0]), {key: list(v) for key, v in wanted[1].items()})
    assert wanted[1], "the brief names at least one intent word"

    def no_brief(*args, **kwargs):
        raise AssertionError("the brief must not be read when intents are passed in")

    monkeypatch.setattr(pe, "wanted_intents", no_brief)
    passed = ENGINE.score(PairInput(rules.PairFacts(k, c), s), CONFIG, POOL, run_id=RUN,
                          wanted=wanted)
    assert passed.model_dump_json() == plain.model_dump_json()
    # each pair gets its own copies: changing one result never touches the shared value
    passed.components.content["intent"]["wanted"].clear()
    passed.components.content["intent"]["words_found"].clear()
    assert wanted == before
