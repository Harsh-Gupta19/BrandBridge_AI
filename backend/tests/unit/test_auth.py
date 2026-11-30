"""Auth endpoint tests.

Runs against an in-memory SQLite database, so no Postgres is needed.
Auth and profile tables are created; JSONB compiles as JSON for SQLite.

    pytest tests/unit/test_auth.py
"""

from __future__ import annotations

from collections.abc import Iterator

import bcrypt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper so relationships resolve)
from app.api.deps import CurrentUser, require_role
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.database.base import Base
from app.database.session import get_db
from app.models.brand_profile import BrandProfile
from app.models.creator_profile import CreatorProfile
from app.models.enums import UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(_type, _compiler, **_kwargs):
    return "JSON"


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            UserRoleRow.__table__,
            CreatorProfile.__table__,
            BrandProfile.__table__,
            # GET /auth/me works out each profile's completeness from these.
            *(
                Base.metadata.tables[name]
                for name in (
                    "creator_preferences",
                    "rate_card_items",
                    "social_accounts",
                    "brand_products",
                    "documents",
                    # the brand's document list leaves out AI sample guidelines by their chunks
                    "document_chunks",
                )
            ),
        ],
    )
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    engine.dispose()


@pytest.fixture()
def client(session_factory: sessionmaker[Session]) -> TestClient:
    def override_get_db() -> Iterator[Session]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(auth_endpoints.router, prefix="/api/v1")

    @app.get("/api/v1/brand-only", dependencies=[Depends(require_role(UserRole.BRAND))])
    def brand_only(user: CurrentUser) -> dict[str, str]:
        return {"email": user.email}

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


VALID = {
    "email": "priya@example.com",
    "password": "millet2026",
    "role": "CREATOR",
    "accepted_terms": True,
}


REFRESH_COOKIE = "bb_refresh"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def set_cookie_header(response) -> str:
    return response.headers.get("set-cookie", "")


def test_register_returns_user_and_tokens(client: TestClient) -> None:
    response = client.post("/api/v1/auth/register", json=VALID)

    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "priya@example.com"
    assert body["user"]["roles"] == ["CREATOR"]
    assert body["user"]["is_active"] is True
    assert body["tokens"]["access_token"]
    assert body["tokens"]["token_type"] == "bearer"
    assert body["tokens"]["expires_in"] == 30 * 60
    # The hash must never leave the server.
    assert "hashed_password" not in body["user"]


def test_legacy_bcrypt_login_accepts_only_correct_password_without_rewriting_hash(
    client: TestClient, session_factory: sessionmaker[Session],
) -> None:
    original = bcrypt.hashpw(b"legacy-test-password", bcrypt.gensalt(rounds=4)).decode()
    with session_factory() as db:
        user = User(email="legacy@example.com", hashed_password=original, is_active=True,
                    roles=[UserRoleRow(role=UserRole.CREATOR)])
        db.add(user)
        db.commit()
    wrong = client.post("/api/v1/auth/login", json={
        "email": "legacy@example.com", "password": "wrong-password",
    })
    assert wrong.status_code == 401
    right = client.post("/api/v1/auth/login", json={
        "email": "legacy@example.com", "password": "legacy-test-password",
    })
    assert right.status_code == 200
    assert right.json()["tokens"]["access_token"]
    assert "hashed_password" not in right.json()["user"]
    with session_factory() as db:
        assert db.scalar(select(User.hashed_password).where(User.email == "legacy@example.com")) == original


def test_password_compatibility_rejects_invalid_hashes_and_keeps_new_hash_format():
    assert not verify_password("password", "$2b$not-a-valid-hash")
    hashed = bcrypt.hashpw(b"a" * 72, bcrypt.gensalt(rounds=4)).decode()
    assert not verify_password("a" * 73, hashed)
    modern = hash_password("new-test-password")
    assert modern.startswith("pbkdf2_sha256$")
    assert verify_password("new-test-password", modern)
    assert not verify_password("wrong-password", modern)


