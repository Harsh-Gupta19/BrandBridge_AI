"""LangChain chains on PostgreSQL at head: "Why this match?" is served from the F9 cache on the
second call with both calls logged (correlation id, no text, nothing else written), and the brief
parser keeps the rules' confidence map next to its own. Fake chat model; no network.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.ai.prompts.campaign_parser_v1 import BriefDraftOutput, FieldReading
from app.ai.prompts.explain_match_v1 import ExplanationOutput
from app.ai.routing import Route
from app.models import BrandProfile, Campaign, CreatorProfile, MatchScore, User
from app.models.campaign_requirement import CampaignRequirement
from app.models.enums import EligibilityStatus
from app.schemas.discovery import MatchDetail, MatchTerms
from app.services.ai_data_router import DataRouter
from app.services.brief_parse import BriefParseService
from app.services.knowledge_answer import TTLCache
from app.services.match_explanation import MatchExplanationService
from tests.integration import test_content_intelligence_cli_pg as base
from tests.unit.test_ai_chains import FakeDiscovery, FakeLLM

engine = base.engine
db = base.db
count = base.count


@pytest.fixture(autouse=True)
def synthetic_route(monkeypatch):
    # These tests cover the chains on PostgreSQL; the data route is tested in
    # tests/unit/test_ai_routing.py (as in tests/unit/test_ai_chains.py).
    monkeypatch.setattr(DataRouter, "route", lambda self, subjects: Route("main", "all_synthetic"))


def _user(db):
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(user)
    db.flush()
    return user


def _pair(db):
    brand_user, creator_user = _user(db), _user(db)
    brand = BrandProfile(id=uuid4(), user_id=brand_user.id, brand_name="Aurum Foods")
    creator = CreatorProfile(id=uuid4(), user_id=creator_user.id, display_name="Kabita")
    db.add_all([brand, creator])
    db.flush()
    campaign = Campaign(id=uuid4(), brand_profile_id=brand.id, title="Millet Snack Launch",
                        raw_brief="We are launching a millet snack. Budget is 1,50,000 for "
                                  "Instagram reels.",
                        preferred_platforms=["INSTAGRAM"], content_formats=["INSTAGRAM_REEL"])
    db.add(campaign)
    db.flush()
    score = MatchScore(id=uuid4(), campaign_id=campaign.id, creator_id=creator.id,
                       direction="BRAND_TO_CREATOR",
                       eligibility_status=EligibilityStatus.PASS, feature_version="f1",
                       model_version="m1", scoring_profile="AWARENESS",
                       reciprocal_score=0.72, creator_side_score=0.64, brand_side_score=0.81)
    db.add(score)
    db.flush()
    return brand_user, campaign, creator, score


def _detail(campaign, creator, score, view="brand"):
    return MatchDetail(
        view=view, campaign_id=campaign.id, creator_id=creator.id,
        direction="BRAND_TO_CREATOR", rank=1, status="eligible", brand_side_score=0.81,
        creator_side_score=0.64, reciprocal_score=0.72,
        components={"brand": [], "creator": [], "price": {}, "rules": {}},
        evidence=[], content="not_used_yet",
        terms=MatchTerms(campaign_title=campaign.title, brand_id=campaign.brand_profile_id,
                         starts_on=date(2026, 12, 5)),
        computed_at=datetime(2026, 11, 26, tzinfo=UTC), match_score_id=score.id)


def test_explanation_is_cached_and_logged_only(db):
    actor, campaign, creator, score = _pair(db)
    detail = _detail(campaign, creator, score)
    cache = TTLCache(3600)
    llm = FakeLLM(ExplanationOutput(summary="A 72 % match for this campaign."))
    first = MatchExplanationService(db, discovery=FakeDiscovery(detail), model=llm,
                                    cache=cache).explain(campaign.id, creator.id, actor,
                                                         correlation_id="pg-1")
    again = MatchExplanationService(db, discovery=FakeDiscovery(detail), model=FakeLLM(),
                                    cache=cache).explain(campaign.id, creator.id, actor)
    assert (first.source, again.cache_hit, again.summary) == ("ai", True, first.summary)
    assert count(db, "ai_execution_logs", "correlation_id = 'pg-1' AND status = 'OK'") == 1
    assert count(db, "ai_execution_logs", "workflow_type = 'EXPLAIN'") == 2


def test_brief_parser_keeps_the_rules_map(db):
    _actor, campaign, _creator, _score = _pair(db)
    db.add(CampaignRequirement(campaign_id=campaign.id,
                               extraction_confidence={"parser_version": "brief-rules-0.3"}))
    db.flush()
    llm = FakeLLM(BriefDraftOutput(
        budget_max=150000, readings=[FieldReading(field="budget_max", confidence=0.9)]))
    brand = db.get(BrandProfile, campaign.brand_profile_id)
    out = BriefParseService(db, model=llm).parse(SimpleNamespace(id=brand.user_id), campaign.id)
    assert [s.field for s in out.suggestions] == ["budget_max"]
    stored = db.get(CampaignRequirement, campaign.id).extraction_confidence
    assert stored["parser_version"] == "brief-rules-0.3"
    assert stored["ai"]["confidence"] == {"budget_max": 0.9}
