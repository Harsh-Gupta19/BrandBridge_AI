"""Creator setup API end to end: connect, save each step, publish.

Runs against an in-memory SQLite database (JSONB compiles as JSON) with the platform
collectors replaced by fixtures, so no network or Postgres is needed.

    pytest tests/unit/test_creator_api.py
"""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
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
from app.api.v1.endpoints import creators as creator_endpoints
from app.api.v1.endpoints import integrations as integration_endpoints
from app.core.config import settings
from app.database import session as session_module
from app.database.base import Base
from app.database.session import get_db
from app.integrations.social_oauth import bluesky as bluesky_collector
from app.integrations.social_oauth import youtube as youtube_collector
from app.integrations.social_oauth.router import router as social_oauth_router
from app.models.creator_availability import CreatorAvailability
from app.models.creator_content_item import CreatorContentItem
from app.models.rate_card_bundle import RateCardBundle
from app.models.rate_card_item import RateCardItem
from app.models.social_connection import SocialConnection

DID = "did:plc:creator-test"
CHANNEL = "UC" + "a" * 22


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


@pytest.fixture(autouse=True)
def no_pinned_oauth_redirects(monkeypatch) -> None:
    """A developer's .env may pin platforms to its redirect (OAUTH_REDIRECT_FROM_ENV)."""
    from app.integrations.social_oauth import config

    monkeypatch.setattr(config, "OAUTH_REDIRECT_FROM_ENV", frozenset())


@pytest.fixture()
def session_factory(monkeypatch) -> Iterator[sessionmaker[Session]]:
    monkeypatch.setenv("SOCIAL_TOKEN_ENCRYPTION_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        # Postgres server defaults call now(); SQLite has no such function.
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    tables = [
        table
        for name, table in Base.metadata.tables.items()
        if name
        in {
            "users",
            "user_roles",
            "creator_profiles",
            "brand_profiles",
            "creator_preferences",
            "rate_card_items",
            "rate_card_bundles",
            "creator_availability",
            "social_accounts",
            "social_metric_snapshots",
            "creator_content_items",
            "integration_sync_logs",
            "social_connections",
        }
    ]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    # The connection worker opens its own session.
    monkeypatch.setattr(session_module, "SessionLocal", factory)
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
    api.include_router(creator_endpoints.router, prefix="/api/v1")
    api.include_router(integration_endpoints.router, prefix="/api/v1")
    api.include_router(social_oauth_router, prefix="/api/v1/integrations")
    api.dependency_overrides[get_db] = override_get_db
    return TestClient(api)


def sign_up(client: TestClient, email: str = "priya@example.com", **extra) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "millet2026",
            "accepted_terms": True,
            **(extra or {"role": "CREATOR"}),
        },
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['tokens']['access_token']}"}


def bluesky_payload() -> dict:
    posts = [
        ("2026-10-01T00:00:00Z", 10, 2, "Millet dosa recipe for breakfast #millets"),
        ("2026-09-20T00:00:00Z", 0, 0, "Protein snack after the gym #millets"),
    ]
    return {
        "provider": "bluesky",
        "collection": {"did": DID, "collected_at": "2026-10-09T00:00:00+00:00"},
        "profile": {
            "did": DID,
            "handle": "priya.bsky.social",
            "display_name": "Priya on Bluesky",
            "description": "Recipes for people who lift",
            "avatar": "https://example.com/avatar.jpg",
            "followers_count": 3200,
            "posts_count": 2,
            "follows_count": 5,
        },
        "posts": [
            {
                "uri": f"at://{DID}/app.bsky.feed.post/{index}",
                "author": {"did": DID},
                "record": {"text": text, "created_at": date, "langs": ["en"], "facets": []},
                "statistics": {
                    "like_count": likes,
                    "reply_count": replies,
                    "repost_count": 1,
                    "quote_count": 0,
                },
                "embed": {},
            }
            for index, (date, likes, replies, text) in enumerate(posts)
        ],
        "graph": {"followers_sample": [{"did": "x"}], "following_sample": []},
        "collection_diagnostics": {"posts": {"status": "success", "raw_pages": ["big"]}},
        "raw_api_data": {"profile": {"did": DID}},
    }


@pytest.fixture()
def fake_bluesky(monkeypatch):
    monkeypatch.setattr(
        bluesky_collector,
        "get_profile",
        lambda handle: {
            "did": DID,
            "handle": "priya.bsky.social",
            "displayName": "Priya on Bluesky",
            "followersCount": 3200,
            "postsCount": 2,
        },
    )
    monkeypatch.setattr(
        bluesky_collector, "collect_bluesky_data", lambda handle: {"normalized": bluesky_payload()}
    )


