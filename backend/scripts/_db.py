"""``--db <name>``: choose a local database for a script before settings load.

``--db rag-work`` reads ``DATABASE_URL`` from ``<repo>/.env.rag-work`` (gitignored) and
puts it in the process environment, which overrides ``.env``. Call ``use_database()``
before importing anything from ``app`` (settings read the environment on import).

Only local databases are allowed (localhost / 127.0.0.1 / ::1): these scripts must never
write to the shared Supabase database.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[2]
DATABASES = {"rag-work": REPO_ROOT / ".env.rag-work"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class DatabaseChoiceError(SystemExit):
    pass


def _read_url(path: Path) -> str:
    if not path.is_file():
        raise DatabaseChoiceError(f"{path.name} not found; create the local work database first.")
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "DATABASE_URL" and value.strip():
            return value.strip().strip("\"'")
    raise DatabaseChoiceError(f"{path.name} has no DATABASE_URL.")


def use_database(name: str) -> str:
    """Load the named local database into DATABASE_URL; return its host:port/db (no secret)."""
    if name not in DATABASES:
        raise DatabaseChoiceError(f"unknown --db {name!r}; choose from {sorted(DATABASES)}")
    url = _read_url(DATABASES[name])
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    if parts.hostname not in LOCAL_HOSTS:
        raise DatabaseChoiceError(f"--db {name} must point at a local database, not "
                                  f"{parts.hostname!r}.")
    os.environ["DATABASE_URL"] = url
    return f"{parts.hostname}:{parts.port}{parts.path}"
