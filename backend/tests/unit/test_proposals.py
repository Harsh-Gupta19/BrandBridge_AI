"""Proposals and the agreement on SQLite (Flow 07): the state machine, who may act, the
collaboration and agreement v1 created on accept (C05), the agreement's sources and approval
(C06), drafts seen only by their author, and the LangChain agreement rewrite with its checks.

    pytest tests/unit/test_proposals.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.ai.prompts.agreement_draft_v1 import AgreementDraftOutput
from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import collaborations as collab_endpoints
from app.api.v1.endpoints import proposals as proposal_endpoints
from app.core.config import settings
from app.core.security import hash_password
from app.database.base import Base
from app.models.ai_execution_log import AIExecutionLog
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
from app.services.collaboration import CollaborationService, rewrite_clauses
from tests.unit.test_ai_chains import FakeLLM

TABLES = {
    "users", "user_roles", "creator_profiles", "brand_profiles", "campaigns",
    "campaign_requirements", "proposals", "proposal_versions", "messages", "collaborations",
    "agreements", "match_scores", "match_evidence", "documents", "document_chunks", "rate_card_items",
    "collaboration_outcomes", "ai_execution_logs", "model_versions",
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
        db.add(CampaignRequirement(campaign_id=launch.id, deliverables=[
            {"content_type": "INSTAGRAM_REEL", "count": 2}]))
        diwali = _campaign(db, brand, "Diwali gifting")
        draft = _campaign(db, brand, "Not yet", status=CampaignStatus.DRAFT)
        db.commit()
        return {
            "brand": brand.id, "rival": rival.id, "priya": priya.id, "launch": launch.id,
            "diwali": diwali.id, "draft": draft.id,
        }  # fmt: skip


@pytest.fixture()
def client(session_factory, monkeypatch):
    # E05 invitations read stored matches, so their routes follow the matching flag.
    monkeypatch.setattr(settings, "matching_v2_enabled", True)
    monkeypatch.setattr(settings, "ai_chains_enabled", False)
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


def test_invite_counter_accept_then_collaboration_and_agreement(client, world):
    brand = login(client, "aarav@aurumfoods.in")
    rival = login(client, "rival@nourishbites.in")
    creator = login(client, "priya@example.com")
    campaign = world["launch"]
    body = {"creator_id": str(world["priya"]), "message": "Love your millet reels", "amount": 18000}
    deliverables = [{"content_type": "INSTAGRAM_REEL", "quantity": 2}]  # the brief's (E05)

    # Only the owning brand, only on a published campaign, only one open proposal per pair.
    assert client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=rival).status_code == 404  # fmt: skip
    assert client.post(f"/api/v1/campaigns/{world['draft']}/invitations", json=body, headers=brand).status_code == 409  # fmt: skip
    created = client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=brand)
    assert created.status_code == 201, created.text
    p = client.get(f"/api/v1/proposals/{created.json()['proposal_id']}", headers=brand).json()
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
    assert c["deliverables"] == deliverables  # unchanged terms are carried over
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

    assert client.get(f"/api/v1/collaborations/{cid}", headers=rival).status_code == 403

    # C05 drafted agreement v1 in the same transaction (the template: AI is off here).
    opened = client.get(f"/api/v1/collaborations/{cid}", headers=brand).json()
    assert opened["status"] == "ACTIVE" and opened["agreed_amount"] == 22000.0
    ag = opened["agreement"]
    assert ag["version"] == 1 and ag["status"] == "DRAFT" and ag["generated_by"] == "TEMPLATE"
    assert "Aurum Foods" in ag["draft_text"] and "Priya" in ag["draft_text"]
    assert "INR 22,000" in ag["draft_text"] and "2 x INSTAGRAM_REEL" in ag["draft_text"]
    assert ag["evidence_refs"][0] == {
        "kind": "proposal_version",
        "proposal_id": pid,
        "version_no": 2,
    }
    # Each clause says where it came from; template clauses are flagged.
    clauses = {c["number"]: c for c in ag["clauses"]}
    assert clauses[4]["title"] == "Fee" and clauses[4]["sources"] == [{"kind": "PROPOSAL", "label": "proposal v2", "flagged": False}]  # fmt: skip
    assert clauses[5]["sources"][0]["flagged"] is True and clauses[1]["sources"][0]["kind"] == "PROFILE"  # fmt: skip
    assert opened["context"]["card_total"] is None
    assert client.post(f"/api/v1/collaborations/{cid}/agreement/approve", headers=creator).json()["agreement"]["status"] == "DRAFT"  # fmt: skip
    both = client.post(f"/api/v1/collaborations/{cid}/agreement/approve", headers=brand).json()
    assert both["agreement"]["status"] == "APPROVED" and both["agreement"]["brand_approved_at"]
    assert both["permissions"]["can_approve_agreement"] is False
    # Request a change: v2, both approvals reset.
    v2 = client.post(f"/api/v1/collaborations/{cid}/agreement/draft", headers=creator).json()
    assert v2["agreement"]["version"] == 2 and v2["agreement"]["brand_approved_at"] is None
    noted = client.post(f"/api/v1/collaborations/{cid}/messages", json={"body": "Clause 5 is fine"}, headers=brand).json()  # fmt: skip
    # The thread continues from the proposal, so its messages come first.
    assert [m["body"] for m in noted["messages"]] == ["Can you do 2 reels + 1 story?", "Clause 5 is fine"]  # fmt: skip
    assert noted["deliverables"] == deliverables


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


def test_detail_context_prices_the_offer_at_the_creators_card(client, world, session_factory):
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    campaign = world["launch"]
    with session_factory() as db:
        req = db.query(CampaignRequirement).filter_by(campaign_id=campaign).one()
        req.max_rate_inr, req.exclusivity_days = Decimal("18000"), 30
        req.mandatory_constraints = ["No health claims"]
        req.deliverables = [{"content_type": "INSTAGRAM_REEL", "count": 1},
                            {"content_type": "INSTAGRAM_STORY", "count": 2}]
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
    body = {"creator_id": str(world["priya"]), "amount": 15000}
    pid = client.post(f"/api/v1/campaigns/{campaign}/invitations", json=body, headers=brand).json()["proposal_id"]  # fmt: skip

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
    assert row["opening_amount"] == 15000.0 and row["amount"] == 18000.0 and row["match"] == 0.78


def test_c01_draft_is_private_resumed_and_stays_ai_assisted(client, world, session_factory):
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    campaign = world["diwali"]
    with session_factory() as db:
        priya_user = db.query(User).filter_by(email="priya@example.com").one()
        run = AIExecutionLog(workflow_type="PROPOSAL_DRAFT", status="OK", subject_type="campaign",
                             subject_id=campaign, actor_user_id=priya_user.id, details={})
        db.add(run)
        db.commit()
        run_id = str(run.id)
    saved = client.post(f"/api/v1/campaigns/{campaign}/proposals", headers=creator, json={
        "message": "AI words", "status": "DRAFT", "ai_draft_run_id": run_id})
    assert saved.status_code == 201 and saved.json()["status"] == "DRAFT"
    pid = saved.json()["id"]
    # Only its author sees a draft; sending needs an amount.
    assert client.get("/api/v1/proposals", headers=brand).json()["items"] == []
    assert client.get(f"/api/v1/proposals/{pid}", headers=brand).status_code == 404
    assert client.post(f"/api/v1/campaigns/{campaign}/proposals", headers=creator,
                       json={"message": "x"}).status_code == 409
    sent = client.post(f"/api/v1/campaigns/{campaign}/proposals", headers=creator,
                       json={"message": "My words", "amount": 9000}).json()
    assert sent["id"] == pid and sent["status"] == "SUBMITTED" and sent["ai_assisted"] is True
    assert len(sent["versions"]) == 1 and sent["versions"][0]["message"] == "My words"
    assert client.get("/api/v1/proposals", headers=brand).json()["items"][0]["id"] == pid


# ---- C06: the LangChain agreement rewrite (agreement_draft_v1) -----------------------------

TEMPLATE = (
    '1. Parties. Aurum Foods (the brand) and Priya (the creator) collaborate on the campaign "X".\n'
    "2. Deliverables. The creator produces 2 x INSTAGRAM_REEL.\n"
    "3. Fee. The brand pays INR 22,000 on completion."
)
KEEP = ["Aurum Foods", "Priya"]


def test_rewrite_keeps_numbers_titles_and_names_or_falls_back():
    good = ["Aurum Foods and Priya work together on X.", "Priya makes 2 x INSTAGRAM_REEL.",
            "Aurum Foods pays INR 22,000 when the work is done."]
    text, reason, _ = rewrite_clauses(TEMPLATE, good, [], KEEP)
    assert reason is None and text.splitlines()[2] == (
        "3. Fee. Aurum Foods pays INR 22,000 when the work is done.")
    bad_number = [*good[:2], "Aurum Foods pays INR 25,000."]
    assert rewrite_clauses(TEMPLATE, bad_number, [], KEEP)[1:] == (
        "numeric_validator_rejected", ["NUMBER_NOT_IN_FACTS"])
    assert rewrite_clauses(TEMPLATE, good[:2], [], KEEP)[1] == "invalid_output"
    no_name = ["They work together.", *good[1:]]
    assert rewrite_clauses(TEMPLATE, [n.replace("Priya", "she") for n in no_name], [],
                           KEEP)[0] == TEMPLATE


def _accepted(client, world) -> str:
    brand = login(client, "aarav@aurumfoods.in")
    creator = login(client, "priya@example.com")
    body = {"creator_id": str(world["priya"]), "amount": 18000}
    pid = client.post(f"/api/v1/campaigns/{world['launch']}/invitations", json=body,
                      headers=brand).json()["proposal_id"]
    return client.post(f"/api/v1/proposals/{pid}/accept", headers=creator).json()["collaboration_id"]


def _ai_clauses(amount: str) -> AgreementDraftOutput:
    return AgreementDraftOutput(clauses=[
        "Aurum Foods and Priya work together on Ragi chips launch.",
        "Priya makes 2 x INSTAGRAM_REEL.",
        "Content goes live between 2026-12-01 and 2026-12-20.",
        f"Aurum Foods pays {amount} when the work is done.",
        "Each post is marked as a paid partnership.",
        "Both approve this draft before work starts.",
    ])


@pytest.mark.parametrize("amount, generated_by, status, category", [
    ("INR 18,000", "AI_DRAFT", "OK", None),
    ("INR 81,000", "TEMPLATE", "FALLBACK", "numeric_validator_rejected"),
])
def test_agreement_draft_by_ai_with_the_number_check(client, world, session_factory, monkeypatch,
                                                     amount, generated_by, status, category):
    cid = _accepted(client, world)  # v1 by the template (AI off for the accept)
    monkeypatch.setattr(settings, "ai_chains_enabled", True)
    with session_factory() as db:
        user = db.query(User).filter_by(email="aarav@aurumfoods.in").one()
        service = CollaborationService(db, guidelines=lambda *_: [],
                                       model=FakeLLM(_ai_clauses(amount)))
        out = service.draft_agreement(user, UUID(cid))
        assert out.agreement.version == 2 and out.agreement.generated_by == generated_by
        assert out.agreement.clauses[3].title == "Fee"
        assert out.agreement.clauses[3].sources[0].label == "proposal v1"
        row = db.query(AIExecutionLog).order_by(AIExecutionLog.created_at.desc()).first()
        assert (row.workflow_type, row.prompt_version, row.status, row.error_category) == (
            "PROPOSAL_DRAFT", "agreement_draft_v1", status, category)
        assert row.subject_type == "collaboration" and str(row.subject_id) == cid


def test_agreement_with_ai_off_is_the_template_and_logged(client, world, session_factory):
    cid = _accepted(client, world)
    with session_factory() as db:
        row = db.query(AIExecutionLog).filter_by(subject_type="collaboration").one()
        assert (row.status, row.error_category, str(row.subject_id)) == (
            "FALLBACK", "unconfigured", cid)
