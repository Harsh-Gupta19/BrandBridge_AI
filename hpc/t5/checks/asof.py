"""P3.0: run scripts.discovery generate-all on the pinned workload at the pin's as_of date.

    cd backend
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/asof.py run [--campaigns N]
        [--date YYYY-MM-DD] [--apply] [--out FILE]
    DATABASE_URL=<throwaway> .venv/Scripts/python ../hpc/t5/checks/asof.py probe --date D ...

run    generate-all --campaign <pinned IDs> (a dry run unless --apply) with the clock frozen at the
       pin's as_of_date (or --date); prints the counts and live/not_live, never rows.
probe  only what generate-all evaluates first: its `today` (datetime.now(UTC).date(), as in
       scripts/discovery.py:97) and list_opportunity_candidates(today), for each --date.

Dry runs use a read-only connection (default_transaction_read_only=on). --apply is refused unless
the target is a throwaway on 127.0.0.1/localhost (guard.py), and the script's own --yes-local check.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture import run_generate_all, safe_report
from common import REPO, app_db, frozen_date, load_pin, sha256_text, subset


def probe(dates: list[str], pin: dict) -> list[dict]:
    import app.models  # noqa: F401
    from app.repositories.campaign_repo import CampaignRepository
    from scripts.content_intelligence import connection_session

    pinned = set(pin["campaign_ids"])
    out = []
    for day in dates:
        with frozen_date(day):
            today = datetime.now(UTC).date()  # the expression scripts/discovery.py:97 uses
            with connection_session() as session:
                live = {str(c.id) for c in
                        CampaignRepository(session).list_opportunity_candidates(today)}
        out.append({"frozen_date": day, "script_today": today.isoformat(), "live": len(live),
                    "pinned_live": len(pinned & live), "pinned_not_live": len(pinned - live),
                    "live_set_equals_pin": sha256_text("\n".join(sorted(live)))
                    == pin["campaign_ids_sha256"]})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["run", "probe"])
    p.add_argument("--pin", type=Path, default=None)
    p.add_argument("--date", action="append", default=[], help="frozen date (default: pin)")
    p.add_argument("--campaigns", type=int, default=0, help="first N by sha256 (0 = all)")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    pin = load_pin(args.pin) if args.pin else load_pin()
    dates = args.date or [pin["as_of_date"]]
    with app_db(read_only=not args.apply) as target:
        if args.command == "probe":
            result: dict = {"target": target, "pin_as_of_date": pin["as_of_date"],
                            "real_today_utc": datetime.now(UTC).date().isoformat(),
                            "probe": probe(dates, pin)}
        else:
            ids = subset(pin, args.campaigns) if args.campaigns else list(pin["campaign_ids"])
            report, _ = run_generate_all(ids, dates[0], apply=args.apply, keep=False)
            result = {"frozen_date": dates[0], "requested": len(ids), **safe_report(report)}
            result["not_live"] = len(result["not_live"] or [])
    text = json.dumps(result, indent=2, default=str)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out.resolve().relative_to(REPO)}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