def test_refresh_token_is_an_httponly_cookie_not_in_the_body(client: TestClient) -> None:
    response = client.post("/api/v1/auth/register", json=VALID)

    assert "refresh_token" not in response.json()["tokens"]
    cookie = set_cookie_header(response)
    assert cookie.startswith(f"{REFRESH_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/api/v1/auth" in cookie
    # A new account gets a browser-session cookie.
    assert "Max-Age" not in cookie


def test_register_normalises_email_case(client: TestClient) -> None:
    client.post("/api/v1/auth/register", json={**VALID, "email": "Priya@Example.COM"})
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "priya@example.com", "password": VALID["password"]},
    )
    assert response.status_code == 200


def test_duplicate_email_is_409(client: TestClient) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    response = client.post("/api/v1/auth/register", json={**VALID, "email": "PRIYA@example.com"})

    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "short1"},  # under 8 characters
        {"password": "nodigitshere"},  # no number
        {"password": "12345678"},  # no letter
        {"password": "a1" * 65},  # over 128 characters
        {"role": "ADMIN"},  # not self-selectable
        {"accepted_terms": "true"},
        {"accepted_terms": 1},
        {"accepted_terms": False},  # terms not accepted
        {"email": "not-an-email"},  # malformed address
    ],
)
def test_register_rejects_bad_input(client: TestClient, overrides: dict) -> None:
    response = client.post("/api/v1/auth/register", json={**VALID, **overrides})
    assert response.status_code == 422


def test_login_succeeds_with_correct_password(client: TestClient) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": VALID["email"], "password": VALID["password"]},
    )
    assert response.status_code == 200
    assert response.json()["user"]["roles"] == ["CREATOR"]


