"""Brand setup API end to end: start, connect (profile only), save each step, publish.

Runs against an in-memory SQLite database (JSONB compiles as JSON, see tests/conftest.py for
TSVECTOR) with the Bluesky lookup replaced by a fixture, so no network or Postgres is needed.

    pytest tests/unit/test_brand_api.py
"""

from __future__ import annotations

import base64
import io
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
from app.api.v1.endpoints import integrations as integration_endpoints
from app.core.config import settings
from app.database import session as session_module
from app.database.base import Base
from app.database.session import get_db
from app.integrations.social_oauth import bluesky as bluesky_collector
from app.models.enums import InitiatedBy
from app.models.social_account import SocialAccount
from app.models.social_connection import SocialConnection

DID = "did:plc:aurum-test"


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


@pytest.fixture()
def session_factory(monkeypatch, tmp_path) -> Iterator[sessionmaker[Session]]:
    monkeypatch.setenv("SOCIAL_TOKEN_ENCRYPTION_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
    monkeypatch.setattr(settings, "uploads_dir", tmp_path / "uploads")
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
        "campaigns",
        "social_accounts",
        "social_metric_snapshots",
        "integration_sync_logs",
        "social_connections",
    }
    tables = [table for name, table in Base.metadata.tables.items() if name in names]
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    monkeypatch.setattr(session_module, "SessionLocal", factory)
    # Background ingestion after an upload runs without the E5 model in these tests.
    from app.services import knowledge

    monkeypatch.setattr(knowledge, "default_encoder", lambda: None)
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
    api.include_router(integration_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    return TestClient(api)


@pytest.fixture()
def fake_bluesky(monkeypatch):
    monkeypatch.setattr(
        bluesky_collector,
        "get_profile",
        lambda handle: {
            "did": DID,
            "handle": "aurumfoods.bsky.social",
            "displayName": "Aurum Foods",
            "description": "Millet snacks from Mumbai.",
            "avatar": "https://example.com/aurum.jpg",
            "followersCount": 940,
            "postsCount": 120,
        },
    )


def sign_up_brand(client: TestClient, email: str, brand_name: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "millet2026",
            "accepted_terms": True,
            "roles": ["BRAND"],
            "brand_profile": {"brand_name": brand_name},
        },
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['tokens']['access_token']}"}


COMPANY = {
    "brand_name": "Aurum Foods",
    "industry": "food_beverage",
    "city": "Mumbai, Maharashtra",
    "contact_name": "Aarav Mehta",
    "contact_email": "aarav@aurumfoods.in",
}


def start(client: TestClient, headers: dict[str, str]) -> dict:
    """D01 "Continue without connecting": the first save of a registered brand."""
    response = client.post(
        "/api/v1/brands", json={"setup_step": "CONNECT_ACCOUNTS"}, headers=headers
    )
    assert response.status_code == 200, response.text  # the registration profile exists
    return response.json()


# ---- Profile and setup progress --------------------------------------------------------


def test_profile_is_hidden_until_setup_starts(client):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    assert client.get("/api/v1/brands/me", headers=headers).status_code == 404

    profile = start(client, headers)
    assert profile["status"] == "DRAFT"
    # Skipped connecting: "What we found" is skipped too.
    assert profile["setup_step"] == "COMPANY"
    assert profile["brand_name"] == "Aurum Foods"
    assert client.get("/api/v1/brands/me", headers=headers).json()["id"] == profile["id"]


