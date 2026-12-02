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
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import brands as brand_endpoints
from app.api.v1.endpoints import campaigns as campaign_endpoints
from app.database.base import Base
from app.database.session import get_db
from app.models.campaign import Campaign
from app.models.campaign_competitor_policy import CampaignCompetitorPolicy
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
        "model_versions",
        "proposals",
        "collaborations",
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
    assert parsed["parser_version"] == "brief-rules-0.3" and parsed["parsed_at"]
    assert parsed["budget_max"] == 300_000 and parsed["objective"] == "LAUNCH"
    assert parsed["requirements"]["max_rate_inr"] == 18_000
    assert parsed["requirements"]["confirmed_at"] is None
    assert {e["field"] for e in parsed["extraction"]} >= {"budget", "rules", "competitors"}
    # Category words are read as taxonomy ids, with the words they came from.
    assert parsed["requirements"]["preferred_categories"][0] == "food_and_cooking"
    reading = parsed["category_readings"][0]
    assert reading["term_id"] == "food_and_cooking" and reading["name"] == "Food & cooking"
    assert reading["words"] and all(w.lower() in BRIEF.lower() for w in reading["words"])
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
    # D08 writes: ids are kept, older words become ids, ambiguous and unknown words are refused.
    for field, value, words in (
        ("preferred_categories", ["entertainment"], "pick one of Music & dance, Comedy, Film & TV"),
        ("preferred_categories", ["knitting"], "is not a creator category we know"),
        ("category", "entertainment", "too broad"),
        ("category", "unclear", "is not a campaign category we know"),
    ):
        bad = check_from(parsed)
        bad["requirements"][field] = value
        refused = client.put(
            f"/api/v1/campaigns/{draft['id']}", json={"step": "CHECK_BRIEF", "check": bad},
            headers=headers,
        )
        assert refused.status_code == 422 and words in refused.text, refused.text
    check = check_from(parsed, budget_min=150_000, is_discoverable=False)
    check["requirements"]["category"] = "food"
    check["requirements"]["preferred_categories"] = ["food", "Fitness", "kids_and_parenting", "yoga"]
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
    assert ready["requirements"]["category"] == "food_and_cooking"
    assert ready["requirements"]["preferred_categories"] == [
        "food_and_cooking", "health_and_wellness", "kids_and_parenting"]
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


# ---- The bundle built on D07 ---------------------------------------------------------------


def test_the_d07_bundle_keeps_its_counts_through_the_brief_reading(client):
    headers = sign_up(client, "bundle@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]
    bundle = [
        {"content_type": "INSTAGRAM_REEL", "count": 1},
        {"content_type": "INSTAGRAM_STORY", "count": 2},
        {"content_type": "YOUTUBE_VIDEO", "count": 1},
    ]

    draft = client.post(
        "/api/v1/campaigns",
        json={"step": "DESCRIBE", "describe": describe(product_id) | {"deliverables": bundle}},
        headers=headers,
    )
    assert draft.status_code == 201, draft.text
    draft = draft.json()
    # A saved draft reopens with the same bundle; its types are the content formats.
    assert draft["requirements"]["deliverables"] == bundle
    assert draft["content_formats"] == ["INSTAGRAM_REEL", "INSTAGRAM_STORY", "YOUTUBE_VIDEO"]

    parsed = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={
            "step": "DESCRIBE",
            "describe": describe(product_id) | {"deliverables": bundle},
            "read_brief": True,
        },
        headers=headers,
    ).json()
    assert parsed["status"] == "PARSED"
    # Reading the brief starts D08 from the brand's bundle instead of clearing the counts.
    assert parsed["requirements"]["deliverables"] == bundle
    assert set(parsed["requirements"]["content_types"]) >= {
        "INSTAGRAM_REEL", "INSTAGRAM_STORY", "YOUTUBE_VIDEO"
    }

    # Without a bundle (older clients) the ticks still work and the counts are confirmed on D08.
    ticks = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={
            "step": "DESCRIBE",
            "describe": describe(product_id) | {"content_formats": ["YOUTUBE_SHORT"]},
            "read_brief": True,
        },
        headers=headers,
    ).json()
    assert ticks["content_formats"] == ["YOUTUBE_SHORT"]
    assert ticks["requirements"]["deliverables"] == []