def connect_bluesky(client: TestClient, headers: dict[str, str]) -> dict:
    started = client.post(
        "/api/v1/integrations/bluesky/connections",
        json={"handle": "@priya.bsky.social", "mode": "PUBLIC_LOOKUP"},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    assert started.json()["authorization_url"] is None
    # TestClient runs the background worker before returning.
    polled = client.get(f"/api/v1/integrations/connections/{started.json()['id']}", headers=headers)
    assert polled.status_code == 200
    return polled.json()


# ---- Profile basics -------------------------------------------------------------


def test_me_is_404_until_a_profile_exists(client: TestClient) -> None:
    headers = sign_up(client)
    assert client.get("/api/v1/creators/me", headers=headers).status_code == 404


def test_creator_routes_need_the_creator_role(client: TestClient) -> None:
    headers = sign_up(client, role="BRAND")
    assert client.get("/api/v1/creators/me", headers=headers).status_code == 403


def test_setup_needs_a_connected_account(client: TestClient, fake_bluesky) -> None:
    headers = sign_up(client)
    body = {"setup_step": "CONNECT_ACCOUNTS", "profile": {"display_name": "Priya Nair"}}

    refused = client.post("/api/v1/creators", json=body, headers=headers)
    assert refused.status_code == 409
    assert "Connect at least one social account" in refused.json()["detail"]
    # The empty profile exists, but nothing was saved and it hasn't moved on.
    profile = client.get("/api/v1/creators/me", headers=headers).json()
    assert profile["status"] == "NOT_STARTED"
    assert profile["setup_step"] == "CONNECT_ACCOUNTS"
    later = client.put(
        f"/api/v1/creators/{profile['id']}", json={"setup_step": "BASICS"}, headers=headers
    )
    assert later.status_code == 409

    connection = connect_bluesky(client, headers)
    saved = client.post(
        "/api/v1/creators",
        json={**body, "social_accounts": [{"connection_id": connection["id"]}]},
        headers=headers,
    )
    # The profile already existed, so this is an update.
    assert saved.status_code == 200
    assert saved.json()["id"] == profile["id"]
    assert saved.json()["status"] == "DRAFT"
    assert saved.json()["setup_step"] == "FIRST_SYNC"
    assert saved.json()["is_discoverable"] is False


def test_registered_creator_profile_starts_not_started(client: TestClient) -> None:
    headers = sign_up(
        client,
        roles=["CREATOR"],
        creator_profile={"display_name": "Priya", "bio": "", "location": ""},
    )
    profile = client.get("/api/v1/creators/me", headers=headers).json()
    assert profile["status"] == "NOT_STARTED"
    assert profile["setup_step"] == "CONNECT_ACCOUNTS"
    assert profile["completeness"]["score"] == 0


def test_legacy_busy_and_away_ranges_are_presented_without_changing_source_data(
    client: TestClient, session_factory: sessionmaker[Session],
) -> None:
    headers = sign_up(client, roles=["CREATOR"], creator_profile={"display_name": "Legacy creator"})
    creator_id = UUID(client.get("/api/v1/creators/me", headers=headers).json()["id"])
    today = datetime.now(UTC).date()
    with session_factory() as db:
        db.add_all([CreatorAvailability(creator_id=creator_id, start_date=today,
                                       end_date=today, status=status)
                    for status in ["BUSY", "AWAY", "AVAILABLE"]])
        db.commit()
    response = client.get("/api/v1/creators/me", headers=headers)
    assert response.status_code == 200
    assert sorted(row["status"] for row in response.json()["availability"]) == [
        "AVAILABLE", "UNAVAILABLE", "UNAVAILABLE",
    ]
    with session_factory() as db:
        assert set(db.scalars(select(CreatorAvailability.status))) == {"BUSY", "AWAY", "AVAILABLE"}


def test_another_creators_profile_is_forbidden(client: TestClient) -> None:
    owner = sign_up(client, "owner@example.com")
    client.post("/api/v1/creators", json={"setup_step": "CONNECT_ACCOUNTS"}, headers=owner)
    creator_id = client.get("/api/v1/creators/me", headers=owner).json()["id"]
    other = sign_up(client, "other@example.com")
    response = client.put(
        f"/api/v1/creators/{creator_id}", json={"setup_step": "BASICS"}, headers=other
    )
    assert response.status_code == 403


# ---- Connect + every step ---------------------------------------------------------


def test_full_setup_flow_with_bluesky(client: TestClient, session_factory, fake_bluesky) -> None:
    headers = sign_up(client)
    connection = connect_bluesky(client, headers)

    assert connection["stage"] == "DONE"
    assert connection["progress"] == 100
    assert connection["posts_read"] == connection["posts_total"] == 2
    assert connection["preview"]["handle"] == "priya.bsky.social"
    assert connection["preview"]["followers"] == 3200

    with session_factory() as db:
        row = db.get(SocialConnection, UUID(connection["id"]))
        # Raw pages and follower samples are not stored.
        assert "raw_api_data" not in row.payload
        assert "raw_pages" not in row.payload["collection_diagnostics"]["posts"]

    # B01: the first save creates the profile from the connection.
    created = client.post(
        "/api/v1/creators",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection["id"]}],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    profile = created.json()
    creator_id = profile["id"]
    assert profile["setup_step"] == "FIRST_SYNC"
    assert profile["display_name"] == "Priya on Bluesky"
    assert profile["bio"] == "Recipes for people who lift"
    assert profile["field_sources"]["display_name"] == "BLUESKY"
    assert profile["field_sources"]["bio"] == "BLUESKY"
    [account] = profile["social_accounts"]
    assert account["platform"] == "BLUESKY"
    assert account["status"] == "PUBLIC"
    assert account["permissions"] == ["public_data"]
    assert account["metrics"]["followers"] == 3200
    assert account["content_items_count"] == 2
    analysis = profile["content_analysis"]
    assert analysis["status"] == "READY"
    assert "food" in analysis["suggested_categories"]
    assert profile["content_formats"] == ["BLUESKY_POST"]

    # Saving the same connection again is a no-op, not a duplicate account.
    again = client.put(
        f"/api/v1/creators/{creator_id}",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection["id"]}],
        },
        headers=headers,
    )
    assert len(again.json()["social_accounts"]) == 1

    # Each post keeps typed engagement counts.
    content = client.get(f"/api/v1/creators/{creator_id}/content", headers=headers).json()
    assert content["total"] == 2
    newest = content["items"][0]
    assert newest["like_count"] == 10
    assert newest["comment_count"] == 2
    assert newest["share_count"] == 1
    assert newest["view_count"] is None
    assert newest["url"].startswith("https://bsky.app/profile/")

    # B02 -> B03 basics: an edited field is badged as the creator's own.
    put = lambda body: client.put(  # noqa: E731
        f"/api/v1/creators/{creator_id}", json=body, headers=headers
    )
    profile = put({"setup_step": "FIRST_SYNC"}).json()
    assert profile["setup_step"] == "BASICS"
    profile = put(
        {
            "setup_step": "BASICS",
            "profile": {
                "display_name": "Priya Nair",
                "headline": "High-protein Indian food",
                "gender": "FEMALE",
                "country_code": "in",
                "city": "Pune, Maharashtra",
                "languages": ["en", "hi", "EN"],
                "travel_scope": "STATE",
            },
        }
    ).json()
    assert profile["gender"] == "FEMALE"
    assert "gender" not in profile["field_sources"]  # self-declared, never from a platform
    rejected = put({"setup_step": "BASICS", "profile": {"gender": "OTHER"}})
    assert rejected.status_code == 422, rejected.text
    assert profile["field_sources"]["display_name"] == "CREATOR"
    assert profile["field_sources"]["bio"] == "BLUESKY"
    assert profile["country_code"] == "IN"
    assert profile["languages"] == ["en", "hi"]
    assert profile["setup_step"] == "CONTENT"

    # B04 content.
    profile = put(
        {
            "setup_step": "CONTENT",
            "profile": {
                "categories": ["food", "fitness"],
                "content_topics": ["millets"],
                "content_formats": ["BLUESKY_POST"],
                "custom_formats": ["UGC video", " "],
                "suggestion_decision": "USED",
            },
        }
    ).json()
    assert profile["custom_formats"] == ["UGC video"]
    # Older category words are stored as taxonomy ids.
    assert profile["categories"] == ["food_and_cooking", "health_and_wellness"]
    for sent, expected in (
        (["food_and_cooking__recipes", "yoga", "Fitness"],
         ["food_and_cooking__recipes", "health_and_wellness"]),
        (["gaming"], ["other__gaming"]),
    ):
        again = put({"setup_step": "CONTENT", "profile": {"categories": sent}}).json()
        assert again["categories"] == expected
    for bad, words in ((["entertainment"], "pick one of Music & dance, Comedy, Film & TV"),
                       (["knitting"], "is not a category we know"), (["unclear"], "not a category"),
                       (["sports"], "pick one of Health & wellness / Fitness & workouts"),
                       (["pets"], "pick one of Lifestyle & daily life, Other")):
        refused = put({"setup_step": "CONTENT", "profile": {"categories": bad}})
        assert refused.status_code == 422 and words in refused.text, refused.text
    profile = put(
        {"setup_step": "CONTENT", "profile": {"categories": ["food", "fitness"]}}
    ).json()
    assert profile["content_analysis"]["decision"] == "USED"
    assert profile["completeness"]["sections"][1] == {
        "section": "PROFILE",
        "status": "DONE",
        "weight": 0.3,
    }

    # Publishing below the threshold is refused.
    refused = put({"setup_step": "REVIEW", "publish": True})
    assert refused.status_code == 422

    # B06/B07 rates and availability on one screen.
    rates_body = {
        "setup_step": "RATES_AVAILABILITY",
        "preferences": {
            "min_rate_inr": 5000,
            "max_campaigns_month": 4,
            "responds_within_hours": 24,
            "collaboration_types": ["PAID", "BARTER"],
            "is_paused": False,
        },
        "rate_card": {
            "items": [
                {
                    "format": "BLUESKY_POST",
                    "platform": "BLUESKY",
                    "content_type": "POST",
                    "offered": True,
                    "rate_amount": 3000,
                    "is_negotiable": True,
                    "usage_days": 30,
                },
                {
                    "format": "CUSTOM",
                    "platform": None,
                    "content_type": "OTHER",
                    "label": "UGC video",
                    "offered": True,
                    "rate_amount": 8000,
                    "is_negotiable": False,
                    "usage_days": 90,
                },
                {
                    "format": "YOUTUBE_LIVE",
                    "platform": "YOUTUBE",
                    "content_type": "OTHER",
                    "offered": False,
                    "rate_amount": None,
                },
            ],
            "bundles": [
                {
                    "id": "tmp-1",
                    "name": "Launch pack",
                    "items": [
                        {"rate_key": "BLUESKY_POST", "quantity": 3},
                        {"rate_key": "CUSTOM:UGC video", "quantity": 1},
                    ],
                    "price_inr": 15000,
                    "active": True,
                }
            ],
        },
        "availability": [
            {"start_date": "2026-11-01", "end_date": "2026-11-10", "status": "UNAVAILABLE"},
            {"start_date": "2026-11-11", "end_date": "2026-11-30", "status": "AVAILABLE"},
        ],
    }
    profile = put(rates_body).json()
    assert profile["preferences"]["collaboration_types"] == ["PAID", "BARTER"]
    assert {(r["format"], r["label"], r["rate_amount"]) for r in profile["rate_card"]} == {
        ("BLUESKY_POST", None, 3000.0),
        ("CUSTOM", "UGC video", 8000.0),
    }
    [bundle] = profile["bundles"]
    assert bundle["name"] == "Launch pack" and bundle["price_inr"] == 15000.0
    assert [entry["status"] for entry in profile["availability"]] == ["UNAVAILABLE", "AVAILABLE"]

    # Changing a price closes the old row instead of deleting it.
    rates_body["rate_card"]["items"][0]["rate_amount"] = 3500
    profile = put(rates_body).json()
    with session_factory() as db:
        history = db.scalars(
            select(RateCardItem).where(RateCardItem.rate_format == "BLUESKY_POST")
        ).all()
        assert sorted((float(r.rate_amount), r.active) for r in history) == [
            (3000.0, False),
            (3500.0, True),
        ]

    # A bundle may only use offered formats.
    bad = json.loads(json.dumps(rates_body))
    bad["rate_card"]["bundles"][0]["items"][0]["rate_key"] = "INSTAGRAM_REEL"
    assert put(bad).status_code == 409

    # B08 values, B09 review and publish.
    profile = put(
        {
            "setup_step": "VALUES",
            "preferences": {
                "excluded_categories": ["alcohol"],
                "values_statement": "No crash diets",
            },
        }
    ).json()
    assert profile["setup_step"] == "REVIEW"
    assert profile["completeness"]["score"] == 1.0

    published = put({"setup_step": "REVIEW", "profile": {"is_discoverable": True}, "publish": True})
    assert published.status_code == 200
    assert published.json()["status"] == "PUBLISHED"
    assert published.json()["published_at"] is not None
    assert published.json()["is_discoverable"] is True

    # GET returns the same saved profile.
    mine = client.get("/api/v1/creators/me", headers=headers).json()
    assert mine["status"] == "PUBLISHED"
    assert mine["headline"] == "High-protein Indian food"
    assert mine["gender"] == "FEMALE"

    # Disconnect hides the account; its posts stay.
    disconnected = client.delete(f"/api/v1/integrations/bluesky/{account['id']}", headers=headers)
    assert disconnected.status_code == 204
    assert client.get("/api/v1/creators/me", headers=headers).json()["social_accounts"] == []
    with session_factory() as db:
        assert len(db.scalars(select(CreatorContentItem)).all()) == 2