def test_company_draft_then_save_and_required_fields(client):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]

    draft = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "draft": True, "profile": {"industry": "food_beverage"}},
        headers=headers,
    ).json()
    assert "COMPANY" not in draft["completed_steps"]
    assert draft["setup_step"] == "COMPANY"

    # The vertical is a taxonomy category: ids kept, older words converted, ambiguous refused.
    assert draft["vertical"] is None
    for sent, stored in (("food", "food_and_cooking"), ("beauty_and_personal_care", None),
                         ("health_and_wellness__yoga_and_meditation", "health_and_wellness"),
                         ("Fitness", "health_and_wellness"),
                         # the longest id (62 characters): its parent category fits VARCHAR(32)
                         ("spirituality_and_motivation__spiritual_practice_and_philosophy",
                          "spirituality_and_motivation")):
        saved = client.put(
            f"/api/v1/brands/{brand_id}",
            json={"setup_step": "COMPANY", "draft": True, "profile": {"vertical": sent}},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["vertical"] == (stored or sent)
    for bad, words in (("entertainment", "pick one of Music & dance, Comedy, Film & TV"),
                       ("groceries", "is not a vertical we know"),
                       ("x" * 65, "at most 32 characters")):
        refused = client.put(
            f"/api/v1/brands/{brand_id}",
            json={"setup_step": "COMPANY", "draft": True, "profile": {"vertical": bad}},
            headers=headers,
        )
        assert refused.status_code == 422 and words in refused.text, refused.text

    # Without a contact person the Company section isn't done.
    partial = {key: value for key, value in COMPANY.items() if key != "contact_name"}
    saved = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "profile": partial},
        headers=headers,
    ).json()
    company = next(s for s in saved["completeness"]["sections"] if s["section"] == "COMPANY")
    assert company["status"] == "IN_PROGRESS"

    saved = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "profile": COMPANY},
        headers=headers,
    ).json()
    company = next(s for s in saved["completeness"]["sections"] if s["section"] == "COMPANY")
    assert company["status"] == "DONE"
    assert saved["completeness"]["score"] == pytest.approx(0.5)
    assert saved["setup_step"] == "PRODUCTS"
    # Typed by the brand: an account will never overwrite it.
    assert saved["field_sources"].get("brand_name") is None  # unchanged registration name


def test_bad_gstin_and_taken_name_are_refused(client):
    first = sign_up_brand(client, "a@aurumfoods.in", "Aurum Foods")
    start(client, first)
    second = sign_up_brand(client, "b@otherfoods.in", "Other Foods")
    brand_id = start(client, second)["id"]

    bad_gstin = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "draft": True, "profile": {"gstin": "27ABC"}},
        headers=second,
    )
    assert bad_gstin.status_code == 422

    taken = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "draft": True, "profile": {"brand_name": "AURUM foods"}},
        headers=second,
    )
    assert taken.status_code == 409
    assert "already uses this name" in taken.json()["detail"]


def test_products_retire_and_publish_threshold(client):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]

    # Below 60 %: publishing is refused.
    refused = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "draft": True, "publish": True},
        headers=headers,
    )
    assert refused.status_code == 422

    client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "profile": COMPANY},
        headers=headers,
    )
    with_product = client.put(
        f"/api/v1/brands/{brand_id}",
        json={
            "setup_step": "PRODUCTS",
            "products": [{"name": "Ragi chips", "category": "snacks", "price_inr": 99}],
        },
        headers=headers,
    ).json()
    assert with_product["completeness"]["score"] == pytest.approx(0.85)
    assert with_product["setup_step"] == "COMPLETE"
    product = with_product["products"][0]
    assert product["status"] == "ACTIVE" and product["price_inr"] == 99
    # Reaching 60 % publishes the brand by itself: no separate publish call is needed.
    assert with_product["status"] == "PUBLISHED" and with_product["is_discoverable"] is True
    assert with_product["published_at"]

    duplicate = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "PRODUCTS", "draft": True, "products": [{"name": "RAGI CHIPS"}]},
        headers=headers,
    )
    assert duplicate.status_code == 409

    published = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPLETE", "draft": True, "publish": True},
        headers=headers,
    ).json()
    assert published["status"] == "PUBLISHED"
    assert published["is_discoverable"] is True
    assert published["published_at"]

    retired = client.put(
        f"/api/v1/brands/{brand_id}",
        json={
            "setup_step": "PRODUCTS",
            "draft": True,
            "products": [
                {
                    "id": product["id"],
                    "name": "Ragi chips",
                    "category": "snacks",
                    "status": "RETIRED",
                }
            ],
        },
        headers=headers,
    ).json()
    assert retired["products"][0]["status"] == "RETIRED"
    assert retired["products"][0]["retired_at"]


# ---- Connecting a brand account (profile only) ------------------------------------------


