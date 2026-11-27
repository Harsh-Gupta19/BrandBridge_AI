"""Creator-specific manual recommendations: visibility, rules, ranking and no writes."""

import importlib.util
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_current_user
from app.api.v1.endpoints import search as endpoints
from app.core.matching.config import load_matching_config
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, ContentType, Platform, UserRole
from app.models.rate_card_item import RateCardItem
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.schemas.search import OpportunityRequest
from app.services.discovery import DiscoveryService
from app.services.eligibility import CampaignFacts, CreatorFacts, RateFact
from app.services.opportunity import (
    OpportunityError,
    OpportunityService,
    _budget_feasibility,
    harmonic_mean,
    reciprocal_fit,
)
from app.services.search import SearchIndexService, SearchIndexUnavailable
from app.services.stretch_policy import budget_fit


@compiles(JSONB, "sqlite")
def compile_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


class Encoder:
    name = "test-e5"
    revision = "fixed"
    recipe = "test-recipe-v1"

    def documents(self, documents):
        vectors = []
        for doc in documents:
            vector = np.zeros(384, dtype=np.float32)
            vector[0 if "protein" in doc.text.lower() else 1] = 1
            vectors.append(vector)
        return np.stack(vectors)

    def query(self, text):
        raise AssertionError("Recommendations must use the stored creator vector.")


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def now(connection, _):
        connection.create_function("now", 0, lambda: datetime.now(UTC).isoformat())

    names = {
        "users", "brand_profiles", "brand_products", "creator_profiles", "campaigns",
        "campaign_requirements", "creator_content_items", "creator_representations",
        "brand_representations", "campaign_representations", "creator_preferences",
        "rate_card_items", "creator_availability", "campaign_competitor_policies",
        "competitor_registry",
    }
    Base.metadata.create_all(engine, tables=[
        table for name, table in Base.metadata.tables.items() if name in names
    ])
    with Session(engine) as session:
        def user():
            row = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
            session.add(row)
            session.flush()
            return row.id

        brand = BrandProfile(user_id=user(), brand_name="Brand", is_discoverable=True)
        session.add(brand)
        for name, bio in [("Food creator", "protein"), ("Tech creator", "gadgets")]:
            session.add(CreatorProfile(
                user_id=user(), display_name=name, bio=bio, is_discoverable=True,
                country_code="IN", city="Pune", languages=["en"],
            ))
        session.flush()
        for title, geo, language, end in [
            ("Protein launch", [], ["en"], None),
            ("Gadget launch", [], ["en"], None),
            ("Protein overseas", ["US"], [], None),
            ("Protein expired", [], [], date(2020, 1, 1)),
        ]:
            campaign = Campaign(
                brand_profile_id=brand.id, title=title, status=CampaignStatus.PUBLISHED,
                is_discoverable=True, ends_on=end,
            )
            session.add(campaign)
            session.flush()
            session.add(CampaignRequirement(
                campaign_id=campaign.id, confirmed_at=datetime.now(UTC),
                geographies=geo, languages=language,
            ))
        session.commit()
        SearchIndexService(session, Encoder()).rebuild()
        yield session
    engine.dispose()


def request(db, name="Food creator", **kwargs):
    profile = db.scalar(select(CreatorProfile).where(CreatorProfile.display_name == name))
    return OpportunityRequest(creator_id=profile.id, as_of=date(2026, 11, 15), **kwargs)


def test_creator_id_changes_suggestions_and_failed_rules_exclude(db):
    service = OpportunityService(db, Encoder())
    food = service.suggest(request(db))
    tech = service.suggest(request(db, "Tech creator"))
    assert food.items[0].title == "Protein launch"
    assert tech.items[0].title == "Gadget launch"
    assert food.items[0].semantic_similarity == 1
    hit = food.items[0]
    assert hit.reciprocal_score == harmonic_mean(hit.brand_side_score, hit.creator_side_score)
    assert hit.creator_components.components["category_preference"] is None
    assert food.candidates_evaluated == 3
    assert food.eligible_count == 2
    assert [item.title for item in food.excluded] == ["Protein overseas"]
    assert food.excluded[0].reasons[0].startswith("GEOGRAPHY:")
    assert not db.new and not db.dirty and not db.deleted


def test_opportunity_pagination_preserves_total_and_order(db):
    service = OpportunityService(db, Encoder())
    whole = service.suggest(request(db, min_creator_score=0))
    req = request(db, min_creator_score=0, limit=1, offset=1)
    page = service.suggest(req)
    assert page.total == whole.total == 2
    assert page.items == whole.items[1:2]


