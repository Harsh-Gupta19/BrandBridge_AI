"""Topic 8 E4c: with PERF_RELEASE_AUTH_CONNECTION the sign-in check ends its read-only
transaction once the user is loaded, so the connection is back in the pool before the endpoint
runs; the user stays loaded and attached (no extra query). Off by default.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

import app.models  # noqa: F401
from app.api.deps import get_current_user
from app.core.config import Settings, settings
from app.core.security import create_access_token
from app.database.base import Base
from app.models.enums import UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.services.auth_service import AuthService


@pytest.fixture()
def db(tmp_path) -> Iterator[Session]:
    # A file database with a real connection pool, so checked-out connections can be counted.
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}", poolclass=QueuePool)
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[t]
                                             for t in ("users", "user_roles")])
    session = sessionmaker(bind=engine, autoflush=False)()
    yield session
    session.close()
    engine.dispose()


def a_user(db: Session):
    user = User(email="ana@example.com", hashed_password="x", is_active=True,
                roles=[UserRoleRow(role=UserRole.CREATOR)])
    db.add(user)
    db.commit()
    user_id = user.id
    db.expunge_all()  # a fresh request: nothing in the identity map
    return user_id


def sign_in(db: Session, user_id) -> User:
    token = create_access_token(subject=str(user_id), email="ana@example.com",
                                roles=[UserRole.CREATOR])
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    return get_current_user(creds, AuthService(db))


def connections_held(db: Session) -> int:
    return db.get_bind().pool.checkedout()


def count_statements(db: Session) -> list[str]:
    seen: list[str] = []
    event.listen(db.get_bind(), "before_cursor_execute",
                 lambda _c, _cur, statement, *_r: seen.append(statement))
    return seen


def test_on_the_connection_is_released_and_the_user_stays_loaded(db, monkeypatch):
    user_id = a_user(db)
    monkeypatch.setattr(settings, "perf_release_auth_connection", True)

    user = sign_in(db, user_id)

    assert connections_held(db) == 0  # connection back in the pool
    assert user in db  # still attached: lazy relationships keep working
    seen = count_statements(db)
    assert user.id == user_id and user.email == "ana@example.com"
    assert user.has_role(UserRole.CREATOR) and not user.has_role(UserRole.BRAND)
    assert seen == []  # nothing expired, nothing re-read


def test_off_the_transaction_stays_open_as_before(db, monkeypatch):
    user_id = a_user(db)
    monkeypatch.setattr(settings, "perf_release_auth_connection", False)

    user = sign_in(db, user_id)

    assert connections_held(db) == 1  # held until the request's session closes
    assert user.has_role(UserRole.CREATOR)


def test_pending_changes_are_never_rolled_back(db):
    user_id = a_user(db)
    other = User(email="new@example.com", hashed_password="x", is_active=True, roles=[])
    db.add(other)

    user = AuthService(db).get_user(user_id, end_read=True)

    assert other in db.new  # the rollback was skipped
    assert connections_held(db) == 1 and user is not None


def test_the_setting_is_off_by_default():
    assert Settings.model_fields["perf_release_auth_connection"].default is False