def test_brand_bluesky_connection_reads_profile_only_and_prefills(client, fake_bluesky):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    started = client.post(
        "/api/v1/integrations/bluesky/connections",
        json={"handle": "aurumfoods.bsky.social", "mode": "PUBLIC_LOOKUP", "profile_kind": "BRAND"},
        headers=headers,
    )
    assert started.status_code == 201, started.text
    connection_id = started.json()["id"]
    # The background read ran inside the test client: profile only, no posts.
    polled = client.get(f"/api/v1/integrations/connections/{connection_id}", headers=headers).json()
    assert polled["stage"] == "DONE"
    assert polled["posts_total"] == 0
    assert polled["preview"]["followers"] == 940

    profile = client.post(
        "/api/v1/brands",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection_id}],
        },
        headers=headers,
    ).json()
    assert profile["setup_step"] == "WHAT_WE_FOUND"
    [account] = profile["social_accounts"]
    assert account["platform"] == "BLUESKY"
    assert account["status"] == "PUBLIC"
    assert account["metrics"]["followers"] == 940
    assert account["content_items_count"] == 0
    # Empty fields filled from Bluesky; the registration name is kept.
    assert profile["description"] == "Millet snacks from Mumbai."
    assert profile["logo_uri"] == "https://example.com/aurum.jpg"
    assert profile["field_sources"]["description"] == "BLUESKY"
    assert "brand_name" not in profile["field_sources"]

    found = client.get("/api/v1/brands/me/setup/found", headers=headers).json()
    description = next(f for f in found["fields"] if f["field"] == "description")
    assert description == {
        "field": "description",
        "value": "Millet snacks from Mumbai.",
        "source": "BLUESKY",
        "kept_yours": False,
    }
    assert {"industry", "city", "contact", "products", "guidelines"} <= set(found["remaining"])

    # Saving the same connection again is a no-op, not a second account.
    again = client.put(
        f"/api/v1/brands/{profile['id']}",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection_id}],
        },
        headers=headers,
    ).json()
    assert len(again["social_accounts"]) == 1


def test_brand_accounts_are_stored_as_brand_rows(client, fake_bluesky, session_factory):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    connection_id = client.post(
        "/api/v1/integrations/bluesky/connections",
        json={"handle": "aurumfoods.bsky.social", "mode": "PUBLIC_LOOKUP", "profile_kind": "BRAND"},
        headers=headers,
    ).json()["id"]
    profile = client.post(
        "/api/v1/brands",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection_id}],
        },
        headers=headers,
    ).json()
    with session_factory() as db:
        account = db.scalar(select(SocialAccount))
        assert account.profile_kind == InitiatedBy.BRAND
        assert str(account.profile_id) == profile["id"]
        connection = db.get(SocialConnection, account.id) or db.scalar(select(SocialConnection))
        assert connection.payload is None  # the data now lives in the social tables


def test_a_creator_connection_cannot_be_saved_to_a_brand(client, session_factory):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]
    me = client.get("/api/v1/auth/me", headers=headers).json()
    with session_factory() as db:
        connection = SocialConnection(
            user_id=UUID(me["id"]),
            platform="BLUESKY",
            mode="PUBLIC_LOOKUP",
            stage="DONE",
            profile_kind="CREATOR",
            payload={"profile": {}},
        )
        db.add(connection)
        db.commit()
        connection_id = str(connection.id)
    refused = client.put(
        f"/api/v1/brands/{brand_id}",
        json={
            "setup_step": "CONNECT_ACCOUNTS",
            "social_accounts": [{"connection_id": connection_id}],
        },
        headers=headers,
    )
    assert refused.status_code == 409
    assert "creator profile" in refused.json()["detail"]


def test_add_instagram_by_handle_without_signing_in(client):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]
    profile = client.post(
        f"/api/v1/brands/{brand_id}/social-accounts",
        json={"platform": "INSTAGRAM", "handle": "@aurum.foods"},
        headers=headers,
    ).json()
    [account] = profile["social_accounts"]
    assert account["status"] == "HANDLE_ONLY"
    assert account["handle"] == "aurum.foods"
    assert account["verified_by_oauth"] is False
    assert account["metrics"] is None

    # The same handle on another brand is refused.
    other = sign_up_brand(client, "b@otherfoods.in", "Other Foods")
    other_id = start(client, other)["id"]
    clash = client.post(
        f"/api/v1/brands/{other_id}/social-accounts",
        json={"platform": "INSTAGRAM", "handle": "aurum.foods"},
        headers=other,
    )
    assert clash.status_code == 409