def test_a_bundle_with_a_type_twice_or_a_bad_count_is_refused(client):
    headers = sign_up(client, "twice@aurumfoods.in")
    complete_brand(client, headers)
    for bundle in (
        [{"content_type": "INSTAGRAM_REEL", "count": 1},
         {"content_type": "INSTAGRAM_REEL", "count": 2}],
        [{"content_type": "INSTAGRAM_REEL", "count": 0}],
        [{"content_type": "INSTAGRAM_REEL", "count": 21}],
    ):
        response = client.post(
            "/api/v1/campaigns",
            json={"step": "DESCRIBE", "describe": describe() | {"deliverables": bundle}},
            headers=headers,
        )
        assert response.status_code == 422, bundle


# ---- D06 row actions and the campaign page: duplicate, close, archive ---------------------
# A live campaign stays locked; to change its terms the brand duplicates it. The copy's
# requirements are read but not confirmed, so a person confirms them again on D08.


def _published(client, headers) -> dict:
    """A campaign taken through D07 -> D08 -> D09 and published."""
    product_id = complete_brand(client, headers)["products"][0]["id"]
    draft = client.post(
        "/api/v1/campaigns", json={"step": "DESCRIBE", "describe": describe(product_id)},
        headers=headers,
    ).json()
    parsed = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "DESCRIBE", "describe": describe(product_id), "read_brief": True},
        headers=headers,
    ).json()
    check = check_from(parsed)
    check["requirements"]["exclusivity_days"] = 30
    client.put(
        f"/api/v1/campaigns/{draft['id']}", json={"step": "CHECK_BRIEF", "check": check},
        headers=headers,
    )
    published = client.put(
        f"/api/v1/campaigns/{draft['id']}",
        json={"step": "SHORTLIST", "discovery": {"mode": "CONVENTIONAL",
                                                  "enable_fairness_rerank": False},
              "publish": True},
        headers=headers,
    ).json()
    assert published["status"] == "PUBLISHED", published
    return published


def test_duplicate_makes_an_unconfirmed_draft_with_the_same_terms(client, session_factory):
    headers = sign_up(client, "aarav@aurumfoods.in")
    live = _published(client, headers)

    response = client.post(f"/api/v1/campaigns/{live['id']}/duplicate", headers=headers)
    assert response.status_code == 201, response.text
    copy = response.json()
    assert copy["id"] != live["id"] and copy["title"] == "Diwali ragi chips (copy)"
    # Read, not confirmed: it opens on D08 for a person to confirm again.
    assert (copy["status"], copy["step"]) == ("PARSED", "CHECK_BRIEF")
    assert copy["confirmed_at"] is None and copy["requirements"]["confirmed_at"] is None
    assert copy["published_at"] is None
    # The brief, the terms and the settings come across.
    assert copy["raw_brief"] == live["raw_brief"] and copy["product_id"] == live["product_id"]
    assert copy["budget_max"] == live["budget_max"]
    assert copy["requirements"]["max_rate_inr"] == live["requirements"]["max_rate_inr"]
    assert copy["requirements"]["exclusivity_days"] == 30
    assert copy["extraction"] == live["extraction"]
    assert copy["discovery_policy"]["mode"] == "CONVENTIONAL"
    assert [p["competitor"]["brand"] for p in copy["competitor_policies"]] == [
        p["competitor"]["brand"] for p in live["competitor_policies"]]
    # The original is untouched and still live.
    again = client.get(f"/api/v1/campaigns/{live['id']}", headers=headers).json()
    assert again["status"] == "PUBLISHED" and again["confirmed_at"] == live["confirmed_at"]
    with session_factory() as db:
        rows = db.execute(select(CampaignCompetitorPolicy)).scalars().all()
        assert {r.campaign_id for r in rows} == {UUID(live["id"]), UUID(copy["id"])}

    # The copy can be edited like any draft, and publishing still needs a confirmation.
    early = client.put(
        f"/api/v1/campaigns/{copy['id']}", json={"step": "SHORTLIST", "publish": True},
        headers=headers,
    )
    assert early.status_code == 409 and "Confirm the brief" in early.json()["detail"]
    check = check_from(copy, budget_max=400_000)
    confirmed = client.put(
        f"/api/v1/campaigns/{copy['id']}", json={"step": "CHECK_BRIEF", "check": check},
        headers=headers,
    ).json()
    assert confirmed["status"] == "READY" and confirmed["budget_max"] == 400_000


