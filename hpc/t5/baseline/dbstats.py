"""Snapshot the match tables of one database: rows, pg_total_relation_size, and the WAL position.

    python hpc/t5/baseline/dbstats.py snap --db bb_t5_base_apply --out before.json
    python hpc/t5/baseline/dbstats.py diff before.json after.json --label b_apply

Tables: every public table named match_* plus creator_opportunities* (the rows generate-all
writes). WAL: pg_current_wal_lsn() (cluster-wide; the container is otherwise idle during the
baseline). Counts only, no row content. diff writes hpc/t5/reports/data/<label>_db.json.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "reports" / "data"
CONTAINER = "bb-t5-throwaway"


def psql(db: str, sql: str) -> str:
    r = subprocess.run(["docker", "exec", CONTAINER, "psql", "-U", "postgres", "-At", "-d", db,
                        "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True,
                       encoding="utf-8", timeout=300)
    if r.returncode != 0:
        raise SystemExit("dbstats: " + r.stderr.strip()[-300:])
    return r.stdout.strip()


def snap(db: str) -> dict:
    tables = psql(db, "SELECT string_agg(tablename, ',' ORDER BY tablename) FROM pg_tables "
                      "WHERE schemaname='public' AND (tablename LIKE 'match\\_%' OR "
                      "tablename LIKE 'creator\\_opportunit%')").split(",")
    out = {"db": db, "wal_lsn": psql(db, "SELECT pg_current_wal_lsn()"), "tables": {}}
    for t in [t for t in tables if t]:
        rows, size = psql(db, f"SELECT count(*), pg_total_relation_size('public.{t}') "
                              f"FROM public.{t}").split("|")
        out["tables"][t] = {"rows": int(rows), "bytes": int(size)}
    return out


def diff(before: dict, after: dict, label: str) -> dict:
    wal = int(psql(after["db"], f"SELECT pg_wal_lsn_diff('{after['wal_lsn']}', "
                                f"'{before['wal_lsn']}')"))
    tables = {}
    for t, a in after["tables"].items():
        b = before["tables"].get(t, {"rows": 0, "bytes": 0})
        tables[t] = {"rows_before": b["rows"], "rows_after": a["rows"],
                     "rows_delta": a["rows"] - b["rows"],
                     "mb_before": round(b["bytes"] / 2**20, 2),
                     "mb_after": round(a["bytes"] / 2**20, 2),
                     "mb_delta": round((a["bytes"] - b["bytes"]) / 2**20, 2)}
    out = {"label": label, "db": after["db"], "wal_mb": round(wal / 2**20, 2),
           "tables": tables,
           "total_mb_after": round(sum(a["bytes"] for a in after["tables"].values()) / 2**20, 2)}
    (DATA / f"{label}_db.json").write_text(json.dumps(out, indent=1) + "\n",
                                                    encoding="utf-8")
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["snap", "diff"])
    p.add_argument("paths", nargs="*", type=Path)
    p.add_argument("--db")
    p.add_argument("--out", type=Path)
    p.add_argument("--label")
    a = p.parse_args()
    if a.cmd == "snap":
        a.out.write_text(json.dumps(snap(a.db), indent=1), encoding="utf-8")
        return 0
    before, after = (json.loads(x.read_text(encoding="utf-8")) for x in a.paths)
    print(json.dumps(diff(before, after, a.label)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