def test_batched_opportunities_match_individual_campaign_facts(db, monkeypatch):
    service = OpportunityService(db, Encoder())
    req = request(db, min_creator_score=0)
    batched = service.suggest(req)
    original = service.eligibility.campaign_facts
    monkeypatch.setattr(service.eligibility, "campaign_facts_many",
                        lambda campaigns: {c.id: original(c.id) for c in campaigns})
    assert service.suggest(req) == batched


def test_opportunity_query_count_does_not_grow_per_campaign(db):
    def query_count():
        statements = []
        def capture(conn, cursor, statement, parameters, context, many):
            statements.append(statement)
        event.listen(db.bind, "before_cursor_execute", capture)
        try:
            OpportunityService(db, Encoder()).suggest(request(db, min_creator_score=0))
        finally:
            event.remove(db.bind, "before_cursor_execute", capture)
        return len(statements)

    before = query_count()
    brand_id = db.scalar(select(BrandProfile.id))
    for index in range(12):
        campaign = Campaign(brand_profile_id=brand_id, title=f"Protein {index}",
                            status=CampaignStatus.PUBLISHED, is_discoverable=True)
        db.add(campaign)
        db.flush()
        db.add(CampaignRequirement(campaign_id=campaign.id, confirmed_at=datetime.now(UTC)))
    db.commit()
    SearchIndexService(db, Encoder()).rebuild()
    assert query_count() <= before + 2


def test_opportunity_api_auth_own_profile_and_profile_states(db):
    api = FastAPI()
    api.include_router(endpoints.router)
    api.dependency_overrides[endpoints.opportunity_service] = lambda: OpportunityService(db, Encoder())
    # The route also builds DiscoveryService; give it the test session and the file config, so
    # no request uses the app's default engine (.local/pk/notes.md rule B).
    api.dependency_overrides[endpoints.discovery_service] = (
        lambda: DiscoveryService(db, load_matching_config())
    )
    profile = db.get(CreatorProfile, request(db).creator_id)
    other = request(db, "Tech creator").creator_id
    with TestClient(api) as client:
        path = "/creators/me/opportunities"
        assert client.get(path).status_code == 401
        api.dependency_overrides[get_current_user] = lambda: User(
            id=profile.user_id, roles=[UserRoleRow(role=UserRole.BRAND)],
        )
        assert client.get(path).status_code == 403
        api.dependency_overrides[get_current_user] = lambda: User(
            id=profile.user_id, roles=[UserRoleRow(role=UserRole.CREATOR)],
        )
        response = client.get(path, params={"creator_id": str(other), "limit": 1})
        assert response.status_code == 200
        assert response.json()["creator_id"] == str(profile.id)
        assert response.json()["total"] >= 1
        assert client.get(path + "?limit=101").status_code == 422
        assert client.get(path + "?offset=-1").status_code == 422
        profile.is_discoverable = False
        db.commit()
        assert client.get(path).status_code == 409
        api.dependency_overrides[get_current_user] = lambda: User(
            id=uuid4(), roles=[UserRoleRow(role=UserRole.CREATOR)],
        )
        assert client.get(path).status_code == 404


@pytest.mark.parametrize(("brand", "creator", "expected"), [
    (0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 1), (0.6, 0.6, 0.6),
    (0.9, 0.2, 2 * 0.9 * 0.2 / 1.1),
])
def test_harmonic_mean_handles_zero_and_balanced_scores(brand, creator, expected):
    assert harmonic_mean(brand, creator) == pytest.approx(expected)
    assert harmonic_mean(creator, brand) == pytest.approx(expected)