def test_unfinished_connection_cannot_be_saved(client: TestClient, monkeypatch) -> None:
    headers = sign_up(client)

    def failing(handle):
        raise RuntimeError("Bluesky profile lookup failed with HTTP 400: Profile not found")

    monkeypatch.setattr(bluesky_collector, "get_profile", failing)
    connection = client.post(
        "/api/v1/integrations/bluesky/connections",
        json={"handle": "nobody.bsky.social", "mode": "PUBLIC_LOOKUP"},
        headers=headers,
    ).json()
    polled = client.get(f"/api/v1/integrations/connections/{connection['id']}", headers=headers)
    assert polled.json()["stage"] == "FAILED"
    assert "couldn't find" in polled.json()["error"]

    saved = client.post(
        "/api/v1/creators",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection["id"]}],
        },
        headers=headers,
    )
    assert saved.status_code == 409


def test_unsupported_mode_is_rejected(client: TestClient) -> None:
    headers = sign_up(client)
    response = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "chan", "mode": "PUBLIC_LOOKUP"},
        headers=headers,
    )
    assert response.status_code == 422


def test_connections_are_private_to_their_user(client: TestClient, fake_bluesky) -> None:
    owner = sign_up(client, "owner@example.com")
    connection = connect_bluesky(client, owner)
    other = sign_up(client, "other@example.com")
    response = client.get(f"/api/v1/integrations/connections/{connection['id']}", headers=other)
    assert response.status_code == 404


