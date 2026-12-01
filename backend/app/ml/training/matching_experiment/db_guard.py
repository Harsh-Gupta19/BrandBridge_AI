"""Database guard (M21): the matching experiment runs only against the local database.

Every database entry point of the experiment calls `require_local` on the URL it is about to use
and refuses any other host. Only the host, port and database name are ever returned or shown;
the user name and password are dropped when the URL is parsed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.core.config import get_settings


class NotLocalDatabaseError(RuntimeError):
    """The database URL does not point at the local database."""


@dataclass(frozen=True)
class LocalDatabaseConfig:
    """Hosts the experiment may connect to."""

    allowed_hosts: frozenset[str] = field(default_factory=lambda: frozenset({"localhost", "127.0.0.1"}))


@dataclass(frozen=True)
class DatabaseTarget:
    """Where a database URL points, without credentials."""

    host: str | None
    port: int | None
    database: str


def database_target(url: str) -> DatabaseTarget:
    """Parse a SQLAlchemy / libpq URL into host, port and database name (credentials dropped)."""
    parts = urlsplit(url)
    return DatabaseTarget(host=parts.hostname, port=parts.port, database=parts.path.lstrip("/"))


LOCAL_ONLY = LocalDatabaseConfig()


def require_local(url: str, config: LocalDatabaseConfig = LOCAL_ONLY) -> DatabaseTarget:
    """Return the URL's target if its host is an allowed local host; raise NotLocalDatabaseError otherwise."""
    target = database_target(url)
    if target.host not in config.allowed_hosts:
        raise NotLocalDatabaseError(
            f"refusing database host {target.host!r}: the matching experiment runs only on "
            f"{sorted(config.allowed_hosts)}")
    return target


def require_local_settings(config: LocalDatabaseConfig = LOCAL_ONLY) -> DatabaseTarget:
    """Check the application's effective DATABASE_URL (environment, then the root .env); return its target."""
    return require_local(get_settings().database_url, config)
