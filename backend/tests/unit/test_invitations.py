"""E05 Invite the shortlist: the page's data, one invitation as an ordinary proposal, the
mock's blocked states, Save as draft, and ai_assisted only for a real AI draft."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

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
from app.api.v1.endpoints import proposals as endpoint
from app.core.config import settings
from app.database.base import Base
from app.models.ai_execution_log import AIExecutionLog
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, ContentType, InitiatedBy, Platform, ProposalStatus
from app.models.proposal import Proposal
from app.models.proposal_version import ProposalVersion
from app.models.rate_card_bundle import RateCardBundle
from app.models.rate_card_item import RateCardItem
from app.models.user import User
from app.schemas.discovery import MatchTerms, PriceLine
from app.schemas.proposal import InvitationIn
from app.services.discovery import DiscoveryNotFound
from app.services.invitation import (
    InvitationConflict,
    InvitationNotFound,
    InvitationService,
)


@compiles(JSONB, "sqlite")
def compile_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


TABLES = {"users", "brand_profiles", "creator_profiles", "campaigns", "campaign_requirements",
          "proposals", "proposal_versions", "match_scores", "match_evidence",
          "ai_execution_logs", "rate_card_items", "rate_card_bundles",
          "creator_preferences"}


def rate(creator_id, platform, content_type, amount, **extra) -> RateCardItem:
    return RateCardItem(creator_id=creator_id, platform=platform, content_type=content_type,
                        rate_amount=Decimal(amount), effective_from=date(2026, 1, 1), **extra)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def now(connection, _):
        connection.create_function("now", 0, lambda: datetime.now(UTC).isoformat())

    Base.metadata.create_all(engine, tables=[
        t for name, t in Base.metadata.tables.items() if name in TABLES])
    with Session(engine) as session:
        yield session


def user(db) -> User:
    row = User(email=f"{uuid4()}@example.com", hashed_password="x", is_active=True)
    db.add(row)
    db.flush()
    return row


@pytest.fixture()
def world(db):
    brand_user, other_user = user(db), user(db)
    brand = BrandProfile(user_id=brand_user.id, brand_name="Aurum Foods")
    other = BrandProfile(user_id=other_user.id, brand_name="Kiro")
    db.add_all([brand, other])
    creators = [CreatorProfile(user_id=user(db).id, display_name=name)
                for name in ("Meera Iyer", "Priya Nair", "No Match")]
    db.add_all(creators)
    db.flush()
    campaign = Campaign(brand_profile_id=brand.id, title="Millet Munchies — Diwali",
                        status=CampaignStatus.PUBLISHED, budget_max=Decimal("300000"),
                        starts_on=date(2026, 10, 12), ends_on=date(2026, 10, 26))
    db.add(campaign)
    db.flush()
    db.add(CampaignRequirement(
        campaign_id=campaign.id, max_rate_inr=Decimal("18000"), collaboration_model="PAID",
        deliverables=[{"content_type": "INSTAGRAM_REEL", "count": 1},
                      {"content_type": "INSTAGRAM_STORY", "count": 2}]))
    meera, priya = creators[0], creators[1]
    db.add_all([
        # Meera: Reel 8,000 + 2 x Story 1,500 = 11,000 at her rates, or her 9,500 bundle.
        rate(meera.id, Platform.INSTAGRAM, ContentType.REEL, "8000"),
        rate(meera.id, Platform.INSTAGRAM, ContentType.STORY, "1500"),
        RateCardBundle(creator_id=meera.id, name="Reel + 2 Stories", price_inr=Decimal("9500"),
                       items=[{"rate_key": "INSTAGRAM_REEL", "quantity": 1},
                              {"rate_key": "INSTAGRAM_STORY", "quantity": 2}]),
        # Priya: no Story on her card, so her price for the package is unknown.
        rate(priya.id, Platform.INSTAGRAM, ContentType.REEL, "8000"),
    ])
    db.commit()
    return SimpleNamespace(brand_user=brand_user, other_user=other_user, campaign=campaign,
                           meera=creators[0], priya=creators[1], nomatch=creators[2])


class FakeDiscovery:
    """match_detail as DiscoveryService answers it: the stored pair, or not found."""

    def __init__(self, world):
        self.world = world

    def match_detail(self, campaign_id, creator_id, actor):
        w = self.world
        if creator_id == w.nomatch.id:
            raise DiscoveryNotFound("No stored match for this pair yet.")
        meera = creator_id == w.meera.id
        lines = [PriceLine(content_type="INSTAGRAM_REEL", count=1, rate=8000, total=8000),
                 PriceLine(content_type="INSTAGRAM_STORY", count=2, rate=1500 if meera else None,
                           total=3000 if meera else None)]
        return SimpleNamespace(
            view="brand", rank=1 if meera else 2, reciprocal_score=0.84 if meera else 0.78,
            match_score_id=None, creator_name="Meera Iyer" if meera else "Priya Nair",
            # A stale stored ask: E05 prices from the rate card, not from this.
            components={"price": {"ask": 3000}} if meera else {}, terms=MatchTerms(
                campaign_title=w.campaign.title, brand_id=w.campaign.brand_profile_id,
                brand_name="Aurum Foods", deliverables=[{"content_type": "INSTAGRAM_REEL",
                                                         "count": 1}],
                starts_on=w.campaign.starts_on, ends_on=w.campaign.ends_on, price_lines=lines))


def service(db, world) -> InvitationService:
    return InvitationService(db, discovery=FakeDiscovery(world))


def proposals(db) -> list[Proposal]:
    return list(db.execute(select(Proposal)).scalars())


def test_card_total_is_read_from_the_creators_rate_card(db, world):
    s = service(db, world)
    lines = [PriceLine(content_type="INSTAGRAM_REEL", count=1),
             PriceLine(content_type="INSTAGRAM_STORY", count=2)]
    assert s.card_total(world.meera.id, lines) == 9500  # her bundle covers it for less
    assert s.card_total(world.meera.id, lines[:1]) == 8000  # the bundle doesn't fit one reel
    assert s.card_total(world.priya.id, lines) is None  # no Story rate: unknown, never partial
    assert s.card_total(world.meera.id, []) is None


def test_card_total_is_reel_plus_story_not_the_cheapest_line(db, world):
    """Anishka: Reel 16,500 + Story 4,300 on her card; E05 pre-filled 4,300 (the cheapest line)."""
    anishka = CreatorProfile(user_id=user(db).id, display_name="Anishka Village Lifestyle Vlog")
    db.add(anishka)
    db.flush()
    db.add_all([rate(anishka.id, Platform.INSTAGRAM, ContentType.REEL, "16500"),
                rate(anishka.id, Platform.INSTAGRAM, ContentType.STORY, "4300"),
                rate(anishka.id, Platform.INSTAGRAM, ContentType.REEL, "12500", active=False),
                rate(anishka.id, Platform.YOUTUBE, ContentType.VIDEO, "15500")])
    db.commit()
    lines = [PriceLine(content_type="INSTAGRAM_REEL", count=1),
             PriceLine(content_type="INSTAGRAM_STORY", count=1)]
    assert service(db, world).card_total(anishka.id, lines) == 20800


def test_page_lists_the_shortlist_with_card_totals_and_a_template(db, world):
    page = service(db, world).page(world.brand_user, world.campaign.id,
                                   [world.meera.id, world.priya.id, world.nomatch.id,
                                    world.meera.id])
    assert page.title == "Millet Munchies — Diwali" and page.cap == 18000 and page.published
    assert page.budget_max == 300000 and [d.count for d in page.deliverables] == [1, 2]
    meera, priya = page.creators
    # Meera: her bundle (9,500) from her rate card; Priya: a story with no rate on her card.
    assert (meera.display_name, meera.rank, meera.card_total) == ("Meera Iyer", 1, 9500)
    assert priya.card_total is None
    assert "Hi Meera Iyer" in meera.template_message
    assert page.unknown_creator_ids == [world.nomatch.id]


def test_page_is_only_for_the_campaigns_brand(db, world):
    with pytest.raises(InvitationNotFound):
        service(db, world).page(world.other_user, world.campaign.id, [world.meera.id])


def test_send_writes_a_brand_proposal_and_version_one(db, world):
    out = service(db, world).send(world.brand_user, world.campaign.id, InvitationIn(
        creator_id=world.meera.id, amount=11000, message="  Hi Meera  "))
    assert out.status == "SUBMITTED" and out.current_version == 1 and not out.ai_assisted
    row = db.get(Proposal, out.proposal_id)
    assert row.initiated_by == InitiatedBy.BRAND and row.commercial_offer == Decimal("11000")
    assert row.message == "Hi Meera" and row.collaboration_model == "PAID"
    assert row.deliverables == [{"content_type": "INSTAGRAM_REEL", "quantity": 1},
                                {"content_type": "INSTAGRAM_STORY", "quantity": 2}]
    versions = list(db.execute(select(ProposalVersion)).scalars())
    assert len(versions) == 1 and versions[0].created_by_role == InitiatedBy.BRAND
    assert versions[0].amount == Decimal("11000")
    page = service(db, world).page(world.brand_user, world.campaign.id, [world.meera.id])
    assert page.creators[0].open_proposal is True


@pytest.mark.parametrize("body, message", [
    ({"amount": 19000}, "above your cap of ₹18,000"),
    ({}, "Enter an amount"),
])
def test_blocked_offers(db, world, body, message):
    with pytest.raises(InvitationConflict, match=message):
        service(db, world).send(world.brand_user, world.campaign.id,
                                InvitationIn(creator_id=world.priya.id, **body))
    assert proposals(db) == []


def test_one_open_proposal_per_pair(db, world):
    svc = service(db, world)
    svc.send(world.brand_user, world.campaign.id, InvitationIn(creator_id=world.priya.id,
                                                               amount=15000))
    with pytest.raises(InvitationConflict, match="already has an open proposal"):
        svc.send(world.brand_user, world.campaign.id,
                 InvitationIn(creator_id=world.priya.id, amount=16000))


def test_only_a_published_campaign_is_sent_but_a_ready_one_keeps_drafts(db, world):
    world.campaign.status = CampaignStatus.READY
    db.commit()
    svc = service(db, world)
    with pytest.raises(InvitationConflict, match="Publish the campaign"):
        svc.send(world.brand_user, world.campaign.id,
                 InvitationIn(creator_id=world.priya.id, amount=15000))
    draft = svc.send(world.brand_user, world.campaign.id,
                     InvitationIn(creator_id=world.priya.id, status="DRAFT"))
    assert draft.status == "DRAFT"
    world.campaign.status = CampaignStatus.CLOSED
    db.commit()
    with pytest.raises(InvitationConflict):
        svc.send(world.brand_user, world.campaign.id,
                 InvitationIn(creator_id=world.priya.id, status="DRAFT"))


def test_a_saved_draft_is_resumed_and_then_sent_as_the_same_row(db, world):
    svc = service(db, world)
    draft = svc.send(world.brand_user, world.campaign.id, InvitationIn(
        creator_id=world.priya.id, amount=15000, message="Draft", status="DRAFT"))
    page = svc.page(world.brand_user, world.campaign.id, [world.priya.id])
    assert page.creators[0].draft_proposal_id == draft.proposal_id
    assert (page.creators[0].draft_amount, page.creators[0].draft_message) == (15000, "Draft")
    assert page.creators[0].open_proposal is False  # a draft is not visible to her yet
    sent = svc.send(world.brand_user, world.campaign.id, InvitationIn(
        creator_id=world.priya.id, amount=16000, message="Final"))
    assert sent.proposal_id == draft.proposal_id and sent.status == "SUBMITTED"
    versions = list(db.execute(select(ProposalVersion)).scalars())
    assert len(versions) == 1 and versions[0].message == "Final"
    assert len(proposals(db)) == 1 and proposals(db)[0].status == ProposalStatus.SUBMITTED


def log(db, world, *, actor=None, status="OK", workflow="PROPOSAL_DRAFT", subject=None):
    row = AIExecutionLog(workflow_type=workflow, status=status, prompt_version="proposal_draft_v1",
                         actor_user_id=(actor or world.brand_user).id, subject_type="campaign",
                         subject_id=subject or world.campaign.id, details={})
    db.add(row)
    db.commit()
    return row.id


@pytest.mark.parametrize("make_run, expected", [
    (lambda db, w: log(db, w), True),
    (lambda db, w: log(db, w, status="FALLBACK"), False),  # the template was used
    (lambda db, w: log(db, w, actor=w.other_user), False),
    (lambda db, w: log(db, w, subject=uuid4()), False),
    (lambda db, w: log(db, w, workflow="EXPLAIN"), False),
    (lambda db, w: uuid4(), False),
])
def test_ai_assisted_only_for_this_brands_ai_draft_on_this_campaign(db, world, make_run, expected):
    out = service(db, world).send(world.brand_user, world.campaign.id, InvitationIn(
        creator_id=world.meera.id, amount=11000, ai_draft_run_id=make_run(db, world)))
    assert out.ai_assisted is expected


def test_an_ai_draft_saved_and_resumed_stays_ai_assisted(db, world):
    svc = service(db, world)
    svc.send(world.brand_user, world.campaign.id, InvitationIn(
        creator_id=world.meera.id, amount=11000, status="DRAFT", ai_draft_run_id=log(db, world)))
    # Resumed later: the screen no longer has the run, only the saved words.
    sent = svc.send(world.brand_user, world.campaign.id,
                    InvitationIn(creator_id=world.meera.id, amount=11000))
    assert sent.ai_assisted is True and sent.status == "SUBMITTED"


# ---- routes -------------------------------------------------------------------------------

C = uuid4()


class FakeService:
    def __init__(self, error=None):
        self.error = error

    def _answer(self, user, campaign_id, arg):
        if self.error:
            raise self.error
        if isinstance(arg, InvitationIn):
            return {"proposal_id": str(uuid4()), "creator_id": str(arg.creator_id),
                    "status": arg.status, "current_version": 1, "ai_assisted": False}
        return {"campaign_id": str(campaign_id), "title": "T", "creators": []}

    page = send = _answer


def client(monkeypatch, *, service=None, matching=True, role="BRAND") -> TestClient:
    monkeypatch.setattr(settings, "matching_v2_enabled", matching)
    app = FastAPI()
    app.include_router(endpoint.router, prefix="/api/v1")
    app.dependency_overrides[endpoint.get_invitation_service] = (
        lambda f: lambda: f)(service or FakeService())
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid4(), has_role=lambda r: r.value == role)
    return TestClient(app)


PAGE = f"/api/v1/campaigns/{C}/invitations/new?creator_id={uuid4()}"
SEND = f"/api/v1/campaigns/{C}/invitations"
BODY = {"creator_id": str(uuid4()), "amount": 15000, "message": "Hi"}


def test_routes(monkeypatch):
    c = client(monkeypatch)
    assert c.get(PAGE).status_code == 200
    response = c.post(SEND, json=BODY)
    assert response.status_code == 201 and response.json()["status"] == "SUBMITTED"


def test_routes_follow_the_matching_flag_and_are_for_brands(monkeypatch):
    assert client(monkeypatch, matching=False).get(PAGE).status_code == 404
    assert client(monkeypatch, matching=False).post(SEND, json=BODY).status_code == 404
    assert client(monkeypatch, role="CREATOR").post(SEND, json=BODY).status_code == 403


@pytest.mark.parametrize("error, code", [(InvitationNotFound("Campaign not found."), 404),
                                         (InvitationConflict("Above the cap."), 409)])
def test_route_errors(monkeypatch, error, code):
    response = client(monkeypatch, service=FakeService(error)).post(SEND, json=BODY)
    assert response.status_code == code and response.json()["detail"] == str(error)


def test_message_limit_and_positive_amount(monkeypatch):
    c = client(monkeypatch)
    assert c.post(SEND, json={**BODY, "message": "x" * 2001}).status_code == 422
    assert c.post(SEND, json={**BODY, "amount": 0}).status_code == 422