# ---- YouTube OAuth through the database ---------------------------------------------


@pytest.fixture()
def fake_youtube(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        youtube_collector,
        "youtube_public_lookup",
        lambda handle: {"selected": {"channel_id": CHANNEL, "title": "Priya Cooks"}},
    )
    received = {}

    def consent_url(state, redirect_uri=None):
        received["consent_redirect_uri"] = redirect_uri
        return f"https://accounts.google.com/o/oauth2/auth?state={state}", "verifier"

    monkeypatch.setattr(youtube_collector, "youtube_authorization_request", consent_url)
    credentials = SimpleNamespace(
        # Google reports a naive UTC expiry; keep it in the future whatever today is.
        expiry=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=30),
        to_json=lambda: json.dumps(
            {
                "token": "access",
                "refresh_token": "refresh",
                "client_id": "client",
                "client_secret": "secret",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        ),
    )

    def exchange(*, code, state, code_verifier=None, redirect_uri=None):
        received["verifier"] = code_verifier
        received["exchange_redirect_uri"] = redirect_uri
        return credentials

    monkeypatch.setattr(youtube_collector, "youtube_credentials_from_callback", exchange)
    video = {
        "id": "vid1",
        "snippet": {
            "title": "Millet khichdi recipe",
            "description": "Dinner in 15 minutes #millets",
            "publishedAt": "2026-10-01T00:00:00Z",
            "channelId": CHANNEL,
        },
        "contentDetails": {"duration": "PT8M"},
        "statistics": {"viewCount": "5400", "likeCount": "320", "commentCount": "41"},
    }
    monkeypatch.setattr(
        youtube_collector, "collect_youtube_data", lambda creds, channel: {"videos": [video]}
    )
    monkeypatch.setattr(
        youtube_collector, "collect_youtube_analytics_for_videos", lambda creds, ids: {}
    )
    monkeypatch.setattr(
        youtube_collector, "collect_youtube_transcripts", lambda creds, videos, limit: {}
    )

    def save(channel_id, **kwargs):
        path = tmp_path / f"{channel_id}.json"
        path.write_text(
            json.dumps(
                {
                    "metadata": {
                        "provider": "youtube",
                        "channel_id": channel_id,
                        "collected_at": "2026-10-09T00:00:00+00:00",
                    },
                    "authorized_channel": {"channel_id": channel_id, "title": "Priya Cooks"},
                    "youtube_data_api_v3": {
                        "status": "success",
                        "channel": {
                            "id": channel_id,
                            "snippet": {"title": "Priya Cooks", "customUrl": "@priyacooks"},
                            "statistics": {"subscriberCount": "46200", "videoCount": "1"},
                        },
                        "videos": [video],
                    },
                    "youtube_analytics_api": {"status": "success"},
                }
            ),
            encoding="utf-8",
        )
        return path

    monkeypatch.setattr(youtube_collector, "save_youtube_combined", save)
    return received