def test_wrong_password_and_unknown_email_give_the_same_answer(client: TestClient) -> None:
    """Account enumeration guard: both failures must look identical."""
    client.post("/api/v1/auth/register", json=VALID)

    wrong_password = client.post(
        "/api/v1/auth/login", json={"email": VALID["email"], "password": "wrong-password-1"}
    )
    unknown_email = client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password-1"}
    )

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_deactivated_account_cannot_sign_in(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    with session_factory() as db:
        db.execute(update(User).values(is_active=False))
        db.commit()

    response = client.post(
        "/api/v1/auth/login", json={"email": VALID["email"], "password": VALID["password"]}
    )
    assert response.status_code == 403


def test_me_requires_a_token(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_returns_the_signed_in_user(client: TestClient) -> None:
    tokens = client.post("/api/v1/auth/register", json=VALID).json()["tokens"]
    response = client.get("/api/v1/auth/me", headers=bearer(tokens["access_token"]))
    assert response.status_code == 200
    assert response.json()["email"] == VALID["email"]
    assert response.json()["roles"] == ["CREATOR"]


def test_refresh_token_is_rejected_as_an_access_token(client: TestClient) -> None:
    """The typ claim stops a refresh token being used to call the API."""
    client.post("/api/v1/auth/register", json=VALID)
    response = client.get("/api/v1/auth/me", headers=bearer(client.cookies[REFRESH_COOKIE]))
    assert response.status_code == 401


def test_refresh_uses_the_cookie_and_rotates_it(client: TestClient) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    old_cookie = client.cookies[REFRESH_COOKIE]

    response = client.post("/api/v1/auth/refresh")

    assert response.status_code == 200
    assert response.json()["access_token"]
    assert "refresh_token" not in response.json()
    assert client.cookies[REFRESH_COOKIE] != old_cookie
    me = client.get("/api/v1/auth/me", headers=bearer(response.json()["access_token"]))
    assert me.status_code == 200


def test_refresh_without_a_cookie_is_401(client: TestClient) -> None:
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_refresh_rejects_a_garbage_cookie(client: TestClient) -> None:
    client.cookies.set(REFRESH_COOKIE, "not.a.token")
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_refresh_ignores_a_token_in_the_body(client: TestClient) -> None:
    """Only the cookie counts; the old body field is gone."""
    client.post("/api/v1/auth/register", json=VALID)
    token = client.cookies[REFRESH_COOKIE]
    client.cookies.clear()
    response = client.post("/api/v1/auth/refresh", json={"refresh_token": token})
    assert response.status_code == 401


@pytest.mark.parametrize("remember", [True, False])
def test_remember_me_controls_cookie_lifetime_across_refresh(
    client: TestClient, remember: bool
) -> None:
    client.post("/api/v1/auth/register", json=VALID)
    client.cookies.clear()
    login = client.post(
        "/api/v1/auth/login",
        json={"email": VALID["email"], "password": VALID["password"], "remember": remember},
    )
    refreshed = client.post("/api/v1/auth/refresh")

    for response in (login, refreshed):
        cookie = set_cookie_header(response)
        assert (f"Max-Age={settings.refresh_token_expire_days * 24 * 60 * 60}" in cookie) is remember


def test_logout_clears_the_cookie_without_needing_a_token(client: TestClient) -> None:
    client.post("/api/v1/auth/register", json=VALID)

    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 200
    cookie = set_cookie_header(response)
    assert cookie.startswith(f'{REFRESH_COOKIE}=""') or cookie.startswith(f"{REFRESH_COOKIE}=;")
    assert "Max-Age=0" in cookie
    assert "Path=/api/v1/auth" in cookie
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_require_role_checks_role_membership(client: TestClient) -> None:
    creator = client.post("/api/v1/auth/register", json=VALID).json()["tokens"]
    brand = client.post(
        "/api/v1/auth/register", json={**VALID, "email": "brand@example.com", "role": "BRAND"}
    ).json()["tokens"]

    as_creator = client.get("/api/v1/brand-only", headers=bearer(creator["access_token"]))
    as_brand = client.get("/api/v1/brand-only", headers=bearer(brand["access_token"]))
    assert as_creator.status_code == 403
    assert as_brand.status_code == 200


MULTI_PROFILE = {
    "email": "both@example.com",
    "password": "millet2026",
    "accepted_terms": True,
    "roles": ["CREATOR", "BRAND"],
    "creator_profile": {"display_name": "Priya", "bio": "Food creator", "location": "Mumbai"},
    "brand_profile": {"brand_name": "Priya Studio", "industry": "Food", "description": "Recipes"},
}


def test_register_both_profiles(client: TestClient, session_factory: sessionmaker[Session]) -> None:
    response = client.post("/api/v1/auth/register", json=MULTI_PROFILE)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user"]["roles"] == ["BRAND", "CREATOR"]
    with session_factory() as db:
        user = db.scalars(select(User)).one()
        assert user.creator_profile.display_name == "Priya"
        assert user.creator_profile.bio == "Food creator"
        assert user.brand_profile.brand_name == "Priya Studio"
        assert user.brand_profile.industry == "Food"
        assert user.creator_profile.user_id == user.brand_profile.user_id == user.id
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": MULTI_PROFILE["email"],
            "password": MULTI_PROFILE["password"],
        },
    )
    assert login.json()["user"]["roles"] == ["BRAND", "CREATOR"]
    refreshed = client.post("/api/v1/auth/refresh")
    headers = bearer(refreshed.json()["access_token"])
    assert client.get("/api/v1/auth/me", headers=headers).json()["roles"] == ["BRAND", "CREATOR"]
    assert client.get("/api/v1/brand-only", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"roles": []},
        {"roles": ["ADMIN"]},
        {"roles": ["CREATOR", "ADMIN"]},
        {"roles": ["CREATOR", "CREATOR"]},
        {"roles": ["CREATOR"]},
        {"role": "CREATOR"},
        {"creator_profile": None},
        {"brand_profile": None},
        {"creator_profile": {"display_name": "   "}},
        {"brand_profile": {"brand_name": "   "}},
    ],
)
def test_invalid_multi_profile_creates_nothing(
    client: TestClient,
    session_factory: sessionmaker[Session],
    overrides: dict,
) -> None:
    response = client.post("/api/v1/auth/register", json={**MULTI_PROFILE, **overrides})
    assert response.status_code == 422
    with session_factory() as db:
        assert db.scalars(select(User)).all() == []
        assert db.scalars(select(CreatorProfile)).all() == []
        assert db.scalars(select(BrandProfile)).all() == []


@pytest.mark.parametrize(
    "role,profile,other_model",
    [
        ("CREATOR", "creator_profile", BrandProfile),
        ("BRAND", "brand_profile", CreatorProfile),
    ],
)
def test_register_single_profile(
    client: TestClient,
    session_factory: sessionmaker[Session],
    role,
    profile,
    other_model,
) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": MULTI_PROFILE["email"],
            "password": MULTI_PROFILE["password"],
            "accepted_terms": True,
            "roles": [role],
            profile: MULTI_PROFILE[profile],
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["user"]["roles"] == [role]
    with session_factory() as db:
        assert db.scalars(select(other_model)).all() == []
