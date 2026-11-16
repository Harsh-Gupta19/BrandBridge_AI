"""Campaign API end to end: describe -> read the brief -> check -> shortlist -> publish.

Runs against an in-memory SQLite database (JSONB compiles as JSON, see tests/conftest.py for
TSVECTOR), so no network or Postgres is needed.

    pytest tests/unit/test_campaign_api.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper)
from app.ai.embeddings.encoder import EncoderUnavailableError
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import brands as brand_endpoints
from app.api.v1.endpoints import campaigns as campaign_endpoints
from app.database.base import Base
from app.database.session import get_db
from app.models.brand_product_representation import BrandProductRepresentation
from app.models.campaign import Campaign
from app.models.campaign_competitor_policy import CampaignCompetitorPolicy
from app.models.campaign_representation import CampaignRepresentation
from app.models.campaign_requirement import CampaignRequirement
from app.models.competitor_registry import CompetitorRegistry
from app.models.enums import CampaignStatus

BRIEF = (
    "Launching our ragi chips in Mumbai and Pune for Diwali. Budget ₹2–3 lakh, max 18k per "
    "creator. 3 Reels and 2 stories, Marathi or Hindi preferred, at least 20k followers. "
    "No miracle claims. Nothing like Haldiram ads."
)
COMPANY = {
    "brand_name": "Aurum Foods",
    "industry": "food_beverage",
    "city": "Mumbai, Maharashtra",
    "contact_name": "Aarav Mehta",
    "contact_email": "aarav@aurumfoods.in",
}


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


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

    names = {
        "users",
        "user_roles",
        "creator_profiles",
        "brand_profiles",
        "brand_products",
        "documents",
        "document_chunks",
        "social_accounts",
        "social_connections",
        "campaigns",
        "campaign_requirements",
        "campaign_discovery_policy",
        "campaign_competitor_policies",
        "competitor_registry",
        "match_scores",
        "proposals",
        "collaborations",
        "brand_product_representations",
        "campaign_representations",
    }
    tables = [table for name, table in Base.metadata.tables.items() if name in names]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as db:
        db.add_all(
            [
                CompetitorRegistry(
                    parent_entity="Haldiram Snacks",
                    brand="Haldiram's",
                    aliases=["haldirams", "haldiram"],
                ),
                CompetitorRegistry(
                    parent_entity="PepsiCo India",
                    brand="Lay's",
                    product_line="Chips",
                    aliases=["lays", "lay's"],
                ),
            ]
        )
        db.commit()
    yield factory
    engine.dispose()


@pytest.fixture()
def client(session_factory: sessionmaker[Session]) -> TestClient:
    def override_get_db() -> Iterator[Session]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(auth_endpoints.router, prefix="/api/v1")
    api.include_router(brand_endpoints.router, prefix="/api/v1")
    api.include_router(campaign_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    return TestClient(api)


def sign_up(client: TestClient, email: str, role: str = "BRAND", name: str = "Aurum Foods"):
    body = {"email": email, "password": "millet2026", "accepted_terms": True}
    if role == "BRAND":
        body |= {"roles": ["BRAND"], "brand_profile": {"brand_name": name}}
    else:
        body["role"] = role
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['tokens']['access_token']}"}


def complete_brand(client: TestClient, headers, company=COMPANY) -> dict:
    """Company details and a product: enough to create campaigns."""
    brand_id = client.post(
        "/api/v1/brands", json={"setup_step": "CONNECT_ACCOUNTS"}, headers=headers
    ).json()["id"]
    client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "profile": company},
        headers=headers,
    )
    profile = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "PRODUCTS", "products": [{"name": "Ragi chips", "category": "snacks"}]},
        headers=headers,
    ).json()
    assert profile["completeness"]["score"] == pytest.approx(0.85), profile["completeness"]
    return profile


def describe(product_id: str | None = None, brief: str = BRIEF) -> dict:
    return {
        "title": "Diwali ragi chips",
        "product_id": product_id,
        "raw_brief": brief,
        "preferred_platforms": [],
        "content_formats": [],
    }


def check_from(campaign: dict, **changes) -> dict:
    """What D08 sends back: the reading as the brand confirms it. Like the real page, it
    echoes the requirements it was shown, `confirmed_at` included."""
    requirements = dict(campaign["requirements"])
    return {
        "title": campaign["title"],
        "objective": campaign["objective"],
        "budget_min": campaign["budget_min"],
        "budget_max": campaign["budget_max"],
        "starts_on": campaign["starts_on"],
        "ends_on": campaign["ends_on"],
        "requirements": requirements,
        "is_discoverable": True,
    } | changes


# ---- The whole flow -------------------------------------------------------------------


def test_describe_read_check_shortlist_publish(client, session_factory):
    headers = sign_up(client, "aarav@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]

    draft = client.post(
        "/api/v1/campaigns",
        json={"step": "DESCRIBE", "describe": describe(product_id)},
        headers=headers,
    )
    assert draft.status_code == 201, draft.text
    draft = draft.json()
    assert (draft["status"], draft["step"]) == ("DRAFT", "DESCRIBE")
    assert draft["raw_brief"] == BRIEF and draft["extraction"] == []
    assert draft["is_discoverable"] is True

    parsed = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "DESCRIBE", "describe": describe(product_id), "read_brief": True},
        headers=headers,
    ).json()
    assert (parsed["status"], parsed["step"]) == ("PARSED", "CHECK_BRIEF")
    assert parsed["parser_version"] == "brief-rules-0.1" and parsed["parsed_at"]
    assert parsed["budget_max"] == 300_000 and parsed["objective"] == "LAUNCH"
    assert parsed["requirements"]["max_rate_inr"] == 18_000
    assert parsed["requirements"]["confirmed_at"] is None
    assert {e["field"] for e in parsed["extraction"]} >= {"budget", "rules", "competitors"}
    # The brief named Haldiram: it starts as "flag paid partnerships in the last 180 days".
    [policy] = parsed["competitor_policies"]
    assert policy["competitor"]["brand"] == "Haldiram's"
    assert (policy["association_type"], policy["lookback_days"], policy["action"]) == (
        "PAID_PARTNERSHIP",
        180,
        "FLAG",
    )
    # Not yet confirmed by a person: no shortlist, no publishing.
    early = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "SHORTLIST", "publish": True},
        headers=headers,
    )
    assert early.status_code == 409 and "Confirm the brief" in early.json()["detail"]

    lays = client.get("/api/v1/competitors", params={"q": "pepsi"}, headers=headers).json()
    assert [entry["brand"] for entry in lays] == ["Lay's"]
    check = check_from(parsed, budget_min=150_000, is_discoverable=False)
    check["requirements"]["exclusivity_days"] = 30
    # The page echoes confirmed_at; a value sent by the client is ignored.
    check["requirements"]["confirmed_at"] = "2020-01-01T00:00:00Z"
    ready = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={
            "step": "CHECK_BRIEF",
            "check": check,
            "competitors": [
                {
                    "competitor_id": lays[0]["id"],
                    "association_type": "ANY_MENTION",
                    "lookback_days": 90,
                    "action": "EXCLUDE",
                }
            ],
        },
        headers=headers,
    ).json()
    assert (ready["status"], ready["step"]) == ("READY", "SHORTLIST")
    assert ready["confirmed_at"] and ready["requirements"]["confirmed_at"]
    assert not ready["requirements"]["confirmed_at"].startswith("2020")
    assert ready["budget_min"] == 150_000 and ready["is_discoverable"] is False
    assert ready["requirements"]["exclusivity_days"] == 30
    assert [p["competitor"]["brand"] for p in ready["competitor_policies"]] == ["Lay's"]
    # D09 opens on "Adjacent" with fair visibility on.
    assert ready["discovery_policy"]["mode"] == "ADJACENT"
    assert ready["discovery_policy"]["enable_fairness_rerank"] is True

    published = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={
            "step": "SHORTLIST",
            "discovery": {"mode": "FRESH_TO_VERTICAL", "enable_fairness_rerank": False},
            "publish": True,
        },
        headers=headers,
    ).json()
    assert published["status"] == "PUBLISHED" and published["published_at"]
    assert published["discovery_policy"]["novelty_weight"] == pytest.approx(0.4)
    assert published["discovery_running"] is True  # nothing scored yet

    with session_factory() as db:
        requirements = db.get(CampaignRequirement, UUID(draft["id"]))
        assert requirements.confirmed_by_user_id is not None
        stored = db.execute(select(CampaignCompetitorPolicy)).scalar_one()
        assert stored.association_type == "ANY_MENTION"

    # A live campaign's brief can't be re-read: creators may already have seen it.
    reread = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "DESCRIBE", "describe": describe(product_id), "read_brief": True},
        headers=headers,
    )
    assert reread.status_code == 409
    # Nor can its brief text or confirmed requirements change; the shortlist preset can.
    for body in (
        {"step": "DESCRIBE", "describe": describe(product_id)},
        {"step": "CHECK_BRIEF", "check": check_from(published)},
    ):
        edited = client.put(f"/api/v1/campaigns/{draft['id']}", json=body, headers=headers)
        assert edited.status_code == 409 and "already live" in edited.json()["detail"]
    preset = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={
            "step": "SHORTLIST",
            "discovery": {"mode": "CONVENTIONAL", "enable_fairness_rerank": True},
        },
        headers=headers,
    )
    assert preset.status_code == 200 and preset.json()["discovery_policy"]["mode"] == "CONVENTIONAL"

    [row] = client.get("/api/v1/campaigns", params={"brand": "me"}, headers=headers).json()
    assert row["product_name"] == "Ragi chips" and row["status"] == "PUBLISHED"
    assert (row["matched"], row["invited"], row["signed"]) == (0, 0, 0)
    assert client.get("/api/v1/campaigns", params={"status": "DRAFT"}, headers=headers).json() == []

    # A closed campaign isn't brought back by publishing.
    with session_factory() as db:
        db.get(Campaign, UUID(draft["id"])).status = CampaignStatus.CLOSED
        db.commit()
    reopened = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "SHORTLIST", "publish": True},
        headers=headers,
    )
    assert reopened.status_code == 409 and "ended" in reopened.json()["detail"]


# ---- Rules ----------------------------------------------------------------------------


def test_an_incomplete_brand_profile_cannot_create_campaigns(client):
    headers = sign_up(client, "aarav@aurumfoods.in")
    client.post("/api/v1/brands", json={"setup_step": "CONNECT_ACCOUNTS"}, headers=headers)
    refused = client.post(
        "/api/v1/campaigns", json={"step": "DESCRIBE", "describe": describe()}, headers=headers
    )
    assert refused.status_code == 409
    assert "Finish your brand profile" in refused.json()["detail"]


def test_short_briefs_bad_ranges_and_unknown_products_are_refused(client):
    headers = sign_up(client, "aarav@aurumfoods.in")
    complete_brand(client, headers)
    campaign = client.post(
        "/api/v1/campaigns", json={"step": "DESCRIBE", "describe": describe()}, headers=headers
    ).json()
    url = f"/api/v1/campaigns/{campaign['id']}"

    short = client.put(
        url,
        json={"step": "DESCRIBE", "describe": describe(brief="Reels in Pune."), "read_brief": True},
        headers=headers,
    )
    assert short.status_code == 409 and "15 words" in short.json()["detail"]

    unread = client.put(
        url, json={"step": "CHECK_BRIEF", "check": check_from(campaign)}, headers=headers
    )
    assert unread.status_code == 409 and "Read the brief first" in unread.json()["detail"]

    parsed = client.put(
        url, json={"step": "DESCRIBE", "describe": describe(), "read_brief": True}, headers=headers
    ).json()
    upside_down = client.put(
        url,
        json={"step": "CHECK_BRIEF", "check": check_from(parsed, budget_min=500_000)},
        headers=headers,
    )
    assert upside_down.status_code == 409
    assert parsed["status"] == "PARSED"  # nothing was saved
    assert client.get(url, headers=headers).json()["status"] == "PARSED"

    stranger = client.put(
        url,
        json={"step": "DESCRIBE", "describe": describe("00000000-0000-0000-0000-000000000001")},
        headers=headers,
    )
    assert stranger.status_code == 409
    assert stranger.json()["detail"] == "That product isn't one of your active products."

    unknown = client.put(
        url,
        json={
            "step": "CHECK_BRIEF",
            "competitors": [{"competitor_id": "00000000-0000-0000-0000-000000000002"}],
        },
        headers=headers,
    )
    assert unknown.status_code == 409


def test_a_brand_only_sees_its_own_campaigns(client):
    owner = sign_up(client, "aarav@aurumfoods.in")
    complete_brand(client, owner)
    campaign = client.post(
        "/api/v1/campaigns", json={"step": "DESCRIBE", "describe": describe()}, headers=owner
    ).json()

    other = sign_up(client, "b@otherfoods.in", name="Other Foods")
    complete_brand(client, other, COMPANY | {"brand_name": "Other Foods"})
    assert client.get(f"/api/v1/campaigns/{campaign['id']}", headers=other).status_code == 403
    assert client.get("/api/v1/campaigns", headers=other).json() == []
    missing = client.get("/api/v1/campaigns/00000000-0000-0000-0000-000000000003", headers=owner)
    assert missing.status_code == 404

    creator = sign_up(client, "maya@example.com", role="CREATOR")
    assert client.get("/api/v1/campaigns", headers=creator).status_code == 403
    assert client.get("/api/v1/competitors", headers=creator).status_code == 403


# ---- F5b: the campaign vector is written when the campaign is published --------------------


@pytest.fixture(autouse=True)
def _no_real_encoder(monkeypatch):
    """Unit tests never load a model: by default the ML stack is 'not installed', and the
    tests below swap in a fake encoder where they need one."""
    import app.services.campaign_representation as representations

    def no_encoder():
        raise EncoderUnavailableError("no ML stack in unit tests")

    monkeypatch.setattr(representations, "get_encoder", no_encoder)


class _FakeEncoder:
    name = "intfloat/multilingual-e5-small"
    dimensions = 384

    def encode(self, texts, *, kind="passage", batch_size=64):
        return [[1.0] + [0.0] * 383 for _ in texts]


class _BrokenEncoder(_FakeEncoder):
    def encode(self, texts, *, kind="passage", batch_size=64):
        raise RuntimeError("model crashed")


def _ready_campaign(client: TestClient, headers, product_id: str) -> str:
    """DESCRIBE -> read -> CHECK_BRIEF: a campaign a brand can publish."""
    draft = client.post(
        "/api/v1/campaigns",
        json={"step": "DESCRIBE", "describe": describe(product_id), "read_brief": True},
        headers=headers,
    ).json()
    ready = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "CHECK_BRIEF", "check": check_from(draft)},
        headers=headers,
    )
    assert ready.status_code == 200 and ready.json()["status"] == "READY", ready.text
    return draft["id"]


def _publish(client: TestClient, headers, campaign_id: str):
    return client.put(
        f"/api/v1/campaigns/{campaign_id}",
        json={"step": "SHORTLIST", "publish": True},
        headers=headers,
    )


def test_publish_writes_the_campaign_vector(client, session_factory, monkeypatch):
    import app.services.campaign_representation as representations

    monkeypatch.setattr(representations, "get_encoder", lambda: _FakeEncoder())
    headers = sign_up(client, "aarav@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]
    campaign_id = _ready_campaign(client, headers, product_id)

    # Not published yet: no vector.
    missing = client.get(f"/api/v1/campaigns/{campaign_id}/representation", headers=headers)
    assert missing.status_code == 404 and "no vector yet" in missing.json()["detail"]

    assert _publish(client, headers, campaign_id).json()["status"] == "PUBLISHED"
    shown = client.get(f"/api/v1/campaigns/{campaign_id}/representation", headers=headers)
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert body["representation_version"] == "multilingual-e5-small/camp-r1"
    assert body["text_source"] == "PRODUCT" and body["product_id"] == product_id
    # The brand's name is masked, the product text is inside, and money stays out.
    assert body["source_text"].startswith("Diwali ragi chips. Objective: LAUNCH.")
    assert "Product: Ragi chips. Category: snacks" in body["source_text"]
    assert "Aurum" not in body["source_text"]
    assert "18" not in body["source_text"].split("Brief:")[-1] or "₹" not in body["source_text"]

    with session_factory() as db:
        rows = db.execute(select(CampaignRepresentation)).scalars().all()
        assert len(rows) == 1 and rows[0].is_current
        assert db.execute(select(BrandProductRepresentation)).scalar_one().is_current

    # Publishing again is a no-op for the vector too.
    assert _publish(client, headers, campaign_id).status_code == 200
    with session_factory() as db:
        assert len(db.execute(select(CampaignRepresentation)).scalars().all()) == 1

    # Another brand cannot read it.
    other = sign_up(client, "rival@nourishbites.in", name="Nourish Bites")
    assert (
        client.get(f"/api/v1/campaigns/{campaign_id}/representation", headers=other).status_code
        == 403
    )


def test_publish_rolls_back_when_the_encoder_fails(client, session_factory, monkeypatch):
    import app.services.campaign_representation as representations

    monkeypatch.setattr(representations, "get_encoder", lambda: _BrokenEncoder())
    headers = sign_up(client, "aarav@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]
    campaign_id = _ready_campaign(client, headers, product_id)

    failed = _publish(client, headers, campaign_id)
    assert failed.status_code == 503, failed.text
    assert "try again" in failed.json()["detail"]
    # Nothing was saved: the campaign is still READY and there is no vector row.
    still = client.get(f"/api/v1/campaigns/{campaign_id}", headers=headers).json()
    assert still["status"] == "READY" and still["published_at"] is None
    with session_factory() as db:
        assert db.execute(select(CampaignRepresentation)).first() is None


def test_publish_without_the_ml_stack_succeeds_and_defers_the_vector(
    client, session_factory, monkeypatch
):
    import app.services.campaign_representation as representations

    def no_encoder():
        raise EncoderUnavailableError("sentence-transformers is not installed")

    monkeypatch.setattr(representations, "get_encoder", no_encoder)
    headers = sign_up(client, "aarav@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]
    campaign_id = _ready_campaign(client, headers, product_id)

    assert _publish(client, headers, campaign_id).json()["status"] == "PUBLISHED"
    assert (
        client.get(f"/api/v1/campaigns/{campaign_id}/representation", headers=headers).status_code
        == 404
    )
    # ...unless the deployment insists on a vector at publish time.
    monkeypatch.setattr("app.services.campaign.settings.require_campaign_vector", True)
    second = _ready_campaign(client, headers, product_id)
    assert _publish(client, headers, second).status_code == 503