@pytest.mark.parametrize("invalid", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_scores_are_rejected(invalid):
    with pytest.raises(ValueError):
        harmonic_mean(invalid, 0.5)


def test_harmonic_mean_prefers_balanced_match_over_one_sided_match():
    assert harmonic_mean(0.76, 0.74) > harmonic_mean(0.95, 0.20)


def test_missing_scoring_signals_are_explicit_and_do_not_become_perfect_scores():
    brand, creator, final = reciprocal_fit(
        semantic=0.72, creator_categories=[], campaign_categories=[],
        accepted_categories=[], budget_feasibility=None,
    )
    assert brand.score == creator.score == final == pytest.approx(0.72)
    assert brand.components["category_fit"] is None
    assert creator.components["category_preference"] is None
    assert creator.components["budget_feasibility"] is None
    assert brand.effective_weights == creator.effective_weights == {"semantic": 1}
    assert creator.observed_weight == 0.3


def test_category_fit_goes_through_the_taxonomy_when_both_sides_have_a_reading():
    def fit(campaign, creator):
        brand, _, _ = reciprocal_fit(semantic=0.9, creator_categories=creator,
                                     campaign_categories=campaign, accepted_categories=[],
                                     budget_feasibility=1)
        return brand.components["category_fit"]

    # a new campaign (ids) against an old creator (words), and the other way round
    assert fit(["food_and_cooking"], ["food"]) == 1
    assert fit(["fitness"], ["health_and_wellness__yoga_and_meditation"]) == 1
    # two subcategories of one category are close, not equal
    assert fit(["food_and_cooking__recipes"], ["food_and_cooking__restaurants_and_eating_out"]) == 0.7
    # the average over what the campaign wants
    assert fit(["food", "travel"], ["food"]) == 0.5
    assert fit(["food", "kids"], ["tech"]) == 0
    assert fit(["entertainment", "comedy"], ["comedy"]) == 1  # resolved by the campaign's own list
    # no taxonomy reading on one side: the labels are compared as text, as before
    assert fit(["Food_Wellness"], ["food-wellness"]) == 1
    assert fit(["Food_Wellness"], ["food"]) == 0
    assert fit([], ["food"]) is None


def test_category_preference_is_independent_of_what_creator_currently_posts():
    args = dict(semantic=0.9, creator_categories=["Food_Wellness"],
                campaign_categories=["food-wellness"], budget_feasibility=1)
    brand, creator, _ = reciprocal_fit(**args, accepted_categories=["travel"])
    assert brand.components["category_fit"] == 1
    assert creator.components["category_preference"] == 0
    assert brand.score > creator.score
    assert creator.score < 0.5
    _, interested, _ = reciprocal_fit(**args, accepted_categories=["FOOD WELLNESS"])
    assert interested.score > creator.score


def test_creator_preferences_use_business_categories_instead_of_creator_content_niches(db):
    req = request(db)
    profile = db.get(CreatorProfile, req.creator_id)
    profile.categories = ["fashion"]
    brand = db.scalar(select(BrandProfile))
    brand.industry = "Fashion & accessories retail"
    db.add(CreatorPreference(
        creator_id=req.creator_id, accepted_categories=["Fashion & Accessories"],
    ))
    campaign = db.scalar(select(Campaign).where(Campaign.title == "Protein launch"))
    db.get(CampaignRequirement, campaign.id).preferred_categories = ["comedy", "travel"]
    db.commit()
    SearchIndexService(db, Encoder()).rebuild()
    result = OpportunityService(db, Encoder()).suggest(req)
    hit = next(item for item in result.items if item.campaign_id == campaign.id)
    assert hit.brand_components.components["category_fit"] == 0
    assert hit.creator_components.components["category_preference"] == 1
    assert hit.creator_side_score >= 0.5


def test_preference_label_matching_does_not_match_partial_words():
    _, creator, _ = reciprocal_fit(
        semantic=0.8, creator_categories=[], campaign_categories=["tech"],
        accepted_categories=["tech"], budget_feasibility=None,
        creator_category_context=["biotech"],
    )
    assert creator.components["category_preference"] == 0


def test_rate_feasibility_uses_matching_deliverable_not_total_budget():
    creator = CreatorFacts(creator_id=uuid4(), rates=[
        RateFact("INSTAGRAM", "REEL", Decimal("11000")),
        RateFact("INSTAGRAM", "STORY", Decimal("100")),
    ])
    campaign = CampaignFacts(campaign_id=uuid4(), brand_id=uuid4(),
                             content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal("10000"))
    assert _budget_feasibility(creator, campaign, "INR") == pytest.approx(
        budget_fit(Decimal("11000"), Decimal("10000")),
    )
    assert _budget_feasibility(creator, campaign, "USD") is None
    creator.rates[0] = RateFact("INSTAGRAM", "REEL", Decimal("100"), "USD")
    assert _budget_feasibility(creator, campaign, "INR") is None
    campaign.max_rate_inr = None
    assert _budget_feasibility(creator, campaign, "INR") is None


def test_creator_gate_removes_otherwise_eligible_campaign_and_can_be_inspected(db):
    req = request(db)
    db.add(CreatorPreference(creator_id=req.creator_id, accepted_categories=["travel"]))
    campaign = db.scalar(select(Campaign).where(Campaign.title == "Protein launch"))
    db.get(CampaignRequirement, campaign.id).category = "food"
    db.commit()
    SearchIndexService(db, Encoder()).rebuild()
    result = OpportunityService(db, Encoder()).suggest(req)
    assert result.eligible_count == 2
    assert result.items == []
    assert result.below_creator_score_count == 2
    assert any(item.campaign_id == campaign.id for item in result.creator_gate_excluded)
    req.min_creator_score = 0
    inspected = OpportunityService(db, Encoder()).suggest(req)
    assert any(item.campaign_id == campaign.id for item in inspected.items)


def test_reciprocal_ranking_can_reverse_semantic_order_without_database_writes(db):
    req = request(db, min_creator_score=0)
    campaigns = {row.title: row for row in db.scalars(select(Campaign))}
    db.add(CreatorPreference(creator_id=req.creator_id, accepted_categories=["technology"]))
    db.get(CampaignRequirement, campaigns["Protein launch"].id).category = "food"
    db.get(CampaignRequirement, campaigns["Gadget launch"].id).category = "technology"
    db.commit()
    SearchIndexService(db, Encoder()).rebuild()
    service = OpportunityService(db, Encoder())
    read = service.index.read

    def near_vectors(docs):
        matrix, version = read(docs)
        for i, doc in enumerate(docs):
            if doc.id == campaigns["Gadget launch"].id:
                matrix[i, :2] = [0.85, np.sqrt(1 - 0.85 ** 2)]
        return matrix, version

    service.index.read = near_vectors
    result = service.suggest(req)
    assert result.items[0].title == "Gadget launch"
    assert result.items[0].semantic_similarity < result.items[1].semantic_similarity
    assert result.items[0].reciprocal_score > result.items[1].reciprocal_score
    assert not db.new and not db.dirty and not db.deleted


def test_budget_review_lowers_fit_and_keeps_negotiation_warning(db):
    req = request(db)
    campaign = db.scalar(select(Campaign).where(Campaign.title == "Protein launch"))
    requirements = db.get(CampaignRequirement, campaign.id)
    requirements.max_rate_inr = Decimal("10000")
    requirements.content_types = ["INSTAGRAM_REEL"]
    db.add(RateCardItem(
        creator_id=req.creator_id, platform=Platform.INSTAGRAM, content_type=ContentType.REEL,
        rate_amount=Decimal("11000"), active=True,
    ))
    db.commit()
    hit = OpportunityService(db, Encoder()).suggest(req).items[0]
    assert hit.campaign_id == campaign.id
    assert hit.eligibility == "REVIEW_REQUIRED"
    assert any(flag.startswith("BUDGET:") for flag in hit.review_flags)
    expected_fit = budget_fit(Decimal("11000"), Decimal("10000"))
    assert hit.brand_components.components["budget_feasibility"] == pytest.approx(expected_fit)
    assert hit.creator_components.components["budget_feasibility"] == pytest.approx(expected_fit)


def test_budget_scoring_uses_higher_creator_minimum_and_same_fit_as_eligibility():
    creator = CreatorFacts(creator_id=uuid4(), min_rate_inr=Decimal("12000"), rates=[
        RateFact("INSTAGRAM", "REEL", Decimal("9000")),
    ])
    campaign = CampaignFacts(campaign_id=uuid4(), brand_id=uuid4(),
                             content_types=["INSTAGRAM_REEL"], max_rate_inr=Decimal("10000"))
    expected = budget_fit(Decimal("12000"), Decimal("10000"))
    assert 0.5 < expected < 1
    assert _budget_feasibility(creator, campaign, "INR") == pytest.approx(expected)


def test_review_remains_visible_and_filtering_limit_are_explicit(db):
    profile = db.get(CreatorProfile, request(db).creator_id)
    profile.languages = []
    db.commit()
    result = OpportunityService(db, Encoder()).suggest(request(db, min_similarity=0.5, limit=1))
    assert len(result.items) == 1
    assert result.below_similarity_count == 1
    assert result.items[0].eligibility == "REVIEW_REQUIRED"
    assert result.items[0].review_flags[0].startswith("LANGUAGE:")


def test_paused_creator_receives_no_suggestions(db):
    req = request(db)
    db.add(CreatorPreference(creator_id=req.creator_id, is_paused=True))
    db.commit()
    result = OpportunityService(db, Encoder()).suggest(req)
    assert result.items == []
    assert result.eligible_count == 0


def test_missing_hidden_creators_and_stale_embeddings_report_errors(db):
    service = OpportunityService(db, Encoder())
    with pytest.raises(OpportunityError, match="not found"):
        service.suggest(OpportunityRequest(creator_id=uuid4(), as_of=date(2026, 11, 15)))
    req = request(db)
    profile = db.get(CreatorProfile, req.creator_id)
    profile.bio = "Updated protein bio"
    db.commit()
    with pytest.raises(SearchIndexUnavailable):
        service.suggest(req)
    profile.is_discoverable = False
    db.commit()
    with pytest.raises(OpportunityError, match="Publish"):
        service.suggest(req)


def test_private_unconfirmed_and_draft_campaigns_are_not_candidates(db):
    campaigns = list(db.scalars(select(Campaign)))
    for campaign in campaigns:
        if campaign.title == "Protein launch":
            campaign.is_discoverable = False
        elif campaign.title == "Gadget launch":
            campaign.status = CampaignStatus.DRAFT
        elif campaign.title == "Protein overseas":
            db.get(CampaignRequirement, campaign.id).confirmed_at = None
    db.commit()
    result = OpportunityService(db, Encoder()).suggest(request(db))
    assert result.candidates_evaluated == 0
    assert result.items == []


def test_historical_date_can_include_expired_campaigns(db):
    req = request(db)
    req.as_of = date(2019, 1, 1)
    assert OpportunityService(db, Encoder()).suggest(req).candidates_evaluated == 4


def test_consolidated_cli_dispatches_opportunities_after_local_database_guard(monkeypatch):
    path = Path(__file__).resolve().parents[3] / "scripts/local_search.py"
    spec = importlib.util.spec_from_file_location("local_search_cli_test", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    events = []
    monkeypatch.setattr(cli, "local_environment", lambda: events.append("local guard"))
    monkeypatch.setattr(cli, "run_opportunities", lambda args, parser: events.append(args))
    creator_id = uuid4()
    cli.main([
        "opportunities", "--creator-id", str(creator_id), "--limit", "3",
        "--as-of", "2026-06-01", "--min-similarity", "0.75", "--min-creator-score", "0.6",
        "--show-excluded", "--json",
    ])
    assert events[0] == "local guard"
    args = events[1]
    assert args.creator_id == creator_id
    assert args.limit == 3 and args.as_of == date(2026, 6, 1)
    assert args.min_similarity == 0.75 and args.show_excluded and args.json
    assert args.min_creator_score == 0.6


def test_supabase_cli_uses_explicit_target_and_enforces_read_only_before_dispatch(monkeypatch):
    path = Path(__file__).resolve().parents[3] / "scripts/local_search.py"
    spec = importlib.util.spec_from_file_location("supabase_cli_test", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    events = []
    monkeypatch.setattr(cli, "supabase_environment", lambda: events.append("supabase"))
    monkeypatch.setattr(cli, "read_only_database", lambda: events.append("read-only"))
    monkeypatch.setattr(cli, "run_opportunities", lambda args, parser: events.append(args.database))
    cli.main(["--database", "supabase", "opportunities", "--creator-id", str(uuid4())])
    assert events == ["supabase", "read-only", "supabase"]
    for command in [
        ["configure", "--freeze-env", "unused"], ["index", "--freeze-env", "unused"],
        ["migrate", "--freeze-env", "unused"], ["download-model"],
    ]:
        with pytest.raises(SystemExit) as error:
            cli.main(["--database", "supabase", *command])
        assert error.value.code == 2
    assert events == ["supabase", "read-only", "supabase"]


def test_supabase_cli_environment_never_accepts_a_docker_target(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[3] / "scripts/local_search.py"
    spec = importlib.util.spec_from_file_location("supabase_environment_test", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setenv("DATABASE_URL", "unchanged")
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql://test:test@127.0.0.1:5433/brandbridge\n")
    with pytest.raises(SystemExit, match="Supabase host"):
        cli.supabase_environment()
    assert os.environ["DATABASE_URL"] == "unchanged"
    env.write_text("DATABASE_URL=postgresql://test:test@db.example.supabase.co:5432/postgres\n")
    cli.supabase_environment()
    assert os.environ["DATABASE_URL"].startswith("postgresql://test:test@db.example.supabase.co")
