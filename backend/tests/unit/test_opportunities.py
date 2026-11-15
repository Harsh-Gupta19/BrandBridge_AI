"""Creator-specific manual recommendations: visibility, rules, ranking and no writes."""

import importlib.util
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus
from app.models.user import User
from app.schemas.search import OpportunityRequest
from app.services.opportunity import OpportunityError, OpportunityService
from app.services.search import SearchIndexService, SearchIndexUnavailable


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
    engine = create_engine("sqlite://", poolclass=StaticPool)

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
    assert food.candidates_evaluated == 3
    assert food.eligible_count == 2
    assert [item.title for item in food.excluded] == ["Protein overseas"]
    assert food.excluded[0].reasons[0].startswith("GEOGRAPHY:")
    assert not db.new and not db.dirty and not db.deleted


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
        "--as-of", "2026-06-01", "--min-similarity", "0.75", "--show-excluded", "--json",
    ])
    assert events[0] == "local guard"
    args = events[1]
    assert args.creator_id == creator_id
    assert args.limit == 3 and args.as_of == date(2026, 6, 1)
    assert args.min_similarity == 0.75 and args.show_excluded and args.json