def start_youtube(client: TestClient, headers, session_factory) -> tuple[dict, str]:
    started = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "@priyacooks", "mode": "OAUTH"},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    body = started.json()
    with session_factory() as db:
        state = db.get(SocialConnection, UUID(body["id"])).oauth_state
    return body, state


def test_youtube_oauth_connects_through_the_callback(
    client: TestClient, session_factory, monkeypatch, fake_youtube
) -> None:
    headers = sign_up(client)
    started, state = start_youtube(client, headers, session_factory)
    assert started["stage"] == "AUTHORIZING"
    assert started["authorization_url"].startswith("https://accounts.google.com/")
    assert started["preview"]["display_name"] == "Priya Cooks"

    monkeypatch.setattr(
        youtube_collector,
        "verify_authorized_channel",
        lambda creds: {
            "channel_id": CHANNEL,
            "title": "Priya Cooks",
            "statistics": {"subscriberCount": "46200"},
        },
    )
    page = client.get(
        "/api/v1/integrations/youtube/callback", params={"state": state, "code": "abc"}
    )
    assert page.status_code == 200
    assert "YouTube connected" in page.text
    assert "window.close" in page.text
    assert fake_youtube["verifier"] == "verifier"

    polled = client.get(f"/api/v1/integrations/connections/{started['id']}", headers=headers)
    assert polled.json()["stage"] == "DONE"
    assert polled.json()["preview"]["followers"] == 46200

    # The state is single use.
    replay = client.get(
        "/api/v1/integrations/youtube/callback", params={"state": state, "code": "abc"}
    )
    assert replay.status_code == 400

    profile = client.post(
        "/api/v1/creators",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": started["id"]}],
        },
        headers=headers,
    ).json()
    [account] = profile["social_accounts"]
    assert account["status"] == "VERIFIED"
    assert account["metrics"]["followers"] == 46200
    content = client.get(f"/api/v1/creators/{profile['id']}/content", headers=headers).json()
    [item] = content["items"]
    assert (item["view_count"], item["like_count"], item["comment_count"]) == (5400, 320, 41)
    assert item["media_type"] == "VIDEO"


def test_youtube_oauth_works_without_an_api_key(
    client: TestClient, session_factory, monkeypatch, fake_youtube
) -> None:
    # No YOUTUBE_API_KEY: no handle pre-check; the channel comes from the Google sign-in.
    def not_configured(handle):
        raise youtube_collector.YouTubeLookupNotConfigured("YOUTUBE_API_KEY is not configured")

    monkeypatch.setattr(youtube_collector, "youtube_public_lookup", not_configured)
    headers = sign_up(client)
    started, state = start_youtube(client, headers, session_factory)
    assert started["stage"] == "AUTHORIZING"
    assert started["preview"]["display_name"] is None
    with session_factory() as db:
        assert db.get(SocialConnection, UUID(started["id"])).external_account_id is None

    monkeypatch.setattr(
        youtube_collector,
        "verify_authorized_channel",
        lambda creds: {
            "channel_id": CHANNEL,
            "title": "Priya Cooks",
            "statistics": {"subscriberCount": "46200"},
        },
    )
    page = client.get(
        "/api/v1/integrations/youtube/callback", params={"state": state, "code": "abc"}
    )
    assert "YouTube connected" in page.text
    polled = client.get(f"/api/v1/integrations/connections/{started['id']}", headers=headers)
    assert polled.json()["stage"] == "DONE"
    with session_factory() as db:
        assert db.get(SocialConnection, UUID(started["id"])).external_account_id == CHANNEL


def test_youtube_callback_with_the_wrong_channel_fails(
    client: TestClient, session_factory, monkeypatch, fake_youtube
) -> None:
    headers = sign_up(client)
    started, state = start_youtube(client, headers, session_factory)
    monkeypatch.setattr(
        youtube_collector,
        "verify_authorized_channel",
        lambda creds: {"channel_id": "UC" + "b" * 22, "title": "Someone else"},
    )
    page = client.get(
        "/api/v1/integrations/youtube/callback", params={"state": state, "code": "abc"}
    )
    assert "YouTube not connected" in page.text
    polled = client.get(f"/api/v1/integrations/connections/{started['id']}", headers=headers)
    assert polled.json()["stage"] == "FAILED"
    assert "doesn't own @priyacooks" in polled.json()["error"]


def test_denied_consent_cancels_and_cancel_endpoint_works(
    client: TestClient, session_factory, fake_youtube
) -> None:
    headers = sign_up(client)
    started, state = start_youtube(client, headers, session_factory)
    client.get(
        "/api/v1/integrations/youtube/callback",
        params={"state": state, "error": "access_denied"},
    )
    polled = client.get(f"/api/v1/integrations/connections/{started['id']}", headers=headers)
    assert polled.json()["stage"] == "CANCELLED"

    second, _ = start_youtube(client, headers, session_factory)
    cancelled = client.post(
        f"/api/v1/integrations/connections/{second['id']}/cancel", headers=headers
    )
    assert cancelled.json()["stage"] == "CANCELLED"
    with session_factory() as db:
        row = db.get(SocialConnection, UUID(second["id"]))
        assert row.oauth_state is None and row.pkce_verifier_ciphertext is None


def test_stale_authorization_expires(client: TestClient, session_factory, fake_youtube) -> None:
    headers = sign_up(client)
    started, _ = start_youtube(client, headers, session_factory)
    with session_factory() as db:
        row = db.get(SocialConnection, UUID(started["id"]))
        row.updated_at = datetime(2026, 1, 1, tzinfo=UTC)
        db.commit()
    polled = client.get(f"/api/v1/integrations/connections/{started['id']}", headers=headers)
    assert polled.json()["stage"] == "FAILED"
    assert "expired" in polled.json()["error"]


