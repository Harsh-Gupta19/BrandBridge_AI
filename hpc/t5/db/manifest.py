"""Data manifest of a T5 database: row count and max id of every table the models define.

    DATABASE_URL=... backend/.venv/Scripts/python hpc/t5/db/manifest.py [--out FILE]

The table list comes from app.models (Base.metadata), not from the database, so a table the
models know but the database lacks shows up as "missing". Max id: max(id::text) because most ids
are UUIDs (Postgres has no max(uuid)); tables without an id column report null. The manifest SHA
is sha256 over the canonical JSON of {table: [rows, max_id]}. Refuses unsafe databases
(guard.py). Prints host:port/db only, never the URL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from guard import assert_safe_db, describe  # noqa: E402  (after sys.path insert)


def collect(url: str) -> dict[str, dict]:
    import app.models  # noqa: F401  (registers every mapper)
    import sqlalchemy as sa
    from app.database.base import Base

    tables: dict[str, dict] = {}
    engine = sa.create_engine(url)
    with engine.connect() as conn:
        existing = set(sa.inspect(conn).get_table_names(schema="public"))
        for name in sorted(Base.metadata.tables):
            table = Base.metadata.tables[name]
            if name not in existing:
                tables[name] = {"rows": None, "max_id": None, "missing": True}
                continue
            has_id = "id" in table.c
            sql = (f'SELECT count(*), max(id::text) FROM "{name}"' if has_id
                   else f'SELECT count(*), NULL FROM "{name}"')
            rows, max_id = conn.execute(sa.text(sql)).one()
            tables[name] = {"rows": int(rows), "max_id": max_id}
        head = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalars().all()
    engine.dispose()
    # Reconciliation: tables the database has but the models do not (alembic_version is
    # expected here); listed, not hashed.
    db_only = sorted(existing - set(Base.metadata.tables))
    return {"model_tables": len(Base.metadata.tables),
            "missing_in_db": sorted(n for n, t in tables.items() if t.get("missing")),
            "db_only_tables": db_only, "tables": tables, "alembic_version": sorted(head)}


def manifest_sha(tables: dict[str, dict]) -> str:
    canonical = {n: [t["rows"], t["max_id"]] for n, t in sorted(tables.items())}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"))
                          .encode()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, help="full manifest JSON (with max ids): keep outside the repo")
    p.add_argument("--public-out", type=Path,
                   help="counts-only manifest JSON (no max ids, no row values): safe to commit")
    p.add_argument("--source", required=True, help='data source label, e.g. "freeze_v2 (2026-11-16)"')
    p.add_argument("--source-sha", help="sha256 of the source dump")
    args = p.parse_args(argv)
    url = os.environ.get("DATABASE_URL")
    target = assert_safe_db(url)
    data = collect(url)
    result = {"target": describe(target), "source": args.source,
              "source_sha256": args.source_sha, **data,
              "manifest_sha256": manifest_sha(data["tables"])}
    public = {**result, "tables": {n: {"rows": t["rows"]} for n, t in data["tables"].items()},
              "note": "row counts only; manifest_sha256 also covers max(id::text), kept outside "
                      "the repo"}
    for path, payload in ((args.out, result), (args.public_out, public)):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(public, indent=2))  # never prints max ids
    return 0


if __name__ == "__main__":
    sys.exit(main())
