"""DiscoveryService and the Matching v3.1 endpoints on an in-memory SQLite database (Phase 7):
generate / refresh in one transaction with run_id and versions, the same pair scored the same in
both directions, totals over the full set, exclusions with a recovery suggestion, the role-shaped
match detail, the shortlist check, Opportunities from stored rows, staleness, owner checks (404)
and the flag (off = today's behaviour).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.deps import get_current_user
from app.api.v1.endpoints import matching as matching_endpoints
from app.api.v1.endpoints import search as search_endpoints
from app.core import content_policy
from app.core.config import settings
from app.core.matching.config import load_matching_config
from app.database.session import get_db
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.creator_representation import CreatorRepresentation
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import DataProvenance, UserRole
from app.models.match_evidence import MatchEvidence
from app.models.match_run import MatchCampaignSummary, MatchRun
from app.models.match_score import MatchScore
from app.models.search_representation import CampaignRepresentation
from app.models.social_account import SocialAccount
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND, MatchRepository
from app.schemas.search import OpportunityResponse
from app.services import discovery
from app.services.discovery import DiscoveryNotFound, DiscoveryService
from tests.unit import test_eligibility_service as v3
from tests.unit import test_match_repo as repo_tests

db = repo_tests.db
CONFIG = load_matching_config()
PINNED = content_policy.ENCODER_REVISION


def vector(*head: float) -> list[float]:
    return [*head, *([0.0] * (384 - len(head)))]


def as_user(profile_user_id: UUID, role: UserRole) -> User:
    return User(id=profile_user_id, roles=[UserRoleRow(role=role)])


def world(db, *, rates=(7000, 7000, 7000), budget_max=None):
    """One published campaign of a discoverable brand, three creators who fit, one who is only
    over the budget (R5) and one in another country (R1), with vectors of the pinned encoder."""
    campaign = v3.campaign(db)
    brand = db.get(BrandProfile, campaign.brand_profile_id)
    brand.is_discoverable, brand.status = True, "PUBLISHED"
    campaign.budget_max = budget_max
    requirements = db.get(CampaignRequirement, campaign.id)
    requirements.collaboration_model = "PAID"
    fits = [v3.creator(db, f"fit{i}", rates=[("INSTAGRAM", "REEL", rate)],
                       followers=30_000 + 1000 * i) for i, rate in enumerate(rates)]
    pricey = v3.creator(db, "pricey", rates=[("INSTAGRAM", "REEL", 900_000)])
    abroad = v3.creator(db, "abroad")
    abroad.country_code, abroad.city = "AE", "Dubai"
    db.add(CampaignRepresentation(
        campaign_id=campaign.id, embedding=vector(1.0), source_text="t", source_hash="h",
        encoder_name="e5", encoder_revision=PINNED, recipe_version="v",
        embedding_role="passage", representation_version="camp-v1", is_current=True))
    for i, person in enumerate([*fits, pricey, abroad]):
        cos = 0.9 - 0.02 * i
        db.add(CreatorRepresentation(
            creator_id=person.id, representation_version="1", encoder_name="e5",
            encoder_revision=PINNED, recipe_version="v", embedding_role="passage",
            overall_embedding=vector(cos, (1 - cos * cos) ** 0.5), is_current=True))
    db.commit()
    return campaign, brand, fits, pricey, abroad


def owner(db, campaign) -> User:
    return as_user(db.get(BrandProfile, campaign.brand_profile_id).user_id, UserRole.BRAND)


def count(db, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where))


# ---- generate ------------------------------------------------------------------------------


def test_generate_stores_the_set_with_run_id_versions_and_evidence(db):
    campaign, _, fits, pricey, abroad = world(db)
    service = DiscoveryService(db)
    result = service.generate_for_campaign(campaign.id, owner(db, campaign))
    counts = result.counts
    assert (counts.candidates, counts.eligible + counts.review, counts.excluded) == (5, 3, 2)
    assert counts.excluded_by_rule == {"BUDGET": 1, "GEOGRAPHY": 1}
    assert counts.written["scores"] == 3 == count(db, MatchScore)
    # 0020: no exclusion or evidence rows; the evidence is one compact list per row
    assert counts.written["exclusions"] == 0 == count(db, EligibilityExclusion)
    assert count(db, MatchEvidence) == 0
    assert counts.written["evidence"] == sum(
        len(r.evidence) for r in db.scalars(select(MatchScore))) > 0
    summary = db.get(MatchCampaignSummary, campaign.id)
    assert summary.counts["excluded_by_rule"] == {"BUDGET": 1, "GEOGRAPHY": 1}
    assert summary.counts["stored"] == 3 and str(summary.run_id) == result.run_id
    rows = list(db.scalars(select(MatchScore).order_by(MatchScore.final_rank)))
    assert [r.final_rank for r in rows] == [1, 2, 3]
    assert {r.creator_id for r in rows} == {f.id for f in fits}  # excluded pairs are not scored
    assert all(r.direction == BRAND_TO_CREATOR for r in rows)
    for row in rows:
        assert "versions" not in row.components  # once per run, in match_runs
        versions = db.get(MatchRun, row.run_id).versions
        assert versions["run_id"] == result.run_id
        assert versions["rule_config_sha256"] == CONFIG.files["eligibility"].sha256
        assert versions["scoring_config_sha256"] == CONFIG.files["scoring"].sha256
        assert versions["encoder_revision"] == PINNED
        assert row.model_version == "scoring-v1" and row.feature_version == "feat-v2"
        assert row.representation_version == "camp-v1"
        # the components' evidence ids point at the row's stored evidence
        stored = {UUID(e["i"]) for e in row.evidence}
        referenced = {UUID(i) for f in row.components["brand"] + row.components["creator"]
                      for i in f["evidence_ids"]}
        assert referenced and referenced <= stored
    # who was left out, and why (E03): the summary's list, the detail from the same rules
    page = service.exclusions(campaign.id, owner(db, campaign), outcome="FAIL")
    assert {(e.creator_id, e.rule) for e in page.items} == {
        (pricey.id, "BUDGET"), (abroad.id, "GEOGRAPHY")}
    # a second run replaces the set, with a new run id
    again = service.generate_for_campaign(campaign.id, owner(db, campaign))
    assert again.run_id != result.run_id and count(db, MatchScore) == 3
    assert {str(r.run_id) for r in db.scalars(select(MatchScore))} == {again.run_id}


def test_a_dry_run_writes_nothing(db):
    campaign, *_ = world(db)
    result = DiscoveryService(db).generate_for_campaign(campaign.id, owner(db, campaign),
                                                       dry_run=True)
    assert result.dry_run and result.counts.written["scores"] == 3
    assert count(db, MatchScore) == count(db, EligibilityExclusion) == count(db, MatchEvidence) == 0
    assert len(result.first_page.items) == 3


def test_another_brand_gets_404_for_every_campaign_call(db):
    campaign, *_ = world(db)
    other = v3.campaign(db)
    db.commit()
    stranger = owner(db, other)
    service = DiscoveryService(db)
    for call in (lambda: service.generate_for_campaign(campaign.id, stranger),
                 lambda: service.recommendations(campaign.id, stranger),
                 lambda: service.exclusions(campaign.id, stranger),
                 lambda: service.shortlist_check(campaign.id, stranger, [uuid4()]),
                 lambda: service.generate_for_campaign(uuid4(), stranger)):
        with pytest.raises(DiscoveryNotFound):
            call()
    assert count(db, MatchScore) == 0


# ---- both directions -----------------------------------------------------------------------


def test_the_same_pair_gets_the_same_scores_in_both_directions(db):
    campaign, _, fits, *_ = world(db)
    second = v3.campaign(db)  # another live campaign (of a published brand)
    db.get(BrandProfile, second.brand_profile_id).is_discoverable = True
    db.commit()
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, owner(db, campaign))
    refreshed = service.refresh_for_creator(fits[1].id)
    assert refreshed.campaigns == 2 and refreshed.written["scores"] >= 1
    brand_row = db.scalar(select(MatchScore).where(
        MatchScore.campaign_id == campaign.id, MatchScore.creator_id == fits[1].id,
        MatchScore.direction == BRAND_TO_CREATOR))
    creator_row = db.scalar(select(MatchScore).where(
        MatchScore.campaign_id == campaign.id, MatchScore.creator_id == fits[1].id,
        MatchScore.direction == CREATOR_TO_BRAND))
    for column in ("brand_side_score", "creator_side_score", "reciprocal_score",
                   "semantic_score", "eligibility_status"):
        assert getattr(brand_row, column) == getattr(creator_row, column), column
    for side in ("brand", "creator"):
        assert [(f["name"], f["value"], f["confidence"]) for f in brand_row.components[side]] == [
            (f["name"], f["value"], f["confidence"]) for f in creator_row.components[side]]
    assert brand_row.components["rules"] == creator_row.components["rules"]
    assert str(creator_row.run_id) == refreshed.run_id
    # her refresh did not touch the campaign's own set
    assert count(db, MatchScore, MatchScore.direction == BRAND_TO_CREATOR) == 3
    assert second.id in {r.campaign_id for r in db.scalars(select(MatchScore).where(
        MatchScore.direction == CREATOR_TO_BRAND))}


# ---- recommendations -----------------------------------------------------------------------


def test_recommendations_filter_then_page_with_totals_over_the_full_set(db):
    campaign, _, fits, *_ = world(db, rates=(7000, 7000, 7000, 20000))
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    page = service.recommendations(campaign.id, user, status="all", limit=2, offset=0)
    # 0020: the totals are the full run's; only the top ELIGIBLE creators are stored and listed
    assert page.totals == {"eligible": 3, "review": 1, "excluded": 2} and page.total == 3
    # ranks are the full ranking's (the review creator at 2 is not stored)
    assert [r.rank for r in page.items] == [1, 3] and not page.staleness.stale
    review = service.recommendations(campaign.id, user, status="review", limit=1)
    assert review.total == 0 and review.items == [] and review.totals == page.totals
    # the review creator is not listed, but E02 still shows her match, scored live
    detail = service.match_detail(campaign.id, fits[3].id, user)
    assert detail.status == "review" and detail.review_reasons[0].rule == "BUDGET"
    assert detail.rank is None and detail.match_score_id is None
    assert detail.components["price"]["band"] == "ABOVE_BUDGET" and detail.evidence
    eligible = service.recommendations(campaign.id, user, status="eligible", limit=50)
    assert eligible.total == 3 and {r.status for r in eligible.items} == {"eligible"}
    # plain words from the brand's side, never a raw feature name or number
    assert all(r.reason and "_" not in r.reason and "(" not in r.reason for r in eligible.items)
    assert service.recommendations(campaign.id, user, offset=10).items == []


def test_info_notes_are_information_and_oauth_is_a_badge(db):
    campaign, _, fits, *_ = world(db)
    db.get(CampaignRequirement, campaign.id).geographies = ["IN-KA"]  # they are in Pune
    db.commit()
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    before = {r.creator_id: r for r in service.recommendations(campaign.id, user).items}
    row = before[fits[0].id]
    assert row.status == "eligible" and row.review_reasons == []  # not a flag
    assert [n["text"] for n in row.info] == ["Creator based outside the target area"]
    assert count(db, EligibilityExclusion, EligibilityExclusion.rule_code == "GEOGRAPHY",
                 EligibilityExclusion.creator_id == fits[0].id) == 0
    assert row.verified is False
    account = db.scalar(select(SocialAccount).where(SocialAccount.profile_id == fits[0].id))
    account.verified_by_oauth, account.sync_status = True, "SUCCESS"
    account.token_expires_at = datetime.now(UTC) + timedelta(days=30)
    db.commit()
    service.generate_for_campaign(campaign.id, user)
    after = {r.creator_id: r for r in service.recommendations(campaign.id, user).items}
    assert after[fits[0].id].verified is True
    for creator_id, old in before.items():  # the badge never changes a score
        new = after[creator_id]
        assert (old.brand_side_score, old.creator_side_score, old.reciprocal_score) == (
            new.brand_side_score, new.creator_side_score, new.reciprocal_score)


def test_a_stored_set_is_reported_stale_and_nothing_runs_on_read(db):
    campaign, _, fits, *_ = world(db)
    service = DiscoveryService(db)
    user = owner(db, campaign)
    assert service.recommendations(campaign.id, user).staleness.reasons == ["not_generated"]
    service.generate_for_campaign(campaign.id, user)
    assert not service.recommendations(campaign.id, user).staleness.stale
    db.get(CreatorPreference, fits[0].id).min_rate_inr = Decimal(9000)
    db.get(CreatorPreference, fits[0].id).updated_at = datetime.now(UTC) + timedelta(seconds=1)
    db.commit()
    stale = service.recommendations(campaign.id, user).staleness
    assert stale.stale and stale.reasons == ["creator_preferences"]
    scores = count(db, MatchScore)
    service.recommendations(campaign.id, user)
    assert count(db, MatchScore) == scores  # reading never regenerates


# ---- exclusions ----------------------------------------------------------------------------


def test_exclusions_count_by_rule_and_outcome_and_suggest_a_recovery(db):
    campaign, _, _, pricey, abroad = world(db, rates=(7000, 7000, 20000))
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    page = service.exclusions(campaign.id, user)
    assert page.counts == {"BUDGET": {"FAIL": 1, "REVIEW": 1}, "GEOGRAPHY": {"FAIL": 1}}
    assert page.total == 3 and {(r.rule, r.outcome) for r in page.items} == {
        ("BUDGET", "FAIL"), ("BUDGET", "REVIEW"), ("GEOGRAPHY", "FAIL")}
    only_fail = service.exclusions(campaign.id, user, outcome="FAIL", rule="BUDGET")
    assert [r.creator_id for r in only_fail.items] == [pricey.id] and only_fail.total == 1
    # the creator only budget excludes would reach the top 20 with a larger stretch
    best = page.suggestion
    assert best.rule == "BUDGET" and best.recovered_in_top == 1
    assert best.change == "Allow budget stretch to ₹900,000 → +1 creator in the top 20"
    # widening the target area would bring back the creator in another country
    assert {s.rule: s.change for s in page.suggestions} == {
        "BUDGET": best.change,
        "GEOGRAPHY": "Accept creators based outside the target area → +1 creator in the top 20"}
    # the shadow scores are never stored: only the campaign's top eligible creators are
    assert count(db, MatchScore) == db.get(MatchCampaignSummary, campaign.id).counts["stored"]


def test_exclusions_without_suggestions_and_a_per_run_suggestion_cache(db, monkeypatch):
    from app.services import discovery as module
    campaign, *_ = world(db, rates=(7000, 7000, 20000))
    module.clear_live_cache()
    user = owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    calls = []
    real = DiscoveryService.recovery_suggestions

    def counting(self, campaign_id):
        calls.append(campaign_id)
        return real(self, campaign_id)
    monkeypatch.setattr(DiscoveryService, "recovery_suggestions", counting)

    # the page itself never waits for the shadow scoring
    page = service.exclusions(campaign.id, user, suggest=False)
    assert page.suggestions == [] and page.suggestion is None and page.total == 3
    assert calls == []
    # the suggestions come on their own, once per stored run
    first = service.suggestions(campaign.id, user)
    again = service.suggestions(campaign.id, user)
    assert {s.rule for s in first.suggestions} == {"BUDGET", "GEOGRAPHY"}
    assert again == first and len(calls) == 1
    assert service.exclusions(campaign.id, user).suggestions == first.suggestions
    assert len(calls) == 1
    # a new run is a new key: computed again
    service.generate_for_campaign(campaign.id, user)
    service.suggestions(campaign.id, user)
    assert len(calls) == 2
    # someone else's campaign is "not found"
    stranger = as_user(uuid4(), UserRole.BRAND)
    with pytest.raises(DiscoveryNotFound):
        service.suggestions(campaign.id, stranger)


# ---- match detail --------------------------------------------------------------------------


def test_match_detail_is_shaped_by_role(db):
    campaign, _, fits, pricey, _ = world(db)
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    brand_view = service.match_detail(campaign.id, fits[1].id, user)
    assert brand_view.view == "brand" and brand_view.brand_side_score is not None
    assert brand_view.components["brand"] and brand_view.components["price"]["limit"]
    assert brand_view.content == "not_used_yet"
    assert brand_view.components["content"]["intent"]["used"] is False
    assert {n.rank for n in brand_view.neighbours} == {1, 3}
    assert all("brand.content_fit" in n.deltas for n in brand_view.neighbours)
    assert any(e.label == "Ask against the budget" for e in brand_view.evidence)
    sources = {e.source for e in brand_view.evidence if e.kind in ("ACCOUNT", "REACH")}
    assert sources == {"public"}

    creator = db.get(type(fits[1]), fits[1].id)
    hers = service.match_detail(campaign.id, fits[1].id, as_user(creator.user_id,
                                                                 UserRole.CREATOR))
    assert hers.view == "creator" and hers.brand_side_score is not None
    assert hers.components["brand"] == []  # the brand's weighting stays hidden
    assert hers.components["brand"] == [] and set(hers.components["price"]) == {"band", "ask"}
    assert all(e.label != "Ask against the budget" for e in hers.evidence)
    assert hers.reciprocal_score == brand_view.reciprocal_score
    assert all(set(n.deltas) <= {k for k in n.deltas if k.startswith("creator.")}
               for n in hers.neighbours)
    # another creator, another brand, an excluded pair: 404
    other = db.get(type(fits[0]), fits[0].id)
    for actor, creator_id in ((as_user(other.user_id, UserRole.CREATOR), fits[1].id),
                              (owner(db, v3.campaign(db)), fits[1].id),
                              (user, pricey.id)):
        with pytest.raises(DiscoveryNotFound):
            service.match_detail(campaign.id, creator_id, actor)


# ---- shortlist -----------------------------------------------------------------------------


def test_the_shortlist_total_can_fail_while_every_creator_passes(db):
    campaign, _, fits, *_ = world(db, budget_max=Decimal(5000))  # limit 15,000
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    assert {r.status for r in service.recommendations(campaign.id, user).items} == {"eligible"}
    two = service.shortlist_check(campaign.id, user, [f.id for f in fits[:2]])
    assert (two.band, two.total_ask, two.budget, two.limit) == (
        "ABOVE_BUDGET", 14000.0, 5000.0, 15000.0)
    three = service.shortlist_check(campaign.id, user, [f.id for f in fits])
    assert (three.band, three.total_ask) == ("OVER_LIMIT", 21000.0)
    unknown = service.shortlist_check(campaign.id, user, [fits[0].id, uuid4()])
    assert unknown.band == "PRICE_UNKNOWN" and len(unknown.unknown_creator_ids) == 1
    db.get(CampaignRequirement, campaign.id).strict_budget = True
    db.commit()
    strict = service.shortlist_check(campaign.id, user, [f.id for f in fits[:2]])
    assert (strict.band, strict.limit, strict.strict) == ("OVER_LIMIT", 5000.0, True)


def test_a_run_with_no_eligible_creator_is_generated_not_not_generated(db):
    """A run that stores no rows (nobody eligible) leaves its summary: the page says when it ran
    and what it found, not "not_generated"; a later change still makes it stale."""
    campaign, _, fits, *_ = world(db)
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    summary = service._summary(campaign.id)
    service._matches.replace_scores(campaign_id=campaign.id, direction="BRAND_TO_CREATOR",
                                    scores=[])        # what a run with 0 eligible leaves
    db.flush()
    page = service.recommendations(campaign.id, user)
    assert page.items == []
    assert page.staleness.reasons == [] and not page.staleness.stale
    assert page.staleness.computed_at is not None and page.run_id == str(summary.run_id)
    db.get(CreatorPreference, fits[0].id).updated_at = datetime.now(UTC) + timedelta(seconds=1)
    db.flush()
    later = service.recommendations(campaign.id, user).staleness
    assert later.stale and "not_generated" not in later.reasons


# ---- Opportunities -------------------------------------------------------------------------


def test_opportunities_come_from_her_stored_rows_with_sections_and_old_fields(db):
    campaign, brand, fits, pricey, _ = world(db)
    service = DiscoveryService(db)
    her = as_user(db.get(type(fits[0]), fits[0].id).user_id, UserRole.CREATOR)
    empty = service.opportunities_for_user(her)
    assert empty.total == 0 and empty.staleness.reasons == ["not_generated"]
    service.refresh_for_creator(fits[0].id)
    feed = service.opportunities_for_user(her)
    assert feed.total == 1 and feed.items[0].campaign_id == campaign.id
    hit = feed.items[0]
    assert hit.eligibility == "PASS" and hit.reciprocal_score > 0 and hit.title
    assert set(hit.creator_components.components) == set(CONFIG.scoring.creator_side)
    assert feed.recommended[0]["campaign_id"] == str(campaign.id)
    assert feed.worth_a_look == [] and feed.excluded == [] and not feed.staleness.stale
    assert feed.ranking_version == "matching-v3.1-scoring-v1"
    # an over-budget creator: the campaign is not shown, counted by rule
    pricey_user = as_user(db.get(type(pricey), pricey.id).user_id, UserRole.CREATOR)
    service.refresh_for_creator(pricey.id)
    left_out = service.opportunities_for_user(pricey_user)
    assert left_out.total == 0 and left_out.not_shown == {"BUDGET": 1}
    assert left_out.excluded[0].reasons[0].startswith("BUDGET:")
    # below the gate: worth a look, listed for the old page in creator_gate_excluded
    db.get(CreatorPreference, fits[0].id).preferred_models = ["BARTER"]
    db.get(CreatorPreference, fits[0].id).max_campaigns_month = 1
    db.commit()
    service.refresh_for_creator(fits[0].id)
    gated = service.opportunities_for_user(her)
    if gated.worth_a_look:
        assert gated.creator_gate_excluded[0].campaign_id == campaign.id
        assert gated.worth_a_look[0]["gate"] == {"state": "BELOW", "badge": "Unlikely to accept"}


# ---- public brand --------------------------------------------------------------------------


def test_the_public_brand_page_shows_public_fields_only(db):
    campaign, brand, *_ = world(db)
    brand.vertical, brand.contact_email, brand.gstin = "food", "private@example.com", "X"
    db.commit()
    page = DiscoveryService(db).brand_public(brand.id)
    data = page.model_dump()
    assert page.brand_name == brand.brand_name and page.live_campaigns == 1
    assert page.vertical_name == "Food & cooking"
    assert not {"contact_email", "gstin", "contact_name", "user_id"} & set(data)
    brand.is_discoverable = False
    db.commit()
    with pytest.raises(DiscoveryNotFound):
        DiscoveryService(db).brand_public(brand.id)


def test_a_brand_with_a_live_campaign_has_a_page_before_finishing_setup(db):
    campaign, brand, fits, *_ = world(db)
    brand.status = "NOT_STARTED"  # e.g. a seeded brand that never ran brand setup
    db.commit()
    service = DiscoveryService(db)
    assert service.brand_public(brand.id).live_campaigns == 1
    service.generate_for_campaign(campaign.id, owner(db, campaign))
    creator = db.get(type(fits[0]), fits[0].id)
    terms = service.match_detail(campaign.id, fits[0].id,
                                 as_user(creator.user_id, UserRole.CREATOR)).terms
    assert terms.brand_page_published is True
    # No live campaign any more → no page (until the brand publishes its profile).
    campaign.is_discoverable = False
    db.commit()
    with pytest.raises(DiscoveryNotFound):
        service.brand_public(brand.id)
    brand.status = "PUBLISHED"
    db.commit()
    assert service.brand_public(brand.id).live_campaigns == 0


# ---- the API and the flag ------------------------------------------------------------------


def client_for(db, user: User | None) -> TestClient:
    api = FastAPI()
    api.include_router(matching_endpoints.router)
    api.include_router(search_endpoints.router)
    api.dependency_overrides[get_db] = lambda: db
    if user is not None:
        api.dependency_overrides[get_current_user] = lambda: user
    return TestClient(api)


def test_flag_off_the_new_routes_do_not_exist(db, monkeypatch):
    monkeypatch.setattr(settings, "matching_v2_enabled", False)
    campaign, brand, fits, *_ = world(db)
    client = client_for(db, owner(db, campaign))
    for method, path in (("post", f"/campaigns/{campaign.id}/recommendations/generate"),
                         ("get", f"/campaigns/{campaign.id}/recommendations"),
                         ("get", f"/campaigns/{campaign.id}/exclusions"),
                         ("get", f"/matches/{campaign.id}/{fits[0].id}"),
                         ("post", f"/campaigns/{campaign.id}/shortlist/check"),
                         ("post", "/creators/me/opportunities/refresh"),
                         ("get", f"/brands/{brand.id}/public")):
        assert getattr(client, method)(path).status_code == 404, path
    assert count(db, MatchScore) == 0


def test_flag_off_opportunities_keep_todays_response(db, monkeypatch):
    monkeypatch.setattr(settings, "matching_v2_enabled", False)
    _, _, fits, *_ = world(db)
    her = as_user(db.get(type(fits[0]), fits[0].id).user_id, UserRole.CREATOR)
    old = OpportunityResponse(
        creator_id=fits[0].id, creator_name="fit0", categories=[], topics=[],
        as_of=datetime.now(UTC).date(), candidates_evaluated=0, eligible_count=0,
        below_similarity_count=0, below_creator_score_count=0, min_creator_score=0.5,
        creator_gate_excluded=[], total=0, items=[], excluded=[])

    class Today:
        def suggest_for_user(self, user_id, **_):
            return old

    client = client_for(db, her)
    client.app.dependency_overrides[search_endpoints.opportunity_service] = lambda: Today()
    response = client.get("/creators/me/opportunities")
    assert response.status_code == 200
    assert set(response.json()) == set(OpportunityResponse.model_fields)  # nothing added


def test_flag_on_endpoints_with_owner_checks(db, monkeypatch):
    monkeypatch.setattr(settings, "matching_v2_enabled", True)
    campaign, brand, fits, pricey, _ = world(db, budget_max=Decimal(5000))
    user = owner(db, campaign)
    client = client_for(db, user)
    generated = client.post(f"/campaigns/{campaign.id}/recommendations/generate")
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["counts"]["excluded"] == 2 and body["first_page"]["total"] == 3
    assert body["versions"]["encoder_revision"] == PINNED
    page = client.get(f"/campaigns/{campaign.id}/recommendations",
                      params={"status": "eligible", "limit": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    first = page["items"][0]["creator_id"]
    detail = client.get(f"/matches/{campaign.id}/{first}").json()
    assert detail["view"] == "brand" and detail["components"]["versions"]["run_id"] == body["run_id"]
    assert detail["components"]["content"]["used"] is False
    exclusions = client.get(f"/campaigns/{campaign.id}/exclusions").json()
    assert exclusions["counts"]["BUDGET"]["FAIL"] == 1 and exclusions["suggestion"]["rule"] == "BUDGET"
    check = client.post(f"/campaigns/{campaign.id}/shortlist/check",
                        json={"creator_ids": [str(f.id) for f in fits]}).json()
    assert check["band"] == "OVER_LIMIT"
    assert client.get(f"/brands/{brand.id}/public").json()["brand_name"] == brand.brand_name
    # another brand: 404 everywhere, never 403
    stranger = client_for(db, owner(db, v3.campaign(db)))
    for method, path, kw in (
        ("post", f"/campaigns/{campaign.id}/recommendations/generate", {}),
        ("get", f"/campaigns/{campaign.id}/recommendations", {}),
        ("get", f"/campaigns/{campaign.id}/exclusions", {}),
        ("get", f"/matches/{campaign.id}/{first}", {}),
        ("post", f"/campaigns/{campaign.id}/shortlist/check",
         {"json": {"creator_ids": [first]}}),
    ):
        assert getattr(stranger, method)(path, **kw).status_code == 404, path
    # the creator: her refresh, her feed, her own pair only
    her = as_user(db.get(type(fits[0]), fits[0].id).user_id, UserRole.CREATOR)
    mine = client_for(db, her)
    assert mine.post("/creators/me/opportunities/refresh").json()["scored"] == 1
    feed = mine.get("/creators/me/opportunities").json()
    assert feed["total"] == 1 and feed["items"][0]["campaign_id"] == str(campaign.id)
    assert "recommended" in feed and "not_shown" in feed
    assert mine.get(f"/matches/{campaign.id}/{fits[0].id}").json()["view"] == "creator"
    assert mine.get(f"/matches/{campaign.id}/{fits[1].id}").status_code == 404
    # a brand cannot refresh a creator's feed; a creator cannot generate
    assert client.post("/creators/me/opportunities/refresh").status_code == 403
    assert mine.post(f"/campaigns/{campaign.id}/recommendations/generate").status_code == 403


def test_confirming_d08_generates_only_with_the_flag(monkeypatch):
    from app.services import campaign as campaign_service
    from app.services import discovery

    calls = []
    monkeypatch.setattr(discovery, "generate_after_confirm",
                        lambda db, campaign_id, user: calls.append(campaign_id))

    class Out:
        confirmed_at = datetime.now(UTC)

    service = campaign_service.CampaignService.__new__(campaign_service.CampaignService)
    service._db = None
    monkeypatch.setattr(service, "_owned", lambda user, campaign_id: Campaign(
        id=campaign_id, brand_profile_id=uuid4()), raising=False)
    service._brands = type("B", (), {"get": staticmethod(lambda _id: BrandProfile())})()
    monkeypatch.setattr(service, "_save", lambda *a, **k: Out(), raising=False)
    body = type("Body", (), {"check": object()})()
    campaign_id = uuid4()
    monkeypatch.setattr(settings, "matching_v2_enabled", False)
    service.update(None, campaign_id, body)
    assert calls == []
    monkeypatch.setattr(settings, "matching_v2_enabled", True)
    service.update(None, campaign_id, body)
    assert calls == [campaign_id]
    body.check = None  # saving another step does not generate
    service.update(None, campaign_id, body)
    assert calls == [campaign_id]


def test_provenance_of_stored_account_evidence(db):
    campaign, *_ = world(db)
    DiscoveryService(db).generate_for_campaign(campaign.id, owner(db, campaign))
    rows = list(db.scalars(select(MatchScore)))
    kinds = {(e.kind, e.provenance) for e in MatchRepository(db).evidence_for(
        [r.id for r in rows], rows=rows).get(rows[0].id, [])}
    assert ("ACCOUNT", DataProvenance.PUBLIC_OBSERVABLE) in kinds


def test_review_creators_are_listed_with_their_flags_when_switched_on(db, monkeypatch):
    monkeypatch.setattr(settings, "matching_store_review_per_campaign", 5)
    campaign, _, fits, *_ = world(db, rates=(7000, 7000, 7000, 20000))
    service = DiscoveryService(db)
    user = owner(db, campaign)
    result = service.generate_for_campaign(campaign.id, user)
    assert result.first_page.listed == {"eligible": 3, "review": 1}
    page = service.recommendations(campaign.id, user, limit=10)
    assert page.total == 4 and page.listed == {"eligible": 3, "review": 1}
    assert [r.rank for r in page.items] == [1, 2, 3, 4]
    review = service.recommendations(campaign.id, user, status="review")
    assert [r.creator_id for r in review.items] == [fits[3].id]
    assert review.items[0].review_reasons[0].rule == "BUDGET"
    assert service.recommendations(campaign.id, user, status="eligible").total == 3


def test_recommendations_filter_by_price_band_and_platform(db):
    campaign, _, fits, *_ = world(db, rates=(7000, 7000, 20000))
    service = DiscoveryService(db)
    user = owner(db, campaign)
    service.generate_for_campaign(campaign.id, user)
    # 0020: the above-budget creator needs review, so she is not stored or listed on E01
    above = service.recommendations(campaign.id, user, price_band="ABOVE_BUDGET")
    assert above.total == 0 and above.items == []
    assert above.price_band == "ABOVE_BUDGET" and above.totals["eligible"] == 2  # full set
    assert above.totals["review"] == 1
    within = service.recommendations(campaign.id, user, price_band="WITHIN_BUDGET", limit=1)
    assert within.total == 2 and len(within.items) == 1
    assert service.recommendations(campaign.id, user, platform="INSTAGRAM").total == 2
    assert service.recommendations(campaign.id, user, platform="YOUTUBE").total == 0
    assert service.recommendations(campaign.id, user, status="review",
                                   price_band="WITHIN_BUDGET").total == 0


def test_the_match_detail_carries_the_campaign_terms(db):
    campaign, brand, fits, *_ = world(db)
    req = db.get(CampaignRequirement, campaign.id)
    req.deliverables = [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    db.commit()
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, owner(db, campaign))
    creator = db.get(type(fits[0]), fits[0].id)
    hers = service.match_detail(campaign.id, fits[0].id, as_user(creator.user_id,
                                                                 UserRole.CREATOR))
    terms = hers.terms
    assert (terms.campaign_title, terms.brand_name, terms.collaboration_model) == (
        campaign.title, brand.brand_name, "PAID")
    assert terms.deliverables == [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    assert terms.content_types == ["INSTAGRAM_REEL"] and terms.payment_terms_days is not None
    assert hers.creator_name == creator.display_name
    assert terms.brand_page_published is True
    # A brand that is not published and discoverable has no B16 page: B12 shows the name only.
    brand.is_discoverable = False
    db.commit()
    later = service.match_detail(campaign.id, fits[0].id, as_user(creator.user_id,
                                                                  UserRole.CREATOR))
    assert later.terms.brand_page_published is False
    assert later.terms.brand_name == brand.brand_name


# ---- fields for the v9 screens (E01 evidence line, B11 cards, B12 terms, B16 lists) ---------


def test_rows_carry_the_creator_evidence_line_the_cap_and_the_campaign(db):
    campaign, brand, fits, *_ = world(db, budget_max=Decimal("100000"))
    req = db.get(CampaignRequirement, campaign.id)
    req.deliverables = [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    db.commit()
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, owner(db, campaign))
    page = service.recommendations(campaign.id, owner(db, campaign))
    assert page.campaign.title == campaign.title
    assert page.campaign.deliverables == [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    row = next(r for r in page.items if r.creator_id == fits[0].id)
    assert row.creator.followers == 30_000 and "INSTAGRAM" in row.creator.platforms
    assert row.creator.as_of is not None
    assert row.price.budget is not None and row.price.limit is not None


def test_the_creator_view_has_the_brief_rules_and_deliverables_at_her_own_rates(db):
    campaign, brand, fits, *_ = world(db)
    req = db.get(CampaignRequirement, campaign.id)
    req.deliverables = [{"content_type": "INSTAGRAM_REEL", "count": 2}]
    req.mandatory_constraints = ["No medical claims"]
    db.commit()
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, owner(db, campaign))
    creator = db.get(type(fits[0]), fits[0].id)
    terms = service.match_detail(campaign.id, fits[0].id,
                                 as_user(creator.user_id, UserRole.CREATOR)).terms
    assert terms.rules == ["No medical claims"]
    assert [(p.content_type, p.count, p.rate, p.total) for p in terms.price_lines] == [
        ("INSTAGRAM_REEL", 2, 7000.0, 14000.0)]
    service.refresh_for_creator(fits[0].id)
    feed = service.opportunities_for_user(as_user(creator.user_id, UserRole.CREATOR))
    card = (feed.recommended or feed.worth_a_look)[0]
    assert card["brand_name"] == brand.brand_name and card["deliverables"]
    assert card["starts_on"] is None or isinstance(card["starts_on"], str)


def test_the_brand_page_lists_open_campaigns_with_the_creators_match(db):
    campaign, brand, fits, pricey, _ = world(db)
    service = DiscoveryService(db)
    service.refresh_for_creator(fits[0].id)
    service.refresh_for_creator(pricey.id)
    fit_user = as_user(db.get(type(fits[0]), fits[0].id).user_id, UserRole.CREATOR)
    page = service.brand_public(brand.id, fit_user)
    assert [c.title for c in page.open_campaigns] == [campaign.title]
    assert page.open_campaigns[0].your_match is not None
    assert page.viewer_creator_id == fits[0].id
    left_out = service.brand_public(
        brand.id, as_user(db.get(type(pricey), pricey.id).user_id, UserRole.CREATOR))
    assert left_out.open_campaigns[0].your_match is None
    assert "BUDGET" in left_out.open_campaigns[0].not_eligible
    anonymous = service.brand_public(brand.id)
    assert anonymous.open_campaigns[0].your_match is None
    assert isinstance(page.products, list) and isinstance(page.accounts, list)


def test_e04_shows_a_listed_creator_to_the_campaign_owner_with_public_facts_only(db):
    campaign, brand, fits, pricey, _ = world(db)
    campaign.starts_on = datetime.now(UTC).date() + timedelta(days=30)
    campaign.ends_on = campaign.starts_on + timedelta(days=14)
    db.commit()
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, owner(db, campaign))
    from app.models.creator_availability import CreatorAvailability

    db.add(CreatorAvailability(creator_id=fits[0].id, start_date=campaign.starts_on,
                               end_date=campaign.starts_on, status="UNAVAILABLE"))
    db.commit()
    view = service.creator_brand_view(campaign.id, fits[0].id, owner(db, campaign))
    assert view.display_name and view.rank is not None and view.reciprocal_score is not None
    assert view.blocked and view.blocked[0]["status"] == "UNAVAILABLE"
    assert view.accounts and view.accounts[0]["followers"] == 30_000
    assert [r["amount"] for r in view.rates] == [7000.0]
    data = view.model_dump()
    assert not {"min_rate_inr", "excluded_brand_ids", "contact_email"} & set(data)
    left_out = service.creator_brand_view(campaign.id, pricey.id, owner(db, campaign))
    assert left_out.rank is None and "BUDGET" in left_out.excluded_by
    stranger = as_user(uuid4(), UserRole.BRAND)
    with pytest.raises(DiscoveryNotFound):
        service.creator_brand_view(campaign.id, fits[0].id, stranger)
    with pytest.raises(DiscoveryNotFound):
        service.creator_brand_view(campaign.id, uuid4(), owner(db, campaign))


def test_the_short_reason_speaks_to_its_reader_in_plain_words():
    components = {
        "brand": [
            {"name": "engagement", "value": 0.95, "confidence": 1.0, "contribution": 0.11},
            {"name": "budget_fit", "value": 1.0, "confidence": 1.0, "contribution": 0.15},
            {"name": "content_fit", "value": 0.5, "confidence": 0.0, "contribution": 0.17},
            {"name": "reach_fit", "value": 0.4, "confidence": 1.0, "contribution": 0.06},
        ],
        "creator": [
            {"name": "pay_fit", "value": 1.0, "confidence": 1.0, "contribution": 0.3},
            {"name": "category_pref", "value": 0.5, "confidence": 0.0, "contribution": 0.15},
            {"name": "brand_pref", "value": 1.0, "confidence": 1.0, "contribution": 0.05},
        ],
    }
    # strongest first; neutral (no evidence) and weak features are never a reason
    assert discovery.short_reason(components, []) == (
        "Rate within your budget and strong engagement")
    # B11: the creator's own side; "not blocked" is not a reason to show
    assert discovery.short_reason(components, [], "creator") == "Pays your rate or more"
    assert discovery.short_reason({"brand": []}, []) == (
        "Scored mostly on neutral values (little evidence yet)")
    flag = discovery.ReviewReason(rule="COMPETITOR", detail="works with a rival")
    assert discovery.short_reason(components, [flag], "creator") == (
        "Check competitor: works with a rival")


def test_a_live_pair_is_cached_per_stored_run(db, monkeypatch):
    from app.services import discovery as module
    campaign, _, fits, *_ = world(db)
    module.clear_live_cache()
    user = owner(db, campaign)
    service = DiscoveryService(db)
    service.generate_for_campaign(campaign.id, user)
    calls = []
    real = type(service._scoring).score_campaign

    def counting(self, *args, **kwargs):
        calls.append(1)
        return real(self, *args, **kwargs)
    monkeypatch.setattr(type(service._scoring), "score_campaign", counting)
    first = service._live_pair(campaign.id, fits[0].id, "BRAND_TO_CREATOR")
    second = service._live_pair(campaign.id, fits[0].id, "BRAND_TO_CREATOR")
    assert first is not None and second is not None and len(calls) == 1
    service.generate_for_campaign(campaign.id, user)  # a new run: not answered from the old one
    before = len(calls)
    service._live_pair(campaign.id, fits[0].id, "BRAND_TO_CREATOR")
    assert len(calls) == before + 1
