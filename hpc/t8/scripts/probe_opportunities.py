"""E5 evidence: where the SQL of GET /creators/me/opportunities (MATCHING_V2 on) comes from.
Runs DiscoveryService.opportunities_for_user for fixture creators against the local snapshot only
(read-only session, never Supabase) and groups every statement by its normalised text.

    cd backend && DATABASE_URL=postgresql+psycopg:///bb_t8?host=/tmp \
        .venv/bin/python ../hpc/t8/scripts/probe_opportunities.py --creators 20 \
        --out ../hpc/t8/reports/E5/probe_before.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if "supabase" in os.environ.get("DATABASE_URL", "") or not os.environ.get("DATABASE_URL"):
    sys.exit("Set DATABASE_URL to the local snapshot (postgresql+psycopg:///bb_t8?host=/tmp).")

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.user import User  # noqa: E402
from app.services import discovery as discovery_mod  # noqa: E402
from app.services.discovery import DiscoveryService  # noqa: E402


def shape(sql: str) -> str:
    """The statement with its parameter lists collapsed, so the same query groups together."""
    s = re.sub(r"\s+", " ", sql).strip()
    s = re.sub(r"\(__\[POSTCOMPILE_[^\]]+\]\)", "(...)", s)
    s = re.sub(r"%\(\w+\)s", "?", s)
    return s[:160]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--creators", type=int, default=20)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    fixtures = json.loads((ROOT / "hpc/t8/fixtures.json").read_text())
    users = [c["user_id"] for c in fixtures["creators"][: args.creators]]

    engine = create_engine(os.environ["DATABASE_URL"])

    @event.listens_for(engine, "connect")
    def read_only(dbapi, _record):  # noqa: ANN001
        with dbapi.cursor() as cur:
            cur.execute("SET default_transaction_read_only = on")
        dbapi.commit()

    seen: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def count(_conn, _cur, statement, *_rest):  # noqa: ANN001
        seen.append(shape(statement))

    per_request, times, shapes, results = [], [], Counter(), {}
    for cold in (True, False):  # cold: live cache empty (first request); warm: as in the load
        for uid in users:
            if cold:
                discovery_mod.clear_live_cache()
            with Session(engine) as db:
                user = db.get(User, uid)
                seen.clear()
                t = time.perf_counter()
                try:
                    out = DiscoveryService(db).opportunities_for_user(user)
                    results[uid] = out.model_dump(mode="json")
                except Exception as exc:  # noqa: BLE001 - a 404 creator is part of the load
                    results[uid] = {"error": type(exc).__name__}
                times.append(((time.perf_counter() - t) * 1000, cold))
                per_request.append((len(seen), cold))
                if not cold:
                    shapes.update(seen)
    warm = [n for n, c in per_request if not c]
    cold_n = [n for n, c in per_request if c]
    report = {
        "creators": len(users),
        "statements_cold": {"mean": statistics.mean(cold_n), "max": max(cold_n)},
        "statements_warm": {"mean": statistics.mean(warm), "max": max(warm)},
        "ms_warm_median": statistics.median(t for t, c in times if not c),
        "ms_cold_median": statistics.median(t for t, c in times if c),
        "top_statements_warm": [{"count_per_request": round(n / len(users), 2), "sql": s}
                                for s, n in shapes.most_common(15)],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2))
    (args.out.with_suffix(".responses.json")).write_text(
        json.dumps(results, indent=1, sort_keys=True, default=str))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
