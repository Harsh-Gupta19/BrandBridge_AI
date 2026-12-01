"""E8 evidence and gate: the cold cost of the E03 recovery suggestions (GET /campaigns/{id}/exclusions
computes them once per stored run) and whether PERF_EXCL_ONCE changes them.

For every fixture campaign: the live cache is cleared, DiscoveryService.recovery_suggestions runs
once, and the probe records wall ms, SQL statements, score_campaign calls and a cProfile. Runs
against the local snapshot only (read-only session, never Supabase). ``--db-delay-ms`` adds the
test bed's per-statement delay (PERF_DB_DELAY_MS) so the numbers match the load runs.

    cd backend && DATABASE_URL=postgresql+psycopg:///bb_t8?host=/tmp \
        .venv/bin/python ../hpc/t8/scripts/probe_exclusions.py --excl-once false \
        --out ../hpc/t8/reports/E8/probe_before.json
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
import pstats
import statistics
import sys
import time
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

if "supabase" in os.environ.get("DATABASE_URL", "") or not os.environ.get("DATABASE_URL"):
    sys.exit("Set DATABASE_URL to the local snapshot (postgresql+psycopg:///bb_t8?host=/tmp).")

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.services import discovery as discovery_mod  # noqa: E402
from app.services import pair_scoring  # noqa: E402
from app.services.discovery import DiscoveryService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--excl-once", choices=["true", "false"], required=True)
    parser.add_argument("--db-delay-ms", type=float, default=30.0)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if hasattr(settings, "perf_excl_once"):
        settings.perf_excl_once = args.excl_once == "true"
    elif args.excl_once == "true":
        sys.exit("This backend has no PERF_EXCL_ONCE setting.")
    fixtures = json.loads((ROOT / "hpc/t8/fixtures.json").read_text())
    campaigns = [UUID(c) for c in sorted({c for b in fixtures["brands"] for c in b["campaigns"]})]

    engine = create_engine(os.environ["DATABASE_URL"])

    @event.listens_for(engine, "connect")
    def read_only(dbapi, _record):  # noqa: ANN001
        with dbapi.cursor() as cur:
            cur.execute("SET default_transaction_read_only = on")
        dbapi.commit()

    statements = [0]

    @event.listens_for(engine, "before_cursor_execute")
    def count(*_a):  # noqa: ANN002
        statements[0] += 1
        if args.db_delay_ms:
            time.sleep(args.db_delay_ms / 1000)

    calls = [0]
    original = pair_scoring.PairScoringService.score_campaign

    def counted(self, *a, **k):  # noqa: ANN001, ANN002, ANN003
        calls[0] += 1
        return original(self, *a, **k)

    pair_scoring.PairScoringService.score_campaign = counted

    profile = cProfile.Profile()
    per_campaign, answers = {}, {}
    for repeat in range(args.repeats):
        for cid in campaigns:
            discovery_mod.clear_live_cache()
            with Session(engine) as db:
                statements[0] = calls[0] = 0
                t = time.perf_counter()
                if repeat == 0:
                    profile.enable()
                out = DiscoveryService(db).recovery_suggestions(cid)
                if repeat == 0:
                    profile.disable()
                ms = (time.perf_counter() - t) * 1000
            row = per_campaign.setdefault(str(cid), {"ms": [], "statements": statements[0],
                                                "score_campaign_calls": calls[0]})
            row["ms"].append(round(ms, 1))
            answers[str(cid)] = [s.model_dump(mode="json") for s in out]

    medians = [statistics.median(r["ms"]) for r in per_campaign.values()]
    stream = io.StringIO()
    pstats.Stats(profile, stream=stream).sort_stats("cumulative").print_stats(25)
    report = {
        "excl_once": args.excl_once == "true",
        "db_delay_ms": args.db_delay_ms,
        "campaigns": len(campaigns),
        "repeats": args.repeats,
        "with_suggestions": sum(1 for a in answers.values() if a),
        "ms_median": round(statistics.median(medians), 1),
        "ms_p95_over_campaigns": round(sorted(medians)[int(0.95 * (len(medians) - 1))], 1),
        "ms_max": round(max(medians), 1),
        "ms_total_median": round(sum(medians), 1),
        "statements_mean": round(statistics.mean(r["statements"]
                                                 for r in per_campaign.values()), 1),
        "score_campaign_calls_total": sum(r["score_campaign_calls"]
                                          for r in per_campaign.values()),
        "per_campaign": per_campaign,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2))
    args.out.with_suffix(".suggestions.json").write_text(
        json.dumps(answers, indent=1, sort_keys=True, default=str))
    args.out.with_suffix(".profile.txt").write_text(stream.getvalue())
    print(json.dumps({k: v for k, v in report.items() if k != "per_campaign"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