# ---- Frontend OAuth callback and setup errors ------------------------------------


def test_frontend_callback_completes_youtube_sign_in(
    client: TestClient, session_factory, monkeypatch, fake_youtube
) -> None:
    headers = sign_up(client)
    started, state = start_youtube(client, headers, session_factory)
    monkeypatch.setattr(
        youtube_collector,
        "verify_authorized_channel",
        lambda creds: {"channel_id": CHANNEL, "title": "Priya Cooks", "statistics": {}},
    )
    # The pop-up page has no bearer token; the state is the proof.
    done = client.post(
        "/api/v1/integrations/youtube/oauth/complete", json={"state": state, "code": "abc"}
    )
    assert done.status_code == 200, done.text
    assert done.json() == {
        "connection_id": started["id"],
        "ok": True,
        "message": "Your YouTube channel is connected.",
    }
    polled = client.get(f"/api/v1/integrations/connections/{started['id']}", headers=headers)
    assert polled.json()["stage"] == "DONE"

    replay = client.post(
        "/api/v1/integrations/youtube/oauth/complete", json={"state": state, "code": "abc"}
    )
    assert replay.status_code == 404


def test_frontend_callback_reports_denied_consent(
    client: TestClient, session_factory, fake_youtube
) -> None:
    headers = sign_up(client)
    _, state = start_youtube(client, headers, session_factory)
    denied = client.post(
        "/api/v1/integrations/youtube/oauth/complete",
        json={"state": state, "error": "access_denied"},
    )
    assert denied.json()["ok"] is False
    assert "didn't approve" in denied.json()["message"]


def test_missing_google_client_says_what_to_add(client: TestClient, monkeypatch) -> None:
    headers = sign_up(client)
    monkeypatch.setattr(
        youtube_collector,
        "youtube_public_lookup",
        lambda handle: {"selected": {"channel_id": CHANNEL, "title": "Priya Cooks"}},
    )
    monkeypatch.setattr(youtube_collector, "YOUTUBE_OAUTH_REDIRECT_URI", "http://localhost/cb")
    monkeypatch.setattr(youtube_collector, "YOUTUBE_CLIENT_SECRET_FILE", Path("/nonexistent.json"))
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    response = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "priyacooks", "mode": "OAUTH"},
        headers=headers,
    )
    assert response.status_code == 422
    assert "GOOGLE_CLIENT_ID" in response.json()["detail"]

    # With the client in env variables, sign-in starts.
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    started = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "priyacooks", "mode": "OAUTH"},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    assert "client_id=client.apps.googleusercontent.com" in started.json()["authorization_url"]


def test_rates_section_without_paid_work_needs_no_prices(client: TestClient, fake_bluesky) -> None:
    headers = sign_up(client)
    connection = connect_bluesky(client, headers)
    profile = client.post(
        "/api/v1/creators",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection["id"]}],
        },
        headers=headers,
    ).json()
    assert profile["preferences"]["collaboration_types"] == []
    saved = client.put(
        f"/api/v1/creators/{profile['id']}",
        json={
            "setup_step": "RATES_AVAILABILITY",
            "preferences": {
                "min_rate_inr": 0,
                "max_campaigns_month": 2,
                "responds_within_hours": 48,
                "collaboration_types": ["BARTER"],
                "is_paused": True,
            },
            "rate_card": {"items": [], "bundles": []},
        },
        headers=headers,
    ).json()
    rates = next(s for s in saved["completeness"]["sections"] if s["section"] == "RATES")
    assert rates["status"] == "DONE"
    assert saved["preferences"]["is_paused"] is True


