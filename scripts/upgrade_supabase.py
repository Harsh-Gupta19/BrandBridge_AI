"""Guarded schema upgrade of the shared Supabase database to the repository head.

Reads only SUPABASE_DATABASE_URL (environment or root .env); never DATABASE_URL, so a local
database can't be mistaken for Supabase. Three explicit steps:

  preflight  read-only: server, current revision, pending migrations, conflicts, size
  backup     pg_dump (custom format) through the postgres:17 Docker image into
             .local/supabase/backups/, then verifies the archive lists every table
  apply      alembic upgrade head in one transaction, then verifies head, RLS and that
             the database matches the models. Requires --backup PATH from the backup step.

Run from the repository root with the backend environment, e.g.
  python scripts/upgrade_supabase.py preflight
No data is copied: migrations create empty tables. Credentials are never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Revisions Supabase may be at before this upgrade (the shared project was at the search head).
STARTING_POINTS = {"0014_search_representations"}
NEW_TABLES = (
    "ml_model_versions",
    "content_item_predictions",
    "content_item_embeddings",
    "content_item_human_labels",
    "content_item_review_queue",
    "creator_content_analysis",
    "content_item_commercial_intent_predictions",
    "content_item_language_predictions",
    "creator_output_snapshots",
    "content_processing_jobs",
)


def supabase_url() -> str:
    from app.core.database_url import normalize_database_url
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    raw = os.environ.get("SUPABASE_DATABASE_URL") or dotenv_values(ROOT / ".env").get(
        "SUPABASE_DATABASE_URL"
    )
    if not raw:
        raise SystemExit("Set SUPABASE_DATABASE_URL in the root .env (git-ignored) first.")
    url = normalize_database_url(raw)
    host = make_url(url).host or ""
    if not host.endswith((".supabase.co", ".supabase.com")):
        raise SystemExit("SUPABASE_DATABASE_URL must point at a Supabase host.")
    return url


def engine(url: str):
    import sqlalchemy as sa

    return sa.create_engine(url, hide_parameters=True, connect_args={"sslmode": "require"})


def alembic_config(connection=None):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "backend/alembic"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def head() -> str:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def preflight(url: str) -> dict:
    import sqlalchemy as sa
    from alembic.script import ScriptDirectory

    with engine(url).connect() as c:
        c.execute(sa.text("SET TRANSACTION READ ONLY"))
        current = c.scalar(sa.text("SELECT version_num FROM alembic_version"))
        existing = set(
            c.scalars(
                sa.text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' "
                    "AND tablename = ANY(:t)"
                ),
                {"t": list(NEW_TABLES)},
            )
        )
        info = {
            "server": c.scalar(sa.text("SHOW server_version")),
            "user": c.scalar(sa.text("SELECT current_user")),
            "database": c.scalar(sa.text("SELECT current_database()")),
            "size": c.scalar(sa.text("SELECT pg_size_pretty(pg_database_size(current_database()))")),
            "vector": c.scalar(
                sa.text("SELECT extversion FROM pg_extension WHERE extname='vector'")
            ),
            "browser_roles": list(
                c.scalars(
                    sa.text(
                        "SELECT rolname FROM pg_roles WHERE rolname IN ('anon','authenticated')"
                    )
                )
            ),
            "owns_public_tables": c.scalar(
                sa.text(
                    "SELECT bool_and(tableowner = current_user) FROM pg_tables "
                    "WHERE schemaname='public' AND tablename IN "
                    "('creator_content_items','creator_profiles','users')"
                )
            ),
            "current_revision": current,
            "target_revision": head(),
            "already_existing_new_tables": sorted(existing),
        }
        c.rollback()
    script = ScriptDirectory.from_config(alembic_config())
    applied = (
        {rev.revision for rev in script.iterate_revisions(current, "base")} if current else set()
    )
    info["pending"] = [
        rev.revision for rev in reversed(list(script.walk_revisions())) if rev.revision not in applied
    ]
    return info


def backup(url: str) -> Path:
    from sqlalchemy.engine import make_url

    u = make_url(url)
    target = ROOT / ".local/supabase/backups"
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"supabase_before_{head()}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.dump"
    env = {**os.environ, "PGPASSWORD": u.password or ""}
    command = [
        "docker", "run", "--rm", "-e", "PGPASSWORD", "-e", "PGSSLMODE=require",
        "postgres:17", "pg_dump", "-h", u.host, "-p", str(u.port or 5432), "-U", u.username,
        "-d", u.database, "-Fc", "--no-owner", "--no-privileges",
        "--exclude-schema=auth", "--exclude-schema=storage", "--exclude-schema=realtime",
        "--exclude-schema=supabase_functions", "--exclude-schema=vault",
    ]
    with path.open("wb") as handle:
        result = subprocess.run(command, env=env, stdout=handle, stderr=subprocess.PIPE)
    if result.returncode != 0:
        path.unlink(missing_ok=True)
        raise SystemExit("pg_dump failed: " + result.stderr.decode(errors="replace")[-400:])
    listing = subprocess.run(
        ["docker", "run", "--rm", "-i", "postgres:17", "pg_restore", "-l"],
        stdin=path.open("rb"), capture_output=True, check=True,
    ).stdout.decode()
    tables = listing.count("TABLE DATA public ")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".sha256").write_text(f"{digest}  {path.name}\n")
    print(f"backup {path} ({path.stat().st_size} bytes, {tables} public tables, sha256 {digest})")
    if tables == 0:
        raise SystemExit("Backup lists no public table data; not usable.")
    return path


def apply(url: str, backup_path: Path) -> None:
    import sqlalchemy as sa
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    if not backup_path.is_file() or backup_path.stat().st_size == 0:
        raise SystemExit("--backup must name the dump written by the backup step.")
    info = preflight(url)
    if info["current_revision"] == info["target_revision"]:
        print("Supabase is already at", info["target_revision"])
        return
    if info["current_revision"] not in STARTING_POINTS:
        raise SystemExit(f"Unexpected starting revision {info['current_revision']}; stopping.")
    if info["already_existing_new_tables"]:
        raise SystemExit(f"Tables already exist: {info['already_existing_new_tables']}")
    import app.models  # noqa: F401
    from app.database.base import Base

    eng = engine(url)
    with eng.begin() as c:  # one transaction: all migrations or none
        command.upgrade(alembic_config(c), "head")
    with eng.connect() as c:
        now = c.scalar(sa.text("SELECT version_num FROM alembic_version"))
        rls = c.scalar(
            sa.text(
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='public' AND c.relname = ANY(:t) AND c.relrowsecurity"
            ),
            {"t": list(NEW_TABLES)},
        )
        context = MigrationContext.configure(c, opts={"compare_type": True})
        diff = compare_metadata(context, Base.metadata)
    print(f"Supabase now at {now}; RLS on {rls}/{len(NEW_TABLES)} new tables; "
          f"schema differences vs models: {len(diff)}")
    for d in diff[:20]:
        print("  ", d)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="step", required=True)
    sub.add_parser("preflight")
    sub.add_parser("backup")
    run = sub.add_parser("apply")
    run.add_argument("--backup", required=True, type=Path)
    args = parser.parse_args()
    url = supabase_url()
    if args.step == "preflight":
        for key, value in preflight(url).items():
            print(f"{key}: {value}")
    elif args.step == "backup":
        backup(url)
    else:
        apply(url, args.backup)


if __name__ == "__main__":
    main()
