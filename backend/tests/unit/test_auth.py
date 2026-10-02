"""Auth endpoint tests.

Runs against an in-memory SQLite database, so no Postgres is needed. Only the
``users`` and ``user_roles`` tables are created; the rest of the schema uses
Postgres-only types and isn't needed here.

    pytest tests/unit/test_auth.py
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every mapper so relationships resolve)
from app.api.deps import CurrentUser, require_role
from app.api.v1.endpoints import auth as auth_endpoints
from app.database.base import Base
from app.database.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[User.__table__, UserRoleRow.__table__])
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


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_returns_user_and_tokens(client: TestClient) -> None:
    response = client.post("/api/v1/auth/register", json=VALID)

    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "priya@example.com"
    assert body["user"]["roles"] == ["CREATOR"]
    assert body["user"]["is_active"] is True
    assert body["tokens"]["access_token"]
    assert body["tokens"]["refresh_token"]
    assert body["tokens"]["token_type"] == "bearer"
    assert body["tokens"]["expires_in"] == 30 * 60
    # The hash must never leave the server.
    assert "hashed_password" not in body["user"]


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
    tokens = client.post("/api/v1/auth/register", json=VALID).json()["tokens"]
    response = client.get("/api/v1/auth/me", headers=bearer(tokens["refresh_token"]))
    assert response.status_code == 401


def test_refresh_returns_a_new_pair(client: TestClient) -> None:
    tokens = client.post("/api/v1/auth/register", json=VALID).json()["tokens"]
    response = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 200
    assert response.json()["access_token"]
    assert response.json()["refresh_token"] != tokens["refresh_token"]


def test_refresh_rejects_a_garbage_token(client: TestClient) -> None:
    response = client.post("/api/v1/auth/refresh", json={"refresh_token": "not.a.token"})
    assert response.status_code == 401


def test_logout_requires_a_token_and_acknowledges(client: TestClient) -> None:
    tokens = client.post("/api/v1/auth/register", json=VALID).json()["tokens"]
    assert client.post("/api/v1/auth/logout").status_code == 401
    response = client.post("/api/v1/auth/logout", headers=bearer(tokens["access_token"]))
    assert response.status_code == 200


def test_require_role_checks_role_membership(client: TestClient) -> None:
    creator = client.post("/api/v1/auth/register", json=VALID).json()["tokens"]
    brand = client.post(
        "/api/v1/auth/register", json={**VALID, "email": "brand@example.com", "role": "BRAND"}
    ).json()["tokens"]

    as_creator = client.get("/api/v1/brand-only", headers=bearer(creator["access_token"]))
    as_brand = client.get("/api/v1/brand-only", headers=bearer(brand["access_token"]))
    assert as_creator.status_code == 403
    assert as_brand.status_code == 200
