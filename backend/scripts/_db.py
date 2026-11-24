"""``--db <name>``: choose a local database for a script before settings load.

``--db rag-work`` reads ``DATABASE_URL`` from ``<repo>/.env.rag-work`` (gitignored) and
puts it in the process environment, which overrides ``.env``. Call ``use_database()``
before importing anything from ``app`` (settings read the environment on import).

Only local databases are allowed (localhost / 127.0.0.1 / ::1) through ``use_database``.
``use_supabase()`` is the one exception, for scripts that explicitly offer ``--db supabase``
(F7: loading product sheets): it reads DATABASE_URL from the root ``.env`` and refuses unless
the host is Supabase on the session pooler port (5432).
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


SUPABASE_SUFFIXES = (".supabase.com", ".supabase.co")


def use_supabase(env_file: Path | None = None) -> str:
    """Target the shared Supabase database from the root .env (never another host). Refuses
    when DATABASE_URL in the process environment points elsewhere. Returns a label with no
    secret."""
    url = _read_url(env_file or REPO_ROOT / ".env")
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://", 1))
    if not (parts.hostname or "").endswith(SUPABASE_SUFFIXES):
        raise DatabaseChoiceError("--db supabase: .env DATABASE_URL is not a Supabase host.")
    if parts.port != 5432:
        raise DatabaseChoiceError("--db supabase: use the session pooler (port 5432).")
    current = os.environ.get("DATABASE_URL")
    if current and current != url:
        raise DatabaseChoiceError("--db supabase: DATABASE_URL in the environment points at "
                                  "another database; unset it first.")
    os.environ["DATABASE_URL"] = url
    return f"supabase (session pooler :{parts.port})"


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