def test_rates_on_an_unconnected_platform_and_stories_are_shown_and_saved(
    client: TestClient, session_factory, fake_bluesky
) -> None:
    """Aditi: only Bluesky (here) is connected, yet her YouTube and Instagram rates price her
    deliverables (decision of 1 Dec 2026), so the page shows them and saving keeps them. A Story
    is its own row (INSTAGRAM_STORY), never folded into the static post. Seeded bundles that name
    the deliverable (YOUTUBE_VIDEO) come back in the rows' own keys, so they can be saved."""
    headers = sign_up(client)
    connection = connect_bluesky(client, headers)
    profile = client.post(
        "/api/v1/creators",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection["id"]}],
        },
        headers=headers,
    ).json()
    creator_id = UUID(profile["id"])
    with session_factory() as db:
        for platform, content_type, amount in (
            ("YOUTUBE", "VIDEO", 19000), ("YOUTUBE", "SHORT", 11000),
            ("INSTAGRAM", "POST", 17000), ("INSTAGRAM", "STORY", 8100),
        ):
            db.add(RateCardItem(creator_id=creator_id, platform=platform,
                                content_type=content_type, rate_amount=amount,
                                rate_format="FIXED", label=f"{platform} {content_type} (seeded)"))
        db.add(RateCardBundle(creator_id=creator_id, name="Video + Shorts", price_inr=33500,
                              items=[{"rate_key": "YOUTUBE_VIDEO", "quantity": 1},
                                     {"rate_key": "YOUTUBE_SHORT", "quantity": 2}]))
        db.commit()

    shown = client.get("/api/v1/creators/me", headers=headers).json()
    assert {(r["format"], r["platform"], r["rate_amount"]) for r in shown["rate_card"]} == {
        ("YOUTUBE_LONG_FORM", "YOUTUBE", 19000.0),
        ("YOUTUBE_SHORTS", "YOUTUBE", 11000.0),
        ("INSTAGRAM_POST_AND_STORY", "INSTAGRAM", 17000.0),
        ("INSTAGRAM_STORY", "INSTAGRAM", 8100.0),
    }
    [bundle] = shown["bundles"]
    assert [(i["rate_key"], i["quantity"]) for i in bundle["items"]] == [
        ("YOUTUBE_LONG_FORM", 1), ("YOUTUBE_SHORTS", 2)]

    # The page sends every row back (YouTube's too), with her edits: the save is accepted.
    items = [dict(r) for r in shown["rate_card"]]
    for item in items:
        if item["format"] == "YOUTUBE_LONG_FORM":
            item["rate_amount"], item["is_negotiable"] = 20000, False
        if item["format"] == "YOUTUBE_SHORTS":
            item["offered"] = False
    shown["bundles"][0]["items"] = [{"rate_key": "YOUTUBE_LONG_FORM", "quantity": 1}]
    saved = client.put(
        f"/api/v1/creators/{creator_id}",
        json={
            "setup_step": "RATES_AVAILABILITY",
            "preferences": {"min_rate_inr": 5000, "max_campaigns_month": 4,
                            "responds_within_hours": 24, "collaboration_types": ["PAID"],
                            "is_paused": False},
            "rate_card": {"items": items, "bundles": shown["bundles"]},
        },
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    rows = {(r["format"], r["rate_amount"], r["is_negotiable"]) for r in saved.json()["rate_card"]}
    assert rows == {
        ("YOUTUBE_LONG_FORM", 20000.0, False),
        ("INSTAGRAM_POST_AND_STORY", 17000.0, True),
        ("INSTAGRAM_STORY", 8100.0, True),
    }
    with session_factory() as db:
        active = {(r.platform, r.content_type, float(r.rate_amount)) for r in db.scalars(
            select(RateCardItem).where(RateCardItem.creator_id == creator_id,
                                       RateCardItem.active.is_(True)))}
    assert ("YOUTUBE", "VIDEO", 20000.0) in active and ("INSTAGRAM", "STORY", 8100.0) in active
    assert not any(row[1] == "SHORT" for row in active)  # switched off: closed


def test_connecting_an_account_and_saving_your_profile_queue_the_post_models(
    client: TestClient, session_factory, fake_bluesky
) -> None:
    from app.models.creator_profile import CreatorProfile

    headers = sign_up(client)
    connection = connect_bluesky(client, headers)
    profile = client.post(
        "/api/v1/creators",
        json={"setup_step": "CONNECT_ACCOUNTS",
              "social_accounts": [{"connection_id": connection["id"]}]},
        headers=headers,
    ).json()

    def run_request() -> dict | None:
        with session_factory() as db:
            row = db.get(CreatorProfile, UUID(profile["id"]))
            return (row.content_analysis or {}).get("run_request")

    # The imported posts are queued for Output01/02/03 straight away.
    queued = run_request()
    assert queued and queued["requested_at"] and queued["completed_at"] is None

    # Saving "Your profile" keeps that open request (no duplicate).
    saved = client.put(
        f"/api/v1/creators/{profile['id']}",
        json={"setup_step": "BASICS", "profile": {"headline": "Millet recipes"}},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert run_request() == queued


PUBLISHED = "https://brandbridge-ai.com"


def test_oauth_redirect_follows_the_site_the_creator_is_on(
    client: TestClient, session_factory, monkeypatch, fake_youtube
) -> None:
    monkeypatch.setattr(settings, "cors_origins", ["http://localhost:5173", PUBLISHED])
    monkeypatch.setattr(
        youtube_collector,
        "verify_authorized_channel",
        lambda creds: {"channel_id": CHANNEL, "title": "Priya Cooks", "statistics": {}},
    )
    headers = sign_up(client)
    for origin in ("http://localhost:5173", PUBLISHED):
        redirect = f"{origin}/dashboard/setup/creator/accounts/connect/youtube"
        started = client.post(
            "/api/v1/integrations/youtube/connections",
            json={"handle": "@priyacooks", "mode": "OAUTH", "redirect_uri": redirect},
            headers=headers,
        )
        assert started.status_code == 201, started.text
        with session_factory() as db:
            state = db.get(SocialConnection, UUID(started.json()["id"])).oauth_state
        done = client.post(
            "/api/v1/integrations/youtube/oauth/complete", json={"state": state, "code": "abc"}
        )
        assert done.json()["ok"] is True, done.text
        # The consent URL and the token exchange use the same, site-specific redirect.
        assert fake_youtube["consent_redirect_uri"] == redirect
        assert fake_youtube["exchange_redirect_uri"] == redirect


def test_oauth_redirect_without_one_uses_the_env_setting(
    client: TestClient, session_factory, fake_youtube
) -> None:
    headers = sign_up(client)
    start_youtube(client, headers, session_factory)
    assert fake_youtube["consent_redirect_uri"] is None


@pytest.mark.parametrize(
    "redirect",
    [
        "https://evil.example/dashboard/setup/creator/accounts/connect/youtube",
        f"{PUBLISHED}/somewhere/else",
        f"{PUBLISHED}/dashboard/setup/creator/accounts/connect/instagram",
        f"{PUBLISHED}/dashboard/setup/creator/accounts/connect/youtube?next=/x",
        "javascript:alert(1)",
    ],
)
def test_oauth_redirect_outside_our_sites_is_rejected(
    client: TestClient, monkeypatch, fake_youtube, redirect: str
) -> None:
    monkeypatch.setattr(settings, "cors_origins", [PUBLISHED])
    headers = sign_up(client)
    response = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "@priyacooks", "mode": "OAUTH", "redirect_uri": redirect},
        headers=headers,
    )
    assert response.status_code == 422
    assert "CORS_ORIGINS" in response.json()["detail"]
    assert "consent_redirect_uri" not in fake_youtube


