"""pg_stat_statements for the baseline: reset before an item, dump the top statements after it.

    python hpc/t5/baseline/pgss.py reset
    python hpc/t5/baseline/pgss.py dump --label a_dry_r1 [--db-like bb_t5_%]

Stats are cluster-wide in the bb-t5-throwaway container; the extension lives in its ``postgres``
database (not in the template). The dump keeps the statements run against databases matching
--db-like: calls, total / mean ms, rows, and the normalized query text (constants are $n, so no
data values), cut to 300 characters. Writes hpc/t5/reports/data/<label>_pgss.json.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "reports" / "data"
CONTAINER = "bb-t5-throwaway"


def psql(sql: str) -> str:
    r = subprocess.run(["docker", "exec", CONTAINER, "psql", "-U", "postgres", "-At", "-d",
                        "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    if r.returncode != 0:
        raise SystemExit("pg_stat_statements: " + r.stderr.strip()[-300:])
    return r.stdout.strip()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["reset", "dump"])
    p.add_argument("--label")
    p.add_argument("--db-like", default="bb_t5_%")
    p.add_argument("--top", type=int, default=25)
    a = p.parse_args()
    if a.cmd == "reset":
        psql("SELECT pg_stat_statements_reset()")
        print("pg_stat_statements reset")
        return 0
    like = a.db_like.replace("'", "")
    totals = json.loads(psql(
        "SELECT json_build_object('statements', count(*), 'calls', coalesce(sum(calls),0), "
        "'total_ms', round(coalesce(sum(total_exec_time),0)::numeric, 1), 'rows', "
        "coalesce(sum(rows),0)) FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid "
        f"WHERE d.datname LIKE '{like}'"))
    top = json.loads(psql(
        "SELECT coalesce(json_agg(t), '[]') FROM (SELECT d.datname AS db, s.calls, "
        "round(s.total_exec_time::numeric, 1) AS total_ms, "
        "round(s.mean_exec_time::numeric, 3) AS mean_ms, s.rows, "
        "left(regexp_replace(s.query, '\\s+', ' ', 'g'), 300) AS query "
        "FROM pg_stat_statements s JOIN pg_database d ON d.oid = s.dbid "
        f"WHERE d.datname LIKE '{like}' ORDER BY s.total_exec_time DESC LIMIT {int(a.top)}) t"))
    out = {"label": a.label, "db_like": like, "totals": totals, "top": top}
    (DATA / f"{a.label}_pgss.json").write_text(json.dumps(out, indent=1) + "\n",
                                                        encoding="utf-8")
    print(json.dumps(totals))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
