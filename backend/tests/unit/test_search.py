"""Global search on SQLite: name matches with visibility, meaning matches through a fake
nearest-neighbour query (pgvector is Postgres only), the brand roll-up, the no-encoder path,
and the API.

    pytest tests/unit/test_search.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import search as search_endpoints
from app.core.security import hash_password
from app.database.base import Base
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.creator_profile import CreatorProfile
from app.models.enums import CampaignStatus, UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.repositories.search_repo import SearchRepository
from app.services.search import SearchError, SearchService

TABLES = {
    "users", "user_roles", "creator_profiles", "brand_profiles", "brand_products", "campaigns",
    "social_accounts", "creator_representations", "campaign_representations",
    "brand_product_representations", "brand_representations",
}  # fmt: skip
PASSWORD = "millet2026"


class FakeEncoder:
    name = "fake-e5"
    dimensions = 384

    def encode(self, texts, *, kind="passage", batch_size=64):
        return [[1.0] + [0.0] * 383 for _ in texts]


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


def _creator(db, name, *, discoverable=True, status="PUBLISHED", headline=None, city="Pune"):
    user = User(email=f"{name.lower()}@example.com", hashed_password="x", is_active=True, status="ACTIVE")  # fmt: skip
    db.add(user)
    db.flush()
    row = CreatorProfile(user_id=user.id, display_name=name, headline=headline, city=city,
                         country_code="IN", languages=["hi"], categories=["food", "travel"],
                         is_discoverable=discoverable, status=status,
                         completeness_score=Decimal("0.9"))  # fmt: skip
    db.add(row)
    db.flush()
    return row


@pytest.fixture()
def world(session_factory):
    with session_factory() as db:
        brand_user = User(email="aarav@aurumfoods.in", hashed_password=hash_password(PASSWORD),
                          is_active=True, status="ACTIVE")  # fmt: skip
        db.add(brand_user)
        db.flush()
        db.add(UserRoleRow(user_id=brand_user.id, role=UserRole.BRAND))
        aurum = BrandProfile(user_id=brand_user.id, brand_name="Aurum Foods", industry="Millet snacks",
                             country_code="IN", city="Mumbai", is_discoverable=True)  # fmt: skip
        hidden_user = User(email="hidden@x.in", hashed_password="x", is_active=True, status="ACTIVE")
        db.add(hidden_user)
        db.flush()
        ghost = BrandProfile(user_id=hidden_user.id, brand_name="Millet Ghost", country_code="IN",
                             is_discoverable=False)  # fmt: skip
        db.add_all([aurum, ghost])
        db.flush()
        chips = BrandProduct(brand_id=aurum.id, name="Ragi Chips", category="snacks", status="ACTIVE")
        retired = BrandProduct(brand_id=aurum.id, name="Millet Cookies", category="snacks", status="RETIRED")  # fmt: skip
        db.add_all([chips, retired])
        launch = Campaign(brand_profile_id=aurum.id, title="Ragi chips launch", status=CampaignStatus.PUBLISHED,
                          currency="INR", objective="LAUNCH", creator_categories=["food"],
                          published_at=datetime.now(UTC))  # fmt: skip
        draft = Campaign(brand_profile_id=aurum.id, title="Ragi secret draft", status=CampaignStatus.DRAFT, currency="INR")  # fmt: skip
        db.add_all([launch, draft])
        priya = _creator(db, "Priya", headline="Millet recipes in Marathi")
        rohan = _creator(db, "Rohan", headline="Pune fitness")
        _creator(db, "Hidden", discoverable=False, headline="millets millets")
        _creator(db, "Draft", status="DRAFT", headline="millets")
        db.commit()
        return {"aurum": aurum.id, "ghost": ghost.id, "chips": chips.id, "retired": retired.id,
                "launch": launch.id, "draft": draft.id, "priya": priya.id, "rohan": rohan.id}  # fmt: skip


def test_name_matches_respect_visibility_and_no_encoder_means_names_only(session_factory, world, monkeypatch):  # fmt: skip
    import app.services.search as module

    monkeypatch.setattr(module, "get_encoder", lambda: (_ for _ in ()).throw(module.EncoderUnavailableError("no ml")))  # fmt: skip
    with session_factory() as db:
        out = SearchService(db).search(None, "millet", limit=5)
    assert out.semantic is False and out.encoder is None
    assert [h.title for h in out.groups["creators"]] == ["Priya"]  # Hidden and Draft are out
    assert out.groups["creators"][0].reason == "name" and out.groups["creators"][0].tags[:2] == ["food", "travel"]  # fmt: skip
    assert [h.title for h in out.groups["brands"]] == ["Aurum Foods"]  # the ghost is not discoverable
    assert out.groups["brands"][0].campaign_id == world["launch"]
    assert [h.title for h in out.groups["products"]] == []  # "Millet Cookies" is retired
    assert [h.title for h in out.groups["campaigns"]] == []  # title has "Ragi", not "millet"
    with session_factory() as db:
        ragi = SearchService(db).search(None, "ragi", kinds=["campaigns", "products"])
    assert [h.title for h in ragi.groups["campaigns"]] == ["Ragi chips launch"]  # not the draft
    assert ragi.groups["campaigns"][0].subtitle == "Aurum Foods · LAUNCH"
    assert [h.title for h in ragi.groups["products"]] == ["Ragi Chips"] and set(ragi.groups) == {"campaigns", "products"}  # fmt: skip
    with session_factory() as db, pytest.raises(SearchError):
        SearchService(db).search(None, "m")


def test_meaning_matches_follow_name_matches_and_brands_roll_up(session_factory, world, monkeypatch):  # fmt: skip
    def nearest(self, kind, vector, *, limit, ef_search=100):
        return {
            "creators": [(world["priya"], 0.91), (world["rohan"], 0.84)],
            "campaigns": [(world["launch"], 0.8), (world["draft"], 0.99)],  # draft filtered later
            "products": [(world["chips"], 0.77), (world["retired"], 0.95)],
            "brands": [],  # the indexer has not run: roll up from campaigns and products
        }[kind][:limit]

    monkeypatch.setattr(SearchRepository, "nearest", nearest)
    with session_factory() as db:
        out = SearchService(db, encoder=FakeEncoder()).search(None, "pune fitness", limit=5)
    assert out.semantic is True and out.encoder == "fake-e5"
    creators = out.groups["creators"]
    # Rohan matched by name (headline "Pune fitness") and comes first; Priya by meaning.
    assert [(h.title, h.reason) for h in creators] == [("Rohan", "name"), ("Priya", "similar")]
    assert creators[1].similarity == 0.91
    assert [(h.title, h.reason) for h in out.groups["campaigns"]] == [("Ragi chips launch", "similar")]  # fmt: skip
    assert [h.title for h in out.groups["products"]] == ["Ragi Chips"]
    brands = out.groups["brands"]
    assert [(h.title, h.reason, h.similarity) for h in brands] == [("Aurum Foods", "similar", 0.8)]


def test_search_api(session_factory, world, monkeypatch):
    import app.services.search as module

    monkeypatch.setattr(module, "get_encoder", lambda: FakeEncoder())
    monkeypatch.setattr(SearchRepository, "nearest", lambda self, kind, vector, *, limit, ef_search=100: [])  # fmt: skip

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    api = FastAPI()
    api.include_router(auth_endpoints.router, prefix="/api/v1")
    api.include_router(search_endpoints.router, prefix="/api/v1")
    api.dependency_overrides[get_db] = override_get_db
    client = TestClient(api)
    assert client.get("/api/v1/search?q=ragi").status_code == 401
    login = client.post("/api/v1/auth/login", json={"email": "aarav@aurumfoods.in", "password": PASSWORD})  # fmt: skip
    headers = {"Authorization": f"Bearer {login.json()['tokens']['access_token']}"}
    body = client.get("/api/v1/search?q=ragi&types=campaigns,products,nonsense&limit=3", headers=headers).json()  # fmt: skip
    assert body["semantic"] is True and set(body["groups"]) == {"campaigns", "products"}
    assert body["groups"]["campaigns"][0]["title"] == "Ragi chips launch"
    assert client.get("/api/v1/search?q=r", headers=headers).status_code == 422