def test_instagram_token_exchange_uses_the_sign_in_redirect(
    client: TestClient, session_factory, monkeypatch
) -> None:
    from app.integrations.social_oauth import instagram

    monkeypatch.setattr(settings, "cors_origins", [PUBLISHED])
    redirect = f"{PUBLISHED}/dashboard/setup/creator/accounts/connect/instagram"
    received = {}

    def consent_url(handle=None, *, state=None, redirect_uri=None, **_):
        received["consent"] = redirect_uri
        return f"https://www.instagram.com/oauth/authorize?state={state}"

    def exchange(code, redirect_uri=None):
        received["exchange"] = redirect_uri
        raise RuntimeError("stop here")

    monkeypatch.setattr(instagram, "instagram_authorization_url", consent_url)
    monkeypatch.setattr(instagram, "exchange_code_for_token", exchange)
    headers = sign_up(client)
    started = client.post(
        "/api/v1/integrations/instagram/connections",
        json={"handle": "priya", "mode": "OAUTH", "redirect_uri": redirect},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    with session_factory() as db:
        state = db.get(SocialConnection, UUID(started.json()["id"])).oauth_state
    client.post(
        "/api/v1/integrations/instagram/oauth/complete", json={"state": state, "code": "abc"}
    )
    assert received == {"consent": redirect, "exchange": redirect}


@pytest.mark.parametrize("key", [None, "", "too-short", "☃"])
def test_youtube_missing_or_invalid_encryption_key(
    client: TestClient, session_factory, monkeypatch, fake_youtube, key
) -> None:
    headers = sign_up(client)
    if key is None:
        monkeypatch.delenv("SOCIAL_TOKEN_ENCRYPTION_KEY", raising=False)
    else:
        monkeypatch.setenv("SOCIAL_TOKEN_ENCRYPTION_KEY", key)
    response = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "@priyacooks", "mode": "OAUTH"},
        headers=headers,
    )
    assert response.status_code == 503
    assert "server setup is incomplete" in response.json()["detail"]
    assert "verifier" not in response.text
    with session_factory() as db:
        assert db.scalar(select(SocialConnection)) is None


def test_local_sign_in_through_the_published_redirect_is_forwarded_back(
    client: TestClient, session_factory, monkeypatch, fake_youtube
) -> None:
    """Pinned to the .env redirect (the published site), a sign-in started locally is sent back
    to the published page, which asks where to finish it and forwards the code to localhost."""
    from app.integrations.social_oauth import config

    local = "http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube"
    monkeypatch.setattr(config, "OAUTH_REDIRECT_FROM_ENV", frozenset({"YOUTUBE"}))
    monkeypatch.setattr(settings, "cors_origins", ["http://localhost:5173"])
    monkeypatch.setattr(
        youtube_collector,
        "verify_authorized_channel",
        lambda creds: {"channel_id": CHANNEL, "title": "Priya Cooks", "statistics": {}},
    )
    headers = sign_up(client)
    started = client.post(
        "/api/v1/integrations/youtube/connections",
        json={"handle": "@priyacooks", "mode": "OAUTH", "redirect_uri": local},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    assert fake_youtube["consent_redirect_uri"] is None  # the .env (published) redirect
    with session_factory() as db:
        state = db.get(SocialConnection, UUID(started.json()["id"])).oauth_state

    # The published page, not signed in, asks where to go; asking doesn't use the state up.
    for _ in range(2):
        where = client.get(f"/api/v1/integrations/youtube/oauth/return-to?state={state}")
        assert where.json() == {"return_to": local}
    assert client.get(f"/api/v1/integrations/instagram/oauth/return-to?state={state}").json() == {
        "return_to": None
    }
    assert client.get("/api/v1/integrations/youtube/oauth/return-to?state=nope").json() == {
        "return_to": None
    }

    # Forwarded to localhost, the local backend finishes it with the published redirect.
    done = client.post(
        "/api/v1/integrations/youtube/oauth/complete", json={"state": state, "code": "abc"}
    )
    assert done.json()["ok"] is True, done.text
    assert fake_youtube["exchange_redirect_uri"] is None  # the same .env redirect
    gone = client.get(f"/api/v1/integrations/youtube/oauth/return-to?state={state}")
    assert gone.json() == {"return_to": None}


def test_barter_plus_fee_is_not_a_deal_model_a_creator_can_save(
    client: TestClient, fake_bluesky
) -> None:
    """CollaborationType is PAID / AFFILIATE / BARTER / GIFTING; the legacy value is refused."""
    headers = sign_up(client)
    connection = connect_bluesky(client, headers)
    profile = client.post(
        "/api/v1/creators",
        json={"setup_step": "CONNECT_ACCOUNTS",
              "social_accounts": [{"connection_id": connection["id"]}]},
        headers=headers,
    ).json()

    def save(models: list[str]):
        return client.put(
            f"/api/v1/creators/{profile['id']}",
            json={
                "setup_step": "RATES_AVAILABILITY",
                "preferences": {"min_rate_inr": 0, "max_campaigns_month": 2,
                                "responds_within_hours": 48, "collaboration_types": models,
                                "is_paused": False},
                "rate_card": {"items": [], "bundles": []},
            },
            headers=headers,
        )

    refused = save(["BARTER", "BARTER_PLUS_FEE"])
    assert refused.status_code == 422 and "BARTER_PLUS_FEE" in refused.text, refused.text
    saved = save(["AFFILIATE", "BARTER", "GIFTING"])
    assert saved.status_code == 200, saved.text
    assert saved.json()["preferences"]["collaboration_types"] == ["AFFILIATE", "BARTER", "GIFTING"]
