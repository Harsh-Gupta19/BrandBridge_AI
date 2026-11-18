"""Connections to the local model-development databases (never Supabase).

* Work database (``WORK_DATABASE_URL``): the writable restore of the freeze v1 dump in the
  ``brandbridge-work`` container (``scripts/restore_work_db.ps1``). Use ``WorkSessionLocal`` /
  ``get_work_db`` from scripts and services; repositories still never commit.
* Freeze database (``FREEZE_DATABASE_URL``): the read-only ``trainer`` login on
  ``brandbridge-freeze:v1``. Only pinged here, for /health.

The application's own data stays in ``app.database.session`` (``DATABASE_URL``). Layer rule:
``app.ml`` and ``app.ai`` never import this module (tests/unit/test_import_rules.py).
"""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

PING_TIMEOUT_SECONDS = 2


class WorkDatabaseNotConfiguredError(RuntimeError):
    """WORK_DATABASE_URL is not set."""


def _url(secret: SecretStr | None) -> str | None:
    return secret.get_secret_value() if secret is not None else None


@lru_cache(maxsize=1)
def get_work_engine() -> Engine:
    url = _url(settings.work_database_url)
    if not url:
        raise WorkDatabaseNotConfiguredError(
            "WORK_DATABASE_URL is not set; restore the work database first "
            "(scripts/restore_work_db.ps1) and add its URL to .env."
        )
    return create_engine(url, pool_pre_ping=True)


@lru_cache(maxsize=1)
def _work_session_factory() -> sessionmaker[Session]:
    return sessionmaker(autocommit=False, autoflush=False, bind=get_work_engine())


def WorkSessionLocal() -> Session:  # noqa: N802 - mirrors SessionLocal in app.database.session
    """A new session on the work database."""
    return _work_session_factory()()


def get_work_db() -> Generator[Session, None, None]:
    db = WorkSessionLocal()
    try:
        yield db
    finally:
        db.close()


@lru_cache(maxsize=4)
def _ping_engine(url: str) -> Engine:
    # A small, separate pool with a short connect timeout so /health stays fast when a DB is down.
    return create_engine(
        url,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        connect_args={"connect_timeout": PING_TIMEOUT_SECONDS},
    )


def ping(url: SecretStr | None) -> bool:
    """True when the database at ``url`` answers ``SELECT 1``. Never raises, never logs the URL."""
    raw = _url(url)
    if not raw:
        return False
    try:
        with _ping_engine(raw).connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - any failure means "down"
        return False


def ping_work_db() -> bool:
    return ping(settings.work_database_url)


def ping_freeze_db() -> bool:
    return ping(settings.freeze_database_url)