def test_a_draft_without_a_reading_duplicates_as_a_draft(client):
    headers = sign_up(client, "aarav@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]
    draft = client.post(
        "/api/v1/campaigns", json={"step": "DESCRIBE", "describe": describe(product_id)},
        headers=headers,
    ).json()
    copy = client.post(f"/api/v1/campaigns/{draft['id']}/duplicate", headers=headers).json()
    assert (copy["status"], copy["step"]) == ("DRAFT", "DESCRIBE")
    assert copy["raw_brief"] == draft["raw_brief"]


def test_close_then_archive_a_live_campaign(client):
    headers = sign_up(client, "aarav@aurumfoods.in")
    live = _published(client, headers)

    # Archiving a live campaign is refused: close it first.
    early = client.post(f"/api/v1/campaigns/{live['id']}/archive", headers=headers)
    assert early.status_code == 409 and "Close this campaign" in early.json()["detail"]

    closed = client.post(f"/api/v1/campaigns/{live['id']}/close", headers=headers)
    assert closed.status_code == 200 and closed.json()["status"] == "CLOSED"
    # Closing again is a no-op; a closed campaign can't be published again.
    assert client.post(f"/api/v1/campaigns/{live['id']}/close", headers=headers).status_code == 200
    reopen = client.put(
        f"/api/v1/campaigns/{live['id']}", json={"step": "SHORTLIST", "publish": True},
        headers=headers,
    )
    assert reopen.status_code == 409

    archived = client.post(f"/api/v1/campaigns/{live['id']}/archive", headers=headers)
    assert archived.status_code == 200 and archived.json()["status"] == "ARCHIVED"
    [row] = client.get("/api/v1/campaigns", params={"brand": "me"}, headers=headers).json()
    assert row["status"] == "ARCHIVED"
    # An archived campaign can't be closed, and the message says why in plain words.
    again = client.post(f"/api/v1/campaigns/{live['id']}/close", headers=headers)
    assert again.status_code == 409
    assert again.json()["detail"] == "This campaign is already archived."


def test_a_draft_can_be_archived_but_not_closed(client):
    headers = sign_up(client, "aarav@aurumfoods.in")
    product_id = complete_brand(client, headers)["products"][0]["id"]
    draft = client.post(
        "/api/v1/campaigns", json={"step": "DESCRIBE", "describe": describe(product_id)},
        headers=headers,
    ).json()
    refused = client.post(f"/api/v1/campaigns/{draft['id']}/close", headers=headers)
    assert refused.status_code == 409 and "Only a live campaign" in refused.json()["detail"]
    archived = client.post(f"/api/v1/campaigns/{draft['id']}/archive", headers=headers)
    assert archived.status_code == 200 and archived.json()["status"] == "ARCHIVED"


def test_only_the_owning_brand_can_act(client):
    owner = sign_up(client, "aarav@aurumfoods.in")
    live = _published(client, owner)
    other = sign_up(client, "neha@sattva.in", name="Sattva Foods")
    complete_brand(client, other, company=COMPANY | {"brand_name": "Sattva Foods",
                                                     "contact_name": "Neha Rao",
                                                     "contact_email": "neha@sattva.in"})
    for action in ("duplicate", "close", "archive"):
        response = client.post(f"/api/v1/campaigns/{live['id']}/{action}", headers=other)
        assert response.status_code == 403, (action, response.text)
    missing = client.post(
        "/api/v1/campaigns/00000000-0000-4000-8000-000000000000/close", headers=owner)
    assert missing.status_code == 404
    creator = sign_up(client, "priya@example.com", role="CREATOR")
    assert client.post(f"/api/v1/campaigns/{live['id']}/close", headers=creator).status_code == 403
