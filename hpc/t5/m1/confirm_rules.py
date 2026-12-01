"""Confirm path (one campaign per request): the rules stage per-pair vs a per-request creator
table + array rules, with T5_KEYWORD_ONCE on as in the confirm request.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/m1/confirm_rules.py [--repeats 3]

For each of the 10 pinned campaigns (smallest sha256), the facts are loaded as a request loads
them (no run cache; not timed); then, per repeat, timed: (a) eligibility_v4.evaluate_all per
pair; (b) creator_table.build from the request's facts + creator_table.evaluate_all. Both
results are compared (equal pairs required). Writes reports/data/confirm_rules.json.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

T5 = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(T5 / "checks"), str(T5)]
import instrument  # noqa: E402,F401  (repo root and backend/ on the path)
from common import app_db, frozen_date, load_pin, subset  # noqa: E402

DATA = T5 / "reports" / "data"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repeats", type=int, default=3)
    a = p.parse_args()
    pin = load_pin()
    with app_db(read_only=True), frozen_date(pin["as_of_date"]):
        from app.core.config import settings
        from app.database.session import SessionLocal
        from app.services import creator_table
        from app.services import eligibility_v4 as v4
        from app.services.pair_scoring import PairScoringService

        settings.t5_keyword_once = True
        db = SessionLocal()
        service = PairScoringService(db)
        today = date.fromisoformat(pin["as_of_date"])
        config, sha = service.config.eligibility, service.config.files["eligibility"].sha256
        rows = []
        for cid in subset(pin, 10):
            campaign = service._eligibility.campaign_facts([UUID(cid)], today=today)[UUID(cid)]
            creators = service._eligibility.creator_facts([campaign])
            per_pair, arrays, builds = [], [], []
            for _ in range(a.repeats):
                campaign.__dict__.pop("_t5_keyword_hits", None)
                t0 = time.perf_counter()
                plain = v4.evaluate_all(creators, campaign, config, sha)
                per_pair.append(time.perf_counter() - t0)
                campaign.__dict__.pop("_t5_keyword_hits", None)
                t0 = time.perf_counter()
                table = creator_table.build(SimpleNamespace(creators=tuple(creators)))
                t1 = time.perf_counter()
                vec = creator_table.evaluate_all(table, creators, campaign, config, sha)
                arrays.append(time.perf_counter() - t0)
                builds.append(t1 - t0)
                assert vec.pairs == plain.pairs
            rows.append({"campaign": cid[:8], "creators": len(creators),
                         "per_pair_s": statistics.median(per_pair),
                         "table_plus_arrays_s": statistics.median(arrays),
                         "table_build_s": statistics.median(builds)})
            print(rows[-1], flush=True)
        db.close()
    pp = [r["per_pair_s"] for r in rows]
    ar = [r["table_plus_arrays_s"] for r in rows]
    out = {"repeats": a.repeats, "campaigns": rows,
           "per_pair_p50_s": statistics.median(pp), "table_plus_arrays_p50_s": statistics.median(ar),
           "arrays_faster_campaigns": sum(1 for x, y in zip(pp, ar, strict=True) if y < x),
           "speedup_p50": statistics.median(pp) / statistics.median(ar),
           "hardware": "Intel i5-6300U, 2 physical cores / 4 logical threads, Windows 10"}
    (DATA / "confirm_rules.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "campaigns"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
