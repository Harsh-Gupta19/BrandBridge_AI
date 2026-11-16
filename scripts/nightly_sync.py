"""The nightly sync (step 18): refresh vectors, clusters and stored scores; optionally posts.

    python scripts/nightly_sync.py                                  # the default steps, once
    python scripts/nightly_sync.py --steps clusters,scores --limit 20
    python scripts/nightly_sync.py --posts --feeds                  # also re-read platforms, rebuild feeds
    python scripts/nightly_sync.py --loop --at 02:30                # run every night at 02:30 (container clock)

Uses DATABASE_URL. Needs the encoder: run it from the ML image, e.g. the `nightly` service in
docker-compose.yml (`docker compose --profile jobs up -d nightly`). Every step writes one
ai_execution_logs row (workflow NIGHTLY_SYNC) so the morning check is one query.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: E402, F401
from app.database.session import SessionLocal  # noqa: E402
from app.services.nightly import DEFAULT_STEPS, NightlyJob  # noqa: E402

logger = logging.getLogger("nightly")


def seconds_until(at: str) -> float:
    hour, minute = (int(x) for x in at.split(":"))
    now = datetime.now(UTC)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def run_once(steps: list[str], limit: int | None) -> dict:
    with SessionLocal() as db:
        return NightlyJob(db, limit=limit).run(steps)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--steps", default=",".join(DEFAULT_STEPS))
    parser.add_argument("--posts", action="store_true", help="also re-read the platforms")
    parser.add_argument("--feeds", action="store_true", help="also rebuild every creator feed")
    parser.add_argument("--limit", type=int, default=None, help="cap per step (smoke tests)")
    parser.add_argument("--loop", action="store_true", help="run every night instead of once")
    parser.add_argument("--at", default="02:30", help="HH:MM (UTC) for --loop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    if args.posts and "posts" not in steps:
        steps.insert(0, "posts")
    if args.feeds and "feeds" not in steps:
        steps.append("feeds")
    while True:
        if args.loop:
            wait = seconds_until(args.at)
            logger.info("next run at %s UTC (in %.0f min)", args.at, wait / 60)
            time.sleep(wait)
        summary = run_once(steps, args.limit)
        print(json.dumps(summary, indent=2))
        if not args.loop:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
