"""Copy the shared database (DATABASE_URL in the root .env) into a local Postgres for Topic 8.

The source is only read, inside one READ ONLY, REPEATABLE READ transaction, so every table
comes from the same moment. The target must already be migrated to the same Alembic head
(`alembic upgrade head` with DATABASE_URL pointing at it); this script refuses otherwise, and
refuses any target that is not on this machine. Works across Postgres major versions (the
source is PG17, the local server may be PG16), unlike pg_dump.

    python hpc/t8/scripts/snapshot_db.py --target "postgresql://$USER@/bb_t8?host=/tmp"

Writes hpc/t8/data_manifest.json (row counts and a content hash per table, the head, the
time). Credentials are never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "hpc" / "t8" / "data_manifest.json"
SKIP = {"alembic_version"}
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


def _plain(url: str) -> str:
    """psycopg wants postgresql://, not SQLAlchemy's postgresql+psycopg://."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _is_local(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    return host in LOCAL_HOSTS or "host=/" in (parsed.query or "")


def _head(conn: psycopg.Connection) -> str:
    return conn.execute("select version_num from alembic_version").fetchone()[0]


def _tables(conn: psycopg.Connection) -> list[str]:
    rows = conn.execute(
        "select table_name from information_schema.tables "
        "where table_schema = 'public' and table_type = 'BASE TABLE' order by table_name"
    ).fetchall()
    return [name for (name,) in rows if name not in SKIP]


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    rows = conn.execute(
        "select column_name from information_schema.columns "
        # Generated columns (e.g. search_tsv) can't be copied; Postgres recomputes them.
        "where table_schema = 'public' and table_name = %s and is_generated = 'NEVER' "
        "order by ordinal_position",
        (table,),
    ).fetchall()
    return [name for (name,) in rows]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", required=True, help="local Postgres URL (already migrated)")
    args = parser.parse_args()

    source_url = dotenv_values(ROOT / ".env").get("DATABASE_URL")
    if not source_url:
        print("DATABASE_URL is not set in the root .env", file=sys.stderr)
        return 2
    target_url = _plain(args.target)
    if not _is_local(target_url):
        print("Refusing: the target must be a database on this machine.", file=sys.stderr)
        return 2

    started = time.perf_counter()
    manifest: dict = {"taken_at": datetime.now(UTC).isoformat(timespec="seconds"), "tables": {}}
    with psycopg.connect(_plain(source_url)) as src, psycopg.connect(target_url) as dst:
        src.execute("set transaction isolation level repeatable read, read only")
        head = _head(src)
        if head != _head(dst):
            print(f"Refusing: source head {head} != target head {_head(dst)}.", file=sys.stderr)
            return 2
        manifest["alembic_head"] = head
        dst.execute("set session_replication_role = replica")  # FKs off while loading
        tables = _tables(src)
        # Empty everything once, up front: truncating table by table with CASCADE would wipe
        # child tables that were already copied.
        dst.execute("truncate table " + ", ".join(f'"{t}"' for t in tables))

        for table in tables:
            target_cols = set(_columns(dst, table))
            cols = [c for c in _columns(src, table) if c in target_cols]
            if missing := target_cols - set(cols):
                print(f"  note: {table} has target-only columns {sorted(missing)}")
            col_sql = ", ".join(f'"{c}"' for c in cols)
            digest = hashlib.sha256()
            rows = 0
            t0 = time.perf_counter()
            with src.cursor().copy(f'copy (select {col_sql} from "{table}") to stdout') as out, \
                    dst.cursor().copy(f'copy "{table}" ({col_sql}) from stdin') as inp:
                for block in out:
                    digest.update(block)
                    rows += bytes(block).count(b"\n")
                    inp.write(block)
            manifest["tables"][table] = {"rows": rows, "sha256": digest.hexdigest()}
            print(f"  {table:40s} {rows:>9,d} rows  {time.perf_counter() - t0:6.1f} s")

        # Serial ids continue after the copied rows.
        for seq, table, col in dst.execute(
            "select s.relname, t.relname, a.attname from pg_class s "
            "join pg_depend d on d.objid = s.oid and d.deptype in ('a', 'i') "
            "join pg_class t on t.oid = d.refobjid "
            "join pg_attribute a on a.attrelid = t.oid and a.attnum = d.refobjsubid "
            "where s.relkind = 'S'"
        ).fetchall():
            dst.execute(
                f'select setval(\'"{seq}"\', coalesce((select max("{col}") from "{table}"), 0) + 1, false)'
            )
        dst.execute("set session_replication_role = origin")
        dst.commit()
        dst.execute("analyze")

    manifest["seconds"] = round(time.perf_counter() - started, 1)
    manifest["sha256"] = hashlib.sha256(
        json.dumps(manifest["tables"], sort_keys=True).encode()
    ).hexdigest()
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    total = sum(t["rows"] for t in manifest["tables"].values())
    print(f"done: {len(manifest['tables'])} tables, {total:,d} rows, {manifest['seconds']} s")
    print(f"manifest: {MANIFEST.relative_to(ROOT)} (sha256 {manifest['sha256'][:12]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
