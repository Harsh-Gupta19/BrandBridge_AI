"""E04: the creator as a brand sees them. Visibility (discoverable, as discovery ranks, or the
owner), gender only when shown, private preference fields left out, rates and accounts in.

    pytest tests/unit/test_creator_public_view.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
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
from app.api.v1.endpoints import creators as creator_endpoints
from app.core.security import hash_password
from app.database.base import Base
from app.models.brand_profile import BrandProfile
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.enums import DataProvenance, InitiatedBy, Platform, UserRole
from app.models.rate_card_item import RateCardItem
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.models.user import User
from app.models.user_role import UserRoleRow

TABLES = {
    "users", "user_roles", "creator_profiles", "creator_preferences", "rate_card_items",
    "rate_card_bundles", "creator_availability", "social_accounts", "social_metric_snapshots",
    "creator_content_items", "brand_profiles", "collaborations", "proposals", "campaigns",
    "creator_representations", "creator_content_clusters", "match_scores",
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


def _user(db, email, role):
    row = User(email=email, hashed_password=hash_password(PASSWORD), is_active=True, status="ACTIVE")  # fmt: skip
    db.add(row)
    db.flush()
    db.add(UserRoleRow(user_id=row.id, role=role))
    return row


def _creator(db, user, name, *, discoverable=True, status="PUBLISHED", gender_visible=False):
    p = CreatorProfile(user_id=user.id, display_name=name, headline="Millet recipes", city="Pune",
                       country_code="IN", languages=["hi"], categories=["food"], gender="FEMALE",
                       gender_visible=gender_visible, is_discoverable=discoverable, status=status,
                       completeness_score=Decimal("0.8"))  # fmt: skip
    db.add(p)
    db.flush()
    db.add(RateCardItem(creator_id=p.id, platform=Platform.INSTAGRAM, content_type="REEL",
                        rate_amount=Decimal(7000), currency="INR", active=True))  # fmt: skip
    db.add(CreatorPreference(creator_id=p.id, preferred_models=["PAID"], excluded_categories=["Alcohol"],
                             min_rate_inr=Decimal(5000), values_statement="honest reviews only"))  # fmt: skip
    account = SocialAccount(profile_id=p.id, profile_kind=InitiatedBy.CREATOR, platform=Platform.INSTAGRAM,
                            external_account_id=f"ig-{name}", handle=name.lower(), verified_by_oauth=True,
                            data_provenance=DataProvenance.AUTHORIZED_API)  # fmt: skip
    db.add(account)
    db.flush()
    db.add(SocialMetricSnapshot(social_account_id=account.id, captured_at=datetime.now(UTC), followers=50000,
                                engagement_rate=Decimal("0.045"), average_views=1000, median_views=800,
                                posts_last_30_days=10, data_provenance=DataProvenance.AUTHORIZED_API))  # fmt: skip
    return p


@pytest.fixture()
def world(session_factory):
    with session_factory() as db:
        brand_user = _user(db, "aarav@aurumfoods.in", UserRole.BRAND)
        db.add(BrandProfile(user_id=brand_user.id, brand_name="Aurum Foods", country_code="IN"))
        priya = _creator(db, _user(db, "priya@example.com", UserRole.CREATOR), "Priya")
        hidden = _creator(db, _user(db, "hidden@example.com", UserRole.CREATOR), "Hidden", discoverable=False)  # fmt: skip
        shown = _creator(db, _user(db, "shown@example.com", UserRole.CREATOR), "Shown", gender_visible=True)  # fmt: skip
        # Discoverable but not yet PUBLISHED: discovery ranks it, so its profile must open.
        ranked = _creator(db, _user(db, "ranked@example.com", UserRole.CREATOR), "Ranked", status="DRAFT")  # fmt: skip
        db.commit()
        return {"priya": priya.id, "hidden": hidden.id, "shown": shown.id, "ranked": ranked.id}


@pytest.fixture()
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(auth_endpoints.router, prefix="/api/v1")
    api.include_router(creator_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    return TestClient(api)


def login(client, email):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['tokens']['access_token']}"}


def test_brand_sees_the_public_card_and_nothing_private(client, world):
    brand = login(client, "aarav@aurumfoods.in")
    body = client.get(f"/api/v1/creators/{world['priya']}", headers=brand)
    assert body.status_code == 200, body.text
    p = body.json()
    assert p["display_name"] == "Priya" and p["headline"] == "Millet recipes" and p["is_me"] is False
    assert p["gender"] is None  # not shown on the card
    assert p["values_statement"] == "honest reviews only" and p["collaboration_types"] == ["PAID"]
    assert "excluded_categories" not in p and "min_rate_inr" not in p and "setup_step" not in p
    assert p["rate_card"][0]["rate_amount"] == 7000 and p["social_accounts"][0]["handle"] == "priya"
    assert p["social_accounts"][0]["metrics"]["followers"] == 50000
    assert p["social_accounts"][0]["permissions"] == [] and p["social_accounts"][0]["token_expires_at"] is None  # fmt: skip
    assert p["collaborations"] == {"active": 0, "completed": 0} and p["recent_content"] == []
    assert p["completeness_score"] > 0

    shown = client.get(f"/api/v1/creators/{world['shown']}", headers=brand).json()
    assert shown["gender"] == "FEMALE"  # the creator chose "show it on my card"

    # Every creator discovery can rank opens, whatever their profile status.
    assert client.get(f"/api/v1/creators/{world['ranked']}", headers=brand).status_code == 200

    assert client.get(f"/api/v1/creators/{world['hidden']}", headers=brand).status_code == 404
    assert client.get(f"/api/v1/creators/{uuid4()}", headers=brand).status_code == 404
    assert client.get(f"/api/v1/creators/{world['priya']}").status_code == 401


def test_owner_sees_their_own_hidden_profile(client, world):
    me = login(client, "hidden@example.com")
    body = client.get(f"/api/v1/creators/{world['hidden']}", headers=me).json()
    assert body["is_me"] is True and body["display_name"] == "Hidden" and body["gender"] == "FEMALE"
    other = login(client, "priya@example.com")
    assert client.get(f"/api/v1/creators/{world['hidden']}", headers=other).status_code == 404