# ---- Guidelines PDF -------------------------------------------------------------------


def _pdf_bytes() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_guidelines_upload_checks_type_size_and_duplicates(client):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]
    url = f"/api/v1/brands/{brand_id}/documents"

    not_pdf = client.post(
        url, files={"file": ("notes.txt", b"hello", "text/plain")}, headers=headers
    )
    assert not_pdf.status_code == 409

    too_big = client.post(
        url,
        files={"file": ("big.pdf", b"%PDF" + b"0" * (5 * 1024 * 1024), "application/pdf")},
        headers=headers,
    )
    assert too_big.status_code == 409
    assert "5 MB" in too_big.json()["detail"]

    # A PDF is saved as PENDING; ingestion runs as a background task. A PDF with no text
    # (a scan) is kept and the background ingest marks it FAILED with a plain reason.
    scan = client.post(
        url, files={"file": ("scan.pdf", _pdf_bytes(), "application/pdf")}, headers=headers
    )
    assert scan.status_code == 201, scan.text
    assert scan.json()["ingest_status"] == "PENDING"
    assert scan.json()["page_count"] == 1
    assert scan.json()["error"] is None
    stored = client.get("/api/v1/brands/me", headers=headers).json()["documents"]
    assert [d["ingest_status"] for d in stored] == ["FAILED"]
    assert "scan" in stored[0]["error"]

    again = client.post(
        url, files={"file": ("scan.pdf", _pdf_bytes(), "application/pdf")}, headers=headers
    )
    assert again.status_code == 409


