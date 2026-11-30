"""A06 Notifications on SQLite: a read-only inbox derived from proposals, collaborations, the
Wall and the opportunity feed, for the active role only.

    pytest tests/unit/test_notifications.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import notifications as notification_endpoints
from app.api.v1.endpoints import proposals as proposal_endpoints
from app.api.v1.endpoints import wall as wall_endpoints
from app.core.config import settings
from app.core.security import hash_password
from app.database.base import Base
from app.models.agreement import Agreement
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.collaboration import Collaboration
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, CollaborationStatus, EligibilityStatus, UserRole
from app.models.match_score import MatchScore
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.services.notifications import excerpt

TABLES = {
    "users", "user_roles", "creator_profiles", "brand_profiles", "campaigns", "proposals",
    "proposal_versions", "messages", "collaborations", "agreements", "wall_posts",
    "wall_comments", "wall_reactions", "wall_follows", "campaign_requirements",
    "rate_card_items", "rate_card_bundles", "creator_preferences", "match_scores",
    "match_evidence",
    "collaboration_outcomes",
    "social_accounts", "social_metric_snapshots", "creator_content_items",
    "model_versions", "ai_execution_logs", "pair_labels", "documents", "document_chunks",
}  # fmt: skip
PASSWORD = "millet2026"


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )
        connection.create_function("char_length", 1, lambda s: len(s or ""))

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    engine.dispose()


def _user(db: Session, email: str, *roles: UserRole) -> User:
    row = User(
        email=email, hashed_password=hash_password(PASSWORD), is_active=True, status="ACTIVE"
    )
    db.add(row)
    db.flush()
    for role in roles:
        db.add(UserRoleRow(user_id=row.id, role=role))
    return row


@pytest.fixture()
def world(session_factory):
    with session_factory() as db:
        brand_user = _user(db, "aarav@aurumfoods.in", UserRole.BRAND)
        creator_user = _user(db, "priya@example.com", UserRole.CREATOR)
        brand = BrandProfile(user_id=brand_user.id, brand_name="Aurum Foods", country_code="IN")
        db.add(brand)
        db.flush()
        priya = CreatorProfile(user_id=creator_user.id, display_name="Priya", country_code="IN",
                               languages=["hi"], categories=["food"], is_discoverable=True,
                               status="PUBLISHED", completeness_score=Decimal("0.9"))  # fmt: skip
        db.add(priya)
        db.flush()
        launch = Campaign(brand_profile_id=brand.id, title="Ragi chips launch",
                          status=CampaignStatus.PUBLISHED, currency="INR")  # fmt: skip
        diwali = Campaign(brand_profile_id=brand.id, title="Diwali gifting",
                          status=CampaignStatus.PUBLISHED, currency="INR",
                          budget_max=Decimal("20000"))  # fmt: skip
        db.add_all([launch, diwali])
        db.commit()
        return {"brand": brand.id, "priya": priya.id, "launch": launch.id, "diwali": diwali.id}


@pytest.fixture()
def client(session_factory, monkeypatch):
    # The same switches as test_proposals.py: no LLM call from the agreement draft.
    monkeypatch.setattr(settings, "matching_v2_enabled", True)
    monkeypatch.setattr(settings, "ai_chains_enabled", False)

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    for router in (
        auth_endpoints.router,
        wall_endpoints.router,
        proposal_endpoints.router,
        notification_endpoints.router,
    ):
        api.include_router(router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    return TestClient(api)


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['tokens']['access_token']}"}


def inbox(client: TestClient, headers: dict[str, str]) -> dict:
    response = client.get("/api/v1/notifications", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_requires_sign_in(client, world):
    assert client.get("/api/v1/notifications").status_code == 401


def test_proposals_and_wall_activity_reach_the_side_that_must_act(client, world):
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    assert inbox(client, brand) == {"role": "BRAND", "items": [], "counts": {}}

    # The brand posts an open call; the creator reacts, comments, follows and pitches from it.
    post = client.post("/api/v1/wall/posts", json={
        "kind": "OPEN_CALL", "body": "Looking for millet creators in Pune this Diwali.",
        "linked_campaign_id": str(world["launch"])}, headers=brand).json()  # fmt: skip
    client.put(f"/api/v1/wall/posts/{post['id']}/reaction", headers=creator)
    client.post(f"/api/v1/wall/posts/{post['id']}/comments", json={"body": "Pune based, keen."}, headers=creator)  # fmt: skip
    client.put(f"/api/v1/wall/follows/{world['brand']}", json={"kind": "BRAND"}, headers=creator)
    pitched = client.post(f"/api/v1/wall/posts/{post['id']}/to-proposal",
                          json={"message": "Three reels.", "amount": 9000}, headers=creator)  # fmt: skip
    assert pitched.status_code == 201, pitched.text
    proposal_id = pitched.json()["id"]
    # The brand's own reaction is not news to the brand.
    client.put(f"/api/v1/wall/posts/{post['id']}/reaction", headers=brand)

    got = inbox(client, brand)
    by_kind = {item["kind"]: item for item in got["items"]}
    assert set(by_kind) == {"PROPOSAL", "COMMENT", "REACTION", "FOLLOW"}
    assert got["counts"] == {"proposals": 1, "wall": 3}
    proposal = by_kind["PROPOSAL"]
    assert proposal["actor"] == "Priya" and proposal["title"] == "Ragi chips launch"
    assert proposal["amount"] == 9000 and proposal["status"] == "SUBMITTED"
    assert proposal["needs_action"] is True
    assert proposal["target_kind"] == "PROPOSAL" and proposal["target_id"] == proposal_id
    assert (
        by_kind["COMMENT"]["body"] == "Pune based, keen." and by_kind["COMMENT"]["actor"] == "Priya"
    )
    assert by_kind["REACTION"]["target_id"] == post["id"]
    assert by_kind["FOLLOW"]["target_kind"] == "WALL_ME"

    # The creator wrote the last version, so the creator waits: nothing for them yet.
    assert [i["kind"] for i in inbox(client, creator)["items"]] == []

    # The brand counters: now it is the creator's turn, with a new id so it shows as unread.
    countered = client.post(f"/api/v1/proposals/{proposal_id}/counter",
                            json={"amount": 8000}, headers=brand)  # fmt: skip
    assert countered.status_code == 200, countered.text
    creator_items = inbox(client, creator)["items"]
    assert [i["kind"] for i in creator_items] == ["PROPOSAL"]
    assert creator_items[0]["status"] == "COUNTER_OFFER"
    assert creator_items[0]["actor"] == "Aurum Foods" and creator_items[0]["id"] != proposal["id"]
    assert "PROPOSAL" not in {i["kind"] for i in inbox(client, brand)["items"]}


def test_collaborations_and_opportunities(client, world, session_factory):
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    with session_factory() as db:
        invited = client.post(f"/api/v1/campaigns/{world['launch']}/invitations",
                              json={"creator_id": str(world["priya"]), "amount": 9000},
                              headers=brand)  # fmt: skip
        assert invited.status_code == 201, invited.text
        accepted = client.post(f"/api/v1/proposals/{invited.json()['proposal_id']}/accept", headers=creator)
        assert accepted.status_code == 200, accepted.text
        collaboration = db.query(Collaboration).one()
        # Accepting drafts the agreement; the brand approves it, the creator has not yet.
        agreement = db.query(Agreement).filter_by(collaboration_id=collaboration.id).one()
        agreement.brand_approved_at = datetime.now(UTC)
        db.add(MatchScore(campaign_id=world["diwali"], creator_id=world["priya"],
                          direction="CREATOR_TO_BRAND", eligibility_status=EligibilityStatus.PASS,
                          feature_version="f", model_version="m", scoring_profile="s",
                          final_rank=1))  # fmt: skip
        # A feed row for a campaign already proposed on is not news.
        db.add(MatchScore(campaign_id=world["launch"], creator_id=world["priya"],
                          direction="CREATOR_TO_BRAND", eligibility_status=EligibilityStatus.PASS,
                          feature_version="f", model_version="m", scoring_profile="s",
                          final_rank=2))  # fmt: skip
        db.commit()
        collaboration_id = collaboration.id

    # The brand approved the agreement; the creator has not.
    creator_items = inbox(client, creator)["items"]
    assert {i["kind"] for i in creator_items} == {"AGREEMENT", "OPPORTUNITY"}
    agreement = next(i for i in creator_items if i["kind"] == "AGREEMENT")
    assert UUID(agreement["target_id"]) == collaboration_id
    opportunity = next(i for i in creator_items if i["kind"] == "OPPORTUNITY")
    assert opportunity["title"] == "Diwali gifting" and opportunity["amount"] == 20000
    assert opportunity["target_id"] == str(world["diwali"])
    assert inbox(client, brand)["items"] == []

    # Content in review, then completed without a payment: the brand's move each time.
    with session_factory() as db:
        row = db.get(Collaboration, collaboration_id)
        row.status = CollaborationStatus.IN_REVIEW
        db.commit()
    assert [i["kind"] for i in inbox(client, brand)["items"]] == ["DRAFT_REVIEW"]
    with session_factory() as db:
        row = db.get(Collaboration, collaboration_id)
        row.status = CollaborationStatus.COMPLETED
        db.commit()
    assert [i["kind"] for i in inbox(client, brand)["items"]] == ["PAYMENT"]
    with session_factory() as db:
        row = db.get(Collaboration, collaboration_id)
        row.paid_at = datetime.now(UTC)
        db.commit()
    assert inbox(client, brand)["items"] == []


def test_excerpt_cuts_at_a_word():
    assert excerpt("  short   text ") == "short text"
    long = "word " * 40
    cut = excerpt(long, 20)
    assert cut.endswith("…") and len(cut) <= 21 and "  " not in cut


def test_brand_hears_when_a_document_finished_processing(client, world, session_factory):
    from app.models.document import Document

    with session_factory() as db:
        brand = db.get(BrandProfile, world["brand"])
        for name, status in (("moodboard.pdf", "READY"), ("old.pdf", "FAILED"),
                             ("new.pdf", "PROCESSING")):  # fmt: skip
            db.add(Document(owner_type="BRAND", owner_id=brand.id, brand_profile_id=brand.id,
                            document_type="GUIDELINE", filename=name, title=name,
                            storage_uri=f"file://{name}", uploaded_by=brand.user_id,
                            ingest_status=status, page_count=6))  # fmt: skip
        db.commit()
    items = inbox(client, login(client, "aarav@aurumfoods.in"))["items"]
    docs = {i["title"]: i for i in items if i["kind"] == "DOCUMENT"}
    # Still processing is not news; a failure needs the brand.
    assert set(docs) == {"moodboard.pdf", "old.pdf"}
    assert docs["moodboard.pdf"]["pages"] == 6 and docs["moodboard.pdf"]["needs_action"] is False
    assert docs["old.pdf"]["needs_action"] is True and docs["old.pdf"]["target_kind"] == "DOCUMENT"
    # Creators never get document items.
    assert inbox(client, login(client, "priya@example.com"))["items"] == []
