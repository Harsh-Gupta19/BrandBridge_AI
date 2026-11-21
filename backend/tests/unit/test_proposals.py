"""Proposals and collaborations on SQLite: the state machine, who may act, the collaboration
created on accept, the kanban moves, the agreement draft and approval, the E05 bridge.

    pytest tests/unit/test_proposals.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import collaborations as collab_endpoints
from app.api.v1.endpoints import proposals as proposal_endpoints
from app.core.security import hash_password
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, ContentType, EligibilityStatus, Platform, UserRole
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
from app.models.rate_card_item import RateCardItem
from app.models.user import User
from app.models.user_role import UserRoleRow

TABLES = {
    "users", "user_roles", "creator_profiles", "brand_profiles", "campaigns",
    "campaign_requirements", "proposals", "proposal_versions", "messages", "collaborations",
    "agreements", "match_scores", "match_evidence", "documents", "document_chunks", "rate_card_items",
    "collaboration_outcomes", "social_accounts", "social_metric_snapshots", "creator_content_items",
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

    tables = [t for name, t in Base.metadata.tables.items() if name in TABLES]
    Base.metadata.create_all(engine, tables=tables)
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    engine.dispose()


def _user(db: Session, email: str, role: UserRole) -> User:
    row = User(
        email=email, hashed_password=hash_password(PASSWORD), is_active=True, status="ACTIVE"
    )
    db.add(row)
    db.flush()
    db.add(UserRoleRow(user_id=row.id, role=role))
    return row


def _campaign(db: Session, brand: BrandProfile, title: str, status=CampaignStatus.PUBLISHED):
    c = Campaign(
        brand_profile_id=brand.id,
        title=title,
        status=status,
        currency="INR",
        objective="LAUNCH",
        starts_on=date(2026, 12, 1),
        ends_on=date(2026, 12, 20),
    )
    db.add(c)
    db.flush()
    return c


@pytest.fixture()
def world(session_factory):
    with session_factory() as db:
        brand_user = _user(db, "aarav@aurumfoods.in", UserRole.BRAND)
        rival_user = _user(db, "rival@nourishbites.in", UserRole.BRAND)
        creator_user = _user(db, "priya@example.com", UserRole.CREATOR)
        brand = BrandProfile(user_id=brand_user.id, brand_name="Aurum Foods", country_code="IN")
        rival = BrandProfile(user_id=rival_user.id, brand_name="Nourish Bites", country_code="IN")
        db.add_all([brand, rival])
        db.flush()
        priya = CreatorProfile(
            user_id=creator_user.id,
            display_name="Priya",
            country_code="IN",
            languages=["hi"],
            categories=["food"],
            is_discoverable=True,
            status="PUBLISHED",
            completeness_score=Decimal("0.9"),
        )
        db.add(priya)
        db.flush()
        launch = _campaign(db, brand, "Ragi chips launch")
        diwali = _campaign(db, brand, "Diwali gifting")
        draft = _campaign(db, brand, "Not yet", status=CampaignStatus.DRAFT)
        db.commit()
        return {
            "brand": brand.id, "rival": rival.id, "priya": priya.id, "launch": launch.id,
            "diwali": diwali.id, "draft": draft.id,
        }  # fmt: skip


@pytest.fixture()
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    for router in (auth_endpoints.router, proposal_endpoints.router, collab_endpoints.router):
        api.include_router(router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    return TestClient(api)


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['tokens']['access_token']}"}


def test_invite_counter_accept_then_collaboration_agreement_and_kanban(client, world):
    brand = login(client, "aarav@aurumfoods.in")
    rival = login(client, "rival@nourishbites.in")
    creator = login(client, "priya@example.com")
    campaign = world["launch"]
    body = {
        "creator_id": str(world["priya"]),
        "message": "Love your millet reels",
        "amount": 18000,
        "deliverables": [
            {"content_type": "INSTAGRAM_REEL", "quantity": 2, "platform": "INSTAGRAM"}
        ],
    }

    # Only the owning brand, only on a published campaign, only one open proposal per pair.
    assert client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=rival).status_code == 403  # fmt: skip
    assert client.post(f"/api/v1/campaigns/{world['draft']}/invitations", json=body, headers=brand).status_code == 409  # fmt: skip
    created = client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=brand)
    assert created.status_code == 201, created.text
    p = created.json()
    assert p["status"] == "SUBMITTED" and p["initiated_by"] == "BRAND" and p["my_side"] == "BRAND"
    assert p["box"] == "outgoing" and p["current_version"] == 1 and p["amount"] == 18000.0
    assert p["versions"][0]["created_by_role"] == "BRAND" and p["last_actor"] == "BRAND"
    assert p["permissions"] == {"can_counter": True, "can_accept": False, "can_reject": False,
                                "can_withdraw": True, "can_message": True}  # fmt: skip
    assert client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=brand).status_code == 409  # fmt: skip
    pid = p["id"]

    # The creator sees it incoming and may answer; the brand may not accept its own offer.
    mine = client.get("/api/v1/proposals?box=incoming", headers=creator).json()
    assert [i["id"] for i in mine["items"]] == [pid] and mine["counts"] == {"SUBMITTED": 1}
    assert mine["items"][0]["waiting_on"] == "ME" and mine["items"][0]["last_actor"] == "BRAND"
    sent = client.get("/api/v1/proposals", headers=brand).json()["items"][0]
    assert sent["waiting_on"] == "THEM"
    detail = client.get(f"/api/v1/proposals/{pid}", headers=creator).json()
    assert detail["my_side"] == "CREATOR" and detail["box"] == "incoming"
    assert detail["permissions"]["can_accept"] and not detail["permissions"]["can_withdraw"]
    assert client.post(f"/api/v1/proposals/{pid}/accept", headers=brand).status_code == 409
    assert client.get(f"/api/v1/proposals/{pid}", headers=rival).status_code == 403

    # Counter: a new version, the turn passes to the brand.
    countered = client.post(f"/api/v1/proposals/{pid}/counter", json={"amount": 22000, "message": "3 reels for 22k"}, headers=creator)  # fmt: skip
    assert countered.status_code == 200, countered.text
    c = countered.json()
    assert (
        c["status"] == "COUNTER_OFFER"
        and c["current_version"] == 2
        and c["last_actor"] == "CREATOR"
    )
    assert [v["amount"] for v in c["versions"]] == [18000.0, 22000.0]
    assert c["deliverables"] == body["deliverables"]  # unchanged terms are carried over
    assert c["permissions"]["can_withdraw"] and not c["permissions"]["can_accept"]
    assert client.post(f"/api/v1/proposals/{pid}/accept", headers=creator).status_code == 409
    client.post(f"/api/v1/proposals/{pid}/messages", json={"body": "Can you do 2 reels + 1 story?"}, headers=brand)  # fmt: skip

    # Accept: the only path to a collaboration, with the accepted version's amount.
    accepted = client.post(f"/api/v1/proposals/{pid}/accept", headers=brand)
    assert accepted.status_code == 200, accepted.text
    a = accepted.json()
    assert a["status"] == "ACCEPTED" and a["collaboration_id"] and a["responded_at"]
    assert a["messages"][0]["sender_side"] == "BRAND"
    assert a["permissions"] == {"can_counter": False, "can_accept": False, "can_reject": False,
                                "can_withdraw": False, "can_message": True}  # fmt: skip
    assert client.post(f"/api/v1/proposals/{pid}/counter", json={"amount": 1}, headers=creator).status_code == 409  # fmt: skip
    cid = a["collaboration_id"]
    assert (
        client.get("/api/v1/proposals", headers=creator).json()["items"][0]["waiting_on"]
        == "NOBODY"
    )

    board = client.get("/api/v1/collaborations", headers=brand).json()
    assert board["total"] == 1 and list(board["columns"]) == ["ACTIVE", "IN_PRODUCTION", "IN_REVIEW", "COMPLETED", "CANCELLED"]  # fmt: skip
    card = board["columns"]["ACTIVE"][0]
    assert card["id"] == cid and card["agreed_amount"] == 22000.0 and card["my_side"] == "BRAND"
    assert card["starts_on"] == "2026-12-01" and card["creator"]["name"] == "Priya"
    # E07 card: what is to be delivered, and no agreement signatures yet.
    assert card["deliverables"] == body["deliverables"] and card["agreement_version"] is None
    assert card["brand_approved_at"] is None and card["views"] is None
    assert client.get("/api/v1/collaborations", headers=creator).json()["columns"]["ACTIVE"][0]["my_side"] == "CREATOR"  # fmt: skip
    assert client.get(f"/api/v1/collaborations/{cid}", headers=rival).status_code == 403

    # Agreement: template draft from stored facts, approved by both sides.
    drafted = client.post(f"/api/v1/collaborations/{cid}/agreement/draft", headers=brand)
    assert drafted.status_code == 200, drafted.text
    ag = drafted.json()["agreement"]
    assert ag["version"] == 1 and ag["status"] == "DRAFT" and ag["generated_by"] == "TEMPLATE"
    assert "Aurum Foods" in ag["draft_text"] and "Priya" in ag["draft_text"]
    assert (
        "INR 22,000" in ag["draft_text"] and "2 x INSTAGRAM_REEL on INSTAGRAM" in ag["draft_text"]
    )
    assert ag["evidence_refs"][0] == {
        "kind": "proposal_version",
        "proposal_id": pid,
        "version_no": 2,
    }
    # Each clause says where it came from; template clauses are flagged.
    clauses = {c["number"]: c for c in ag["clauses"]}
    assert clauses[4]["title"] == "Fee" and clauses[4]["sources"] == [{"kind": "PROPOSAL", "label": "proposal v2", "flagged": False}]  # fmt: skip
    assert clauses[5]["sources"][0]["flagged"] is True and clauses[1]["sources"][0]["kind"] == "PROFILE"  # fmt: skip
    assert drafted.json()["context"]["card_total"] is None
    assert client.post(f"/api/v1/collaborations/{cid}/agreement/approve", headers=creator).json()["agreement"]["status"] == "DRAFT"  # fmt: skip
    both = client.post(f"/api/v1/collaborations/{cid}/agreement/approve", headers=brand).json()
    assert both["agreement"]["status"] == "APPROVED" and both["agreement"]["brand_approved_at"]
    assert both["permissions"]["can_approve_agreement"] is False
    signed = client.get("/api/v1/collaborations", headers=brand).json()["columns"]["ACTIVE"][0]
    assert signed["agreement_version"] == 1 and signed["agreement_status"] == "APPROVED"
    assert signed["brand_approved_at"] and signed["creator_approved_at"]
    assert client.post(f"/api/v1/collaborations/{cid}/agreement/draft", headers=creator).json()["agreement"]["version"] == 2  # fmt: skip

    # Kanban: the creator delivers, the brand completes and records the payment.
    detail = client.get(f"/api/v1/collaborations/{cid}", headers=creator).json()
    assert detail["permissions"]["next_status"] == "IN_PRODUCTION"
    assert client.get(f"/api/v1/collaborations/{cid}", headers=brand).json()["permissions"]["next_status"] is None  # fmt: skip
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"status": "IN_REVIEW"}, headers=creator).status_code == 409  # fmt: skip
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"status": "IN_PRODUCTION"}, headers=creator).json()["status"] == "IN_PRODUCTION"  # fmt: skip
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"status": "IN_REVIEW"}, headers=brand).status_code == 409  # fmt: skip
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"status": "IN_REVIEW"}, headers=creator).json()["status"] == "IN_REVIEW"  # fmt: skip
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"status": "COMPLETED"}, headers=creator).status_code == 409  # fmt: skip
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"paid": True}, headers=creator).status_code == 403  # fmt: skip
    done = client.patch(f"/api/v1/collaborations/{cid}", json={"status": "COMPLETED", "paid": True}, headers=brand).json()  # fmt: skip
    assert (
        done["status"] == "COMPLETED"
        and done["paid_at"]
        and done["permissions"]["next_status"] is None
    )
    assert client.patch(f"/api/v1/collaborations/{cid}", json={"status": "CANCELLED"}, headers=brand).status_code == 409  # fmt: skip
    assert client.post(f"/api/v1/collaborations/{cid}/agreement/draft", headers=brand).status_code == 409  # fmt: skip
    noted = client.post(f"/api/v1/collaborations/{cid}/messages", json={"body": "Paid, thank you!"}, headers=brand).json()  # fmt: skip
    assert noted["messages"][-1]["body"] == "Paid, thank you!"
    # C07: the thread continues from the proposal, so its messages come first.
    assert [m["body"] for m in noted["messages"]] == ["Can you do 2 reels + 1 story?", "Paid, thank you!"]  # fmt: skip
    assert noted["deliverables"] == body["deliverables"]

    # C08: each side rates privately; the other side only learns that a rating exists.
    assert done["outcome"]["posts"] == 0 and done["outcome"]["my_rating"] is None
    rated = client.post(f"/api/v1/collaborations/{cid}/rating", json={"rating": 5, "note": "Fast approvals", "again": "YES"}, headers=creator)  # fmt: skip
    assert rated.status_code == 200, rated.text
    assert rated.json()["outcome"]["my_rating"] == 5 and rated.json()["outcome"]["my_again"] == "YES"
    seen = client.get(f"/api/v1/collaborations/{cid}", headers=brand).json()["outcome"]
    assert seen["other_rated"] is True and seen["my_rating"] is None and seen["my_note"] is None
    assert client.post(f"/api/v1/collaborations/{cid}/rating", json={"rating": 6}, headers=brand).status_code == 422  # fmt: skip

    # E08: the owning brand sees the campaign creator by creator; nobody else does.
    results = client.get(f"/api/v1/campaigns/{campaign}/results", headers=brand)
    assert results.status_code == 200, results.text
    r = results.json()
    assert r["total"] == 1 and r["completed"] == 1 and r["committed"] == 22000.0 and r["paid_total"] == 22000.0
    assert r["rows"][0]["creator_name"] == "Priya" and r["rows"][0]["posts"] == 0
    assert client.get(f"/api/v1/campaigns/{campaign}/results", headers=rival).status_code == 403
    assert client.get(f"/api/v1/campaigns/{campaign}/results", headers=creator).status_code == 403


def test_creator_pitch_reject_withdraw_and_boxes(client, world):
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    campaign = world["diwali"]
    pitch = {"message": "Diwali hamper unboxing", "amount": 9000,
             "deliverables": [{"content_type": "INSTAGRAM_REEL", "quantity": 1}]}  # fmt: skip

    assert client.post(f"/api/v1/campaigns/{campaign}/proposals", json=pitch, headers=brand).status_code == 403  # fmt: skip
    assert client.post(f"/api/v1/campaigns/{uuid4()}/proposals", json=pitch, headers=creator).status_code == 404  # fmt: skip
    first = client.post(f"/api/v1/campaigns/{campaign}/proposals", json=pitch, headers=creator)
    assert first.status_code == 201, first.text
    p = first.json()
    assert p["initiated_by"] == "CREATOR" and p["box"] == "outgoing" and p["my_side"] == "CREATOR"
    assert p["brand"]["name"] == "Aurum Foods" and p["campaign"]["title"] == "Diwali gifting"

    # The brand's inbox has it; the brand cannot withdraw someone else's offer, but can reject.
    inbox = client.get("/api/v1/proposals?box=incoming", headers=brand).json()
    assert [i["id"] for i in inbox["items"]] == [p["id"]] and inbox["items"][0][
        "my_side"
    ] == "BRAND"
    assert client.get("/api/v1/proposals?box=outgoing", headers=brand).json()["items"] == []
    assert client.post(f"/api/v1/proposals/{p['id']}/withdraw", headers=brand).status_code == 409
    assert client.post(f"/api/v1/proposals/{p['id']}/reject", headers=creator).status_code == 409
    rejected = client.post(f"/api/v1/proposals/{p['id']}/reject", headers=brand).json()
    assert rejected["status"] == "REJECTED" and rejected["responded_at"]

    # A closed pair may be pitched again; the pitcher may withdraw their own open offer.
    second = client.post(f"/api/v1/campaigns/{campaign}/proposals", json=pitch, headers=creator)
    assert second.status_code == 201
    assert client.post(f"/api/v1/proposals/{second.json()['id']}/withdraw", headers=creator).json()["status"] == "WITHDRAWN"  # fmt: skip
    counts = client.get("/api/v1/proposals", headers=creator).json()["counts"]
    assert counts == {"REJECTED": 1, "WITHDRAWN": 1}
    assert client.get("/api/v1/proposals?status=REJECTED", headers=brand).json()["items"][0]["status"] == "REJECTED"  # fmt: skip


def test_invitations_from_workflow_drafts(client, world, session_factory):
    brand = login(client, "aarav@aurumfoods.in")
    campaign = world["launch"]
    with session_factory() as db:
        for creator_id, draft in ((world["priya"], "Hi Priya, we loved your reels."),):
            db.add(MatchScore(campaign_id=campaign, creator_id=creator_id, direction="BRAND_TO_CREATOR",
                              eligibility_status=EligibilityStatus.PASS, feature_version="feat-v1",
                              model_version="rules-v1", scoring_profile="UNIVERSAL", final_rank=1,
                              components={"proposal_draft": {"text": draft, "run_id": "r1"}}))  # fmt: skip
        # a row without a draft is ignored
        db.add(MatchScore(campaign_id=campaign, creator_id=world["priya"], direction="CREATOR_TO_BRAND",
                          eligibility_status=EligibilityStatus.PASS, feature_version="feat-v1",
                          model_version="rules-v1", scoring_profile="UNIVERSAL", components={}))  # fmt: skip
        db.commit()

    sent = client.post(f"/api/v1/campaigns/{campaign}/invitations/from-drafts", headers=brand)
    assert sent.status_code == 200, sent.text
    out = sent.json()
    assert len(out["created"]) == 1 and out["skipped"] == 0
    created = out["created"][0]
    assert created["initiated_by"] == "BRAND" and created["ai_assisted"] is True
    detail = client.get(f"/api/v1/proposals/{created['id']}", headers=brand).json()
    assert detail["message"] == "Hi Priya, we loved your reels." and detail["match_score_id"]

    # Sending again skips the pair that is already open.
    again = client.post(
        f"/api/v1/campaigns/{campaign}/invitations/from-drafts", headers=brand
    ).json()
    assert again["created"] == [] and again["skipped"] == 1


def test_detail_context_prices_the_offer_at_the_creators_card(client, world, session_factory):
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    campaign = world["launch"]
    with session_factory() as db:
        db.add(CampaignRequirement(campaign_id=campaign, max_rate_inr=Decimal("18000"),
                                   exclusivity_days=30, mandatory_constraints=["No health claims"]))  # fmt: skip
        db.add_all([
            RateCardItem(creator_id=world["priya"], platform=Platform.INSTAGRAM, content_type=ContentType.REEL, rate_amount=Decimal("12000")),
            RateCardItem(creator_id=world["priya"], platform=Platform.INSTAGRAM, content_type=ContentType.STORY, rate_amount=Decimal("3000")),
        ])  # fmt: skip
        score = MatchScore(campaign_id=campaign, creator_id=world["priya"], direction="BRAND_TO_CREATOR",
                           eligibility_status=EligibilityStatus.PASS, feature_version="feat-v1",
                           model_version="rules-v1", scoring_profile="UNIVERSAL", final_rank=2,
                           reciprocal_score=Decimal("0.78"), brand_side_score=Decimal("0.81"),
                           creator_side_score=Decimal("0.75"), components={})  # fmt: skip
        db.add(score)
        db.flush()
        db.add(MatchEvidence(match_score_id=score.id, kind="ENGAGE", label="4.7% engagement"))
        db.commit()
    body = {
        "creator_id": str(world["priya"]),
        "amount": 15000,
        "deliverables": [
            {"content_type": "INSTAGRAM_REEL", "quantity": 1, "platform": "INSTAGRAM"},
            {"content_type": "INSTAGRAM_STORY", "quantity": 2, "platform": "INSTAGRAM"},
        ],
    }
    pid = client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=brand).json()["id"]  # fmt: skip

    ctx = client.get(f"/api/v1/proposals/{pid}", headers=creator).json()["context"]
    assert [(line["unit_rate"], line["line_total"]) for line in ctx["card_lines"]] == [(12000.0, 12000.0), (3000.0, 6000.0)]  # fmt: skip
    assert ctx["card_total"] == 18000.0 and ctx["cap"] == 18000.0 and ctx["exclusivity_days"] == 30
    assert ctx["constraints"] == ["No health claims"] and ctx["brand_verified"] is False
    m = ctx["match"]
    assert m["rank"] == 2 and m["ranked"] == 1 and m["reciprocal"] == 0.78
    assert m["evidence"] == [{"kind": "ENGAGE", "label": "4.7% engagement", "value_text": None}]

    # The list row keeps the opening amount next to the latest one (E06 "15,000 -> 18,000").
    client.post(f"/api/v1/proposals/{pid}/counter", json={"amount": 18000}, headers=creator)
    row = client.get("/api/v1/proposals", headers=brand).json()["items"][0]
    assert row["opening_amount"] == 15000.0 and row["amount"] == 18000.0 and row["match"] is None