def test_upload_is_pending_and_schedules_the_ingest_background_task(client, monkeypatch):
    from app.services import knowledge

    scheduled: list[UUID] = []
    monkeypatch.setattr(knowledge, "ingest_in_background", scheduled.append)
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]
    response = client.post(
        f"/api/v1/brands/{brand_id}/documents",
        files={"file": ("guide.pdf", _pdf_bytes(), "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["ingest_status"] == "PENDING"
    assert scheduled == [UUID(response.json()["id"])]  # one ingest task for this document


def test_guidelines_upload_saves_rag_ownership_and_title(client, session_factory):
    from app.models.document import Document

    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]
    response = client.post(
        f"/api/v1/brands/{brand_id}/documents",
        files={"file": ("Creator guide.pdf", _pdf_bytes(), "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["document_type"] == "GUIDELINE"

    with session_factory() as db:
        document = db.scalars(select(Document)).one()
    assert document.document_type == "GUIDELINE"
    assert document.title == "Creator guide.pdf"
    assert document.filename == "Creator guide.pdf"
    assert str(document.brand_profile_id) == brand_id
    assert str(document.owner_id) == brand_id
    assert document.visibility == "INTERNAL"
    assert document.updated_at is not None


def test_a_failed_save_leaves_no_uploaded_file_behind(client, monkeypatch, tmp_path):
    headers = sign_up_brand(client, "aarav@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]

    def broken_commit(self):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(Session, "commit", broken_commit)
    with pytest.raises(RuntimeError):
        client.post(
            f"/api/v1/brands/{brand_id}/documents",
            files={"file": ("guide.pdf", _pdf_bytes(), "application/pdf")},
            headers=headers,
        )
    uploads = tmp_path / "uploads"
    assert not uploads.exists() or not any(p.is_file() for p in uploads.rglob("*"))


# ---- Access ---------------------------------------------------------------------------


def test_only_brand_accounts_reach_the_brand_api_and_only_their_own_profile(client):
    creator = client.post(
        "/api/v1/auth/register",
        json={
            "email": "priya@example.com",
            "password": "millet2026",
            "accepted_terms": True,
            "roles": ["CREATOR"],
            "creator_profile": {"display_name": "Priya"},
        },
    )
    creator_headers = {"Authorization": f"Bearer {creator.json()['tokens']['access_token']}"}
    assert client.get("/api/v1/brands/me", headers=creator_headers).status_code == 403

    owner = sign_up_brand(client, "a@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, owner)["id"]
    stranger = sign_up_brand(client, "b@otherfoods.in", "Other Foods")
    forbidden = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "draft": True},
        headers=stranger,
    )
    assert forbidden.status_code == 403


def test_brands_sign_in_through_the_brand_connect_dialog(monkeypatch):
    """Creators and brands each come back to their own setup screen after Google / Meta."""
    from app.models.enums import Platform
    from app.services import social_connection

    monkeypatch.setattr(settings, "cors_origins", ["http://localhost:5173"])
    brand_dialog = "http://localhost:5173/dashboard/setup/brand/accounts/connect/youtube"
    creator_dialog = "http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube"

    assert social_connection._redirect_uri(Platform.YOUTUBE, brand_dialog, "BRAND") == brand_dialog
    assert social_connection._redirect_uri(Platform.YOUTUBE, creator_dialog) == creator_dialog
    with pytest.raises(social_connection.ConnectionRejectedError):
        social_connection._redirect_uri(Platform.YOUTUBE, creator_dialog, "BRAND")
    with pytest.raises(social_connection.ConnectionRejectedError):
        social_connection._redirect_uri(Platform.YOUTUBE, brand_dialog, "CREATOR")


def test_vertical_limits_match_the_database_column():
    """brand_profiles.vertical stays VARCHAR(32) (no schema change): model and schema agree."""
    from app.core.taxonomy import normalise
    from app.models.brand_profile import BrandProfile
    from app.schemas.brand import BrandProfileFields

    assert BrandProfile.__table__.c.vertical.type.length == 32
    limit = next(m.max_length for m in BrandProfileFields.model_fields["vertical"].metadata
                 if hasattr(m, "max_length"))
    assert limit == 32
    assert max(len(c) for c in normalise.category_ids()) <= 32
    for sub in normalise.subcategory_ids():  # every subcategory is stored as its parent category
        assert BrandProfileFields(vertical=sub).vertical == sub.split("__")[0]


def test_product_description_is_saved_kept_and_cleared(client):
    headers = sign_up_brand(client, "meera@milletco.in", "Millet Co")
    brand_id = start(client, headers)["id"]
    client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "COMPANY", "profile": COMPANY},
        headers=headers,
    )

    def save(product: dict) -> dict:
        response = client.put(
            f"/api/v1/brands/{brand_id}",
            json={"setup_step": "PRODUCTS", "draft": True, "products": [product]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()["products"][0]

    described = "  Baked ragi chips, no palm oil; 30 g festive packs.  "
    product = save({"name": "Ragi chips", "category": "snacks", "description": described})
    assert product["description"] == described.strip()

    # A client that leaves the description out keeps the stored one.
    kept = save({"id": product["id"], "name": "Ragi chips", "price_inr": 99})
    assert kept["description"] == described.strip() and kept["price_inr"] == 99

    # Sent empty, it is cleared.
    assert save({"id": product["id"], "name": "Ragi chips", "description": "  "})[
        "description"
    ] is None

    too_long = client.put(
        f"/api/v1/brands/{brand_id}",
        json={"setup_step": "PRODUCTS", "draft": True,
              "products": [{"name": "Puffs", "description": "x" * 1001}]},
        headers=headers,
    )
    assert too_long.status_code == 422


def test_brand_description_allows_up_to_1500_characters(client):
    headers = sign_up_brand(client, "brief@aurumfoods.in", "Aurum Foods")
    brand_id = start(client, headers)["id"]

    def save(text: str):
        return client.put(
            f"/api/v1/brands/{brand_id}",
            json={"setup_step": "COMPANY", "draft": True, "profile": {"description": text}},
            headers=headers,
        )

    saved = save("b" * 1500)
    assert saved.status_code == 200, saved.text
    assert saved.json()["description"] == "b" * 1500
    assert save("b" * 1501).status_code == 422
