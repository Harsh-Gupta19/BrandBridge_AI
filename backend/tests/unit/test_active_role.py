"""Active role (A03, 0019): GET /auth/me, PUT /auth/me/active-role, ProfileSummaryService and
deps.get_active_role.

Runs on the in-memory SQLite app of test_auth.py (its fixtures are imported, not copied).

    pytest tests/unit/test_active_role.py
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import ActiveRole, get_current_user
from app.api.v1.endpoints.knowledge import asking_role
from app.api.v1.endpoints.search import search_actor
from app.models.brand_profile import BrandProfile
from app.models.creator_profile import CreatorProfile
from app.models.enums import UserRole
from app.models.user import User
from app.services import brand as brand_module
from app.services import creator as creator_module
from app.services.brand import BrandService
from app.services.creator import CreatorService
from app.services.profile_summary import _Rank, initials, pick_default, stored_role
from tests.unit import test_auth as auth_tests

# test_auth.py's SQLite app and payloads, reused as they are.
client = auth_tests.client
session_factory = auth_tests.session_factory
MULTI_PROFILE, VALID, bearer = auth_tests.MULTI_PROFILE, auth_tests.VALID, auth_tests.bearer

ME = "/api/v1/auth/me"
ACTIVE = "/api/v1/auth/me/active-role"


def register(client: TestClient, body: dict) -> dict[str, str]:
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 201, response.text
    return bearer(response.json()["tokens"]["access_token"])


def dual(client: TestClient) -> dict[str, str]:
    return register(client, MULTI_PROFILE)


def set_scores(monkeypatch, creator: float, brand: float) -> None:
    monkeypatch.setattr(
        CreatorService, "completeness", lambda self, profile: SimpleNamespace(score=creator)
    )
    monkeypatch.setattr(
        BrandService, "completeness", lambda self, profile: SimpleNamespace(score=brand)
    )


def set_status(session_factory, model, status: str) -> None:
    with session_factory() as db:
        db.scalars(select(model)).one().status = status
        db.commit()


# ---- Pure rules -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "fallback", "expected"),
    [
        ("Priya Studio", "x@example.com", "PS"),
        ("aurum foods india", "", "AF"),
        ("Priya", "", "P"),
        ("  ", "zed@example.com", "Z"),
        (None, "zed@example.com", "Z"),
        ("-- Café", "", "C"),
    ],
)
def test_initials(name, fallback, expected) -> None:
    assert initials(name, fallback) == expected


def test_default_rule_published_then_completeness_then_creator() -> None:
    C, B = UserRole.CREATOR, UserRole.BRAND
    assert pick_default({}) is None
    assert pick_default({B: _Rank(False, 0.1)}) == B
    assert pick_default({C: _Rank(False, 0.9), B: _Rank(True, 0.6)}) == B  # published first
    assert pick_default({C: _Rank(True, 0.6), B: _Rank(True, 0.7)}) == B  # then completeness
    assert pick_default({C: _Rank(False, 0.4), B: _Rank(False, 0.4)}) == C  # tie → CREATOR


def test_stored_role_only_while_held() -> None:
    def user(roles, active):
        return SimpleNamespace(active_role=active, has_role=lambda role: role.value in roles)

    assert stored_role(user({"BRAND", "CREATOR"}, "BRAND")) == UserRole.BRAND
    assert stored_role(user({"CREATOR"}, "BRAND")) is None
    assert stored_role(user({"CREATOR"}, None)) is None
    assert stored_role(SimpleNamespace(has_role=lambda role: True)) is None  # no attribute


# ---- GET /auth/me -----------------------------------------------------------------------


def test_me_shape_for_a_creator_whose_setup_has_not_started(client: TestClient) -> None:
    body = client.get(ME, headers=register(client, VALID)).json()
    assert set(body) == {"id", "email", "roles", "is_active", "active_role", "profiles"}
    assert body["roles"] == ["CREATOR"]
    assert body["active_role"] == "CREATOR"
    assert body["profiles"] == [
        {
            "role": "CREATOR",
            "profile_id": None,
            "display_name": None,
            "initials": "P",  # from priya@example.com
            "status": None,
            "completeness": 0.0,
            "publish_threshold": 0.6,
            "setup_step": None,
        }
    ]


def test_me_brand_only(client: TestClient, session_factory: sessionmaker[Session]) -> None:
    headers = register(
        client,
        {**VALID, "email": "aurum@example.com", "role": None, "roles": ["BRAND"],
         "brand_profile": MULTI_PROFILE["brand_profile"]},
    )
    set_status(session_factory, BrandProfile, "DRAFT")
    body = client.get(ME, headers=headers).json()
    assert body["active_role"] == "BRAND"
    [profile] = body["profiles"]
    assert profile["role"] == "BRAND" and profile["profile_id"] is not None
    assert profile["display_name"] == "Priya Studio" and profile["initials"] == "PS"


def test_a_profile_made_at_registration_counts_as_not_started(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    """Like GET /brands/me (404 while NOT_STARTED): no id, 0 %, the registration name kept."""
    headers = dual(client)
    set_status(session_factory, CreatorProfile, "NOT_STARTED")
    with session_factory() as db:
        assert db.scalars(select(BrandProfile)).one().status == "NOT_STARTED"
    creator, brand = client.get(ME, headers=headers).json()["profiles"]
    assert brand == {
        "role": "BRAND",
        "profile_id": None,
        "display_name": "Priya Studio",
        "initials": "PS",
        "status": "NOT_STARTED",
        "completeness": 0.0,
        "publish_threshold": 0.6,
        "setup_step": None,
    }
    assert (creator["profile_id"], creator["status"], creator["completeness"]) == (
        None, "NOT_STARTED", 0.0)
    assert creator["display_name"] == "Priya"


def test_me_dual_role_lists_both_profiles_with_live_completeness(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers = dual(client)
    set_status(session_factory, BrandProfile, "DRAFT")  # setup started
    body = client.get(ME, headers=headers).json()
    assert [p["role"] for p in body["profiles"]] == ["CREATOR", "BRAND"]
    creator, brand = body["profiles"]
    with session_factory() as db:
        cp = db.scalars(select(CreatorProfile)).one()
        bp = db.scalars(select(BrandProfile)).one()
        assert creator["profile_id"] == str(cp.id) and brand["profile_id"] == str(bp.id)
        # The same numbers GET /creators/me and GET /brands/me show, worked out afresh.
        assert creator["completeness"] == CreatorService(db).completeness(cp).score
        assert brand["completeness"] == BrandService(db).completeness(bp).score
        assert (creator["status"], brand["status"]) == (cp.status, bp.status)
        assert (creator["setup_step"], brand["setup_step"]) == (cp.setup_step, bp.setup_step)
    assert (creator["display_name"], creator["initials"]) == ("Priya", "P")


@pytest.mark.parametrize(
    ("creator_score", "brand_score", "published", "expected"),
    [
        (0.4, 0.4, None, "CREATOR"),  # tie
        (0.3, 0.5, None, "BRAND"),  # further along
        (0.9, 0.2, BrandProfile, "BRAND"),  # published beats a fuller draft
        (0.2, 0.9, CreatorProfile, "CREATOR"),
    ],
)
def test_me_default_active_role(
    client, session_factory, monkeypatch, creator_score, brand_score, published, expected
) -> None:
    headers = dual(client)
    set_scores(monkeypatch, creator_score, brand_score)
    set_status(session_factory, BrandProfile, "DRAFT")  # both setups started
    if published is not None:
        set_status(session_factory, published, "PUBLISHED")
    assert client.get(ME, headers=headers).json()["active_role"] == expected


def test_stored_role_wins_over_the_default(client, monkeypatch) -> None:
    headers = dual(client)
    set_scores(monkeypatch, 0.9, 0.1)
    assert client.get(ME, headers=headers).json()["active_role"] == "CREATOR"
    assert client.put(ACTIVE, json={"role": "BRAND"}, headers=headers).status_code == 200
    assert client.get(ME, headers=headers).json()["active_role"] == "BRAND"


def test_a_stored_role_no_longer_held_is_ignored(client, session_factory) -> None:
    headers = register(client, VALID)
    with session_factory() as db:
        db.scalars(select(User)).one().active_role = "BRAND"
        db.commit()
    assert client.get(ME, headers=headers).json()["active_role"] == "CREATOR"


def test_other_auth_responses_are_unchanged(client: TestClient) -> None:
    register_body = client.post("/api/v1/auth/register", json=MULTI_PROFILE).json()
    login_body = client.post(
        "/api/v1/auth/login",
        json={"email": MULTI_PROFILE["email"], "password": MULTI_PROFILE["password"]},
    ).json()
    for body in (register_body, login_body):
        assert set(body["user"]) == {"id", "email", "roles", "is_active"}
    assert set(client.post("/api/v1/auth/refresh").json()) == {
        "access_token", "token_type", "expires_in"
    }


# ---- PUT /auth/me/active-role -------------------------------------------------------------


def test_put_stores_the_role_and_returns_me(client, session_factory) -> None:
    headers = dual(client)
    response = client.put(ACTIVE, json={"role": "BRAND"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["active_role"] == "BRAND"
    assert len(response.json()["profiles"]) == 2
    with session_factory() as db:
        assert db.scalars(select(User)).one().active_role == "BRAND"


def test_put_is_idempotent(client, session_factory) -> None:
    headers = dual(client)
    first = client.put(ACTIVE, json={"role": "CREATOR"}, headers=headers)
    second = client.put(ACTIVE, json={"role": "CREATOR"}, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    with session_factory() as db:
        assert db.scalars(select(User)).one().active_role == "CREATOR"


def test_put_a_role_not_held_is_403_and_stores_nothing(client, session_factory) -> None:
    headers = register(client, VALID)
    response = client.put(ACTIVE, json={"role": "BRAND"}, headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"] == "That role is not active on your account."
    with session_factory() as db:
        assert db.scalars(select(User)).one().active_role is None


@pytest.mark.parametrize(
    "body", [{"role": "ADMIN"}, {"role": "creator"}, {"role": "FOO"}, {}, {"role": "BRAND", "x": 1}]
)
def test_put_rejects_admin_and_unknown_values(client, body) -> None:
    assert client.put(ACTIVE, json=body, headers=dual(client)).status_code == 422


def test_put_requires_a_token(client: TestClient) -> None:
    assert client.put(ACTIVE, json={"role": "BRAND"}).status_code == 401


# ---- deps.get_active_role --------------------------------------------------------------------


def role_app(roles: set[str], active: str | None = None) -> TestClient:
    """A tiny app whose user is a stand-in: get_active_role must not need the database."""
    app = FastAPI()

    @app.get("/role")
    def role(active_role: ActiveRole) -> dict[str, str | None]:
        return {"role": active_role.value if active_role else None}

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=uuid4(), active_role=active, has_role=lambda role: role.value in roles
    )
    return TestClient(app)


@pytest.mark.parametrize(
    ("roles", "stored", "expected"),
    [
        ({"CREATOR", "BRAND"}, None, "CREATOR"),  # today's Creator-first behaviour
        ({"CREATOR", "BRAND"}, "BRAND", "BRAND"),  # the stored choice
        ({"CREATOR"}, "BRAND", "CREATOR"),  # stored but no longer held
        ({"BRAND"}, None, "BRAND"),
        ({"ADMIN"}, None, None),
    ],
)
def test_get_active_role_without_header(roles, stored, expected) -> None:
    assert role_app(roles, stored).get("/role").json() == {"role": expected}


def test_get_active_role_with_header() -> None:
    client = role_app({"CREATOR", "BRAND", "ADMIN"}, active="CREATOR")
    assert client.get("/role", headers={"X-Active-Role": "BRAND"}).json() == {"role": "BRAND"}
    # Membership only; each endpoint decides which roles it serves.
    assert client.get("/role", headers={"X-Active-Role": "ADMIN"}).json() == {"role": "ADMIN"}
    assert client.get("/role", headers={"X-Active-Role": "nope"}).status_code == 422


def test_get_active_role_header_not_held_is_403() -> None:
    response = role_app({"CREATOR"}).get("/role", headers={"X-Active-Role": "BRAND"})
    assert response.status_code == 403
    assert response.json()["detail"] == "That role is not active on your account."


def test_get_active_role_reads_no_profile(monkeypatch) -> None:
    """No completeness (and no profile query) per request."""

    def boom(*_args, **_kwargs):
        raise AssertionError("get_active_role must not compute completeness")

    monkeypatch.setattr(creator_module.CreatorService, "completeness", boom)
    monkeypatch.setattr(brand_module.BrandService, "completeness", boom)
    assert role_app({"CREATOR", "BRAND"}).get("/role").json() == {"role": "CREATOR"}


def test_search_and_knowledge_keep_their_own_allowed_roles() -> None:
    from fastapi import HTTPException

    assert search_actor(UserRole.CREATOR) is not None
    assert search_actor(UserRole.BRAND) is None and search_actor(None) is None
    assert search_actor(UserRole.ADMIN) is None
    assert asking_role(UserRole.BRAND) == UserRole.BRAND
    assert asking_role(UserRole.CREATOR) == UserRole.CREATOR
    with pytest.raises(HTTPException) as admin:
        asking_role(UserRole.ADMIN)
    assert admin.value.status_code == 403
    assert admin.value.detail == "That role is not active on your account."
    with pytest.raises(HTTPException) as none:
        asking_role(None)
    assert none.value.detail == "Only brands and creators can ask questions."
