"""Batch generation for Matching v3.1, run when MATCHING_V2_ENABLED is turned on.

    cd backend
    python -m scripts.discovery generate-all                       # dry run: counts only
    python -m scripts.discovery generate-all --campaign <id> ...   # only these live campaigns
    python -m scripts.discovery generate-all --apply               # write (typed confirmation)

    python -m scripts.discovery generate-all --apply --yes-local   # throwaway local copy only
    python -m scripts.discovery generate-all --apply --yes-scheduled   # the nightly job only

--yes-scheduled replaces the typed confirmation ONLY when MATCHING_SCHEDULED_RUN=true is in the
process environment (only the nightly Container Apps Job has it); without it the command refuses.
It prints one JSON summary line (run_id, campaigns, rows written / removed, duration, failures)
and exits non-zero if the run was refused or any campaign failed. A campaign that fails is rolled
back and reported; the others still run.

For every live campaign (published, discoverable brand and campaign, confirmed requirements, not
ended) it scores each pair once and stores (0020_match_storage_slim): per campaign its top
MATCHING_STORE_PER_CAMPAIGN (200) ELIGIBLE creators and a summary row (BRAND_TO_CREATOR), one
campaign per transaction; then per creator her top MATCHING_STORE_PER_CREATOR (3) campaigns
(CREATOR_TO_BRAND, ranked 1..N), all with one run_id. Other pairs are scored live on request.

--apply needs an interactive terminal and the typed confirmation, and refuses the LOCAL COPY
(127.0.0.1:55440/brandbridge), which stays equal to Supabase: use a throwaway copy, or, after the
final merge, Supabase (a person runs it). --yes-local replaces the typed confirmation only when
the database host is 127.0.0.1 or localhost (refused for any other host). Uses DATABASE_URL; it
is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import app.models  # noqa: F401  (registers every mapper)
from scripts.content_intelligence import connection_session

LOCAL_COPY = ("127.0.0.1", 55440, "/brandbridge")
PHRASE = "write matches"


def database_target() -> tuple[str | None, int | None, str]:
    """(host, port, /database) of DATABASE_URL, without the credentials."""
    from app.core.config import get_settings

    parts = urlsplit(get_settings().database_url.replace("postgresql+psycopg://",
                                                         "postgresql://", 1))
    return parts.hostname, parts.port, parts.path


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print
    target: Callable[[], tuple] = database_target


LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
SCHEDULED_ENV = "MATCHING_SCHEDULED_RUN"


def scheduled_allowed() -> bool:
    """The nightly job's own switch: set only in that job's environment."""
    return os.environ.get(SCHEDULED_ENV, "").strip().lower() == "true"


def _confirm(deps: Deps, report: dict, *, yes_local: bool = False,
             yes_scheduled: bool = False) -> bool:
    if yes_scheduled:
        if yes_local or not scheduled_allowed():
            report["refused"] = (f"--yes-scheduled needs {SCHEDULED_ENV}=true in the environment "
                                 "(only the nightly job has it) and cannot be combined with "
                                 "--yes-local")
            return False
        return True
    if yes_local:
        host = deps.target()[0]
        if (host or "").lower() not in LOCAL_HOSTS:
            report["refused"] = ("--yes-local is accepted only for a database on 127.0.0.1 or "
                                 "localhost; type the confirmation instead")
            return False
        return True
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{PHRASE}' to continue: ").strip() != PHRASE:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def generate_all(args, deps: Deps) -> dict[str, Any]:
    from app.repositories.campaign_repo import CampaignRepository
    from app.services.discovery import DiscoveryRejected, DiscoveryService

    host, port, path = deps.target()
    report: dict[str, Any] = {"target": f"{host}:{port}{path}", "applied": False,
                              "dry_run": not args.apply}
    if args.apply and (host, port, path) == LOCAL_COPY:
        report["refused"] = ("--apply refuses the LOCAL COPY (it stays equal to Supabase); "
                             "use a throwaway copy")
        return report
    yes_local = getattr(args, "yes_local", False)
    yes_scheduled = getattr(args, "yes_scheduled", False)
    if (yes_local or yes_scheduled) and not args.apply:
        report["refused"] = "--yes-local and --yes-scheduled only go with --apply"
        return report
    if args.apply and not _confirm(deps, report, yes_local=yes_local,
                                   yes_scheduled=yes_scheduled):
        return report
    today = datetime.now(UTC).date()
    run_id = str(uuid4())
    report["run_id"] = run_id
    started = time.monotonic()
    totals = {"candidates": 0, "eligible": 0, "review": 0, "excluded": 0, "scores": 0,
              "evidence": 0, "exclusions": 0}
    campaigns, skipped, failed = [], [], []
    with deps.session() as session:
        live = [c.id for c in CampaignRepository(session).list_opportunity_candidates(today)]
        wanted = [UUID(c) for c in args.campaign] if args.campaign else live
        not_live = [str(c) for c in wanted if c not in set(live)]
        service = DiscoveryService(session)
        from app.core.config import get_settings

        if get_settings().t5_facts_once:  # one run: campaign-independent creator facts once
            service.use_run_facts_cache()
        if get_settings().t5_inputs_once:  # one run: vectors, content signals, pools once
            service.use_run_inputs_cache()
        tops = service.new_creator_tops()
        workers = int(get_settings().t5_workers or 1)
        if workers > 1 and not (get_settings().t5_facts_once and get_settings().t5_inputs_once):
            report["parallel_refused"] = "T5_WORKERS needs T5_FACTS_ONCE and T5_INPUTS_ONCE"
            workers = 1
        if workers > 1:  # T5_WORKERS: scored in worker processes, written here (one writer)
            from app.services.parallel_discovery import generate_parallel, load_order_hint

            out = generate_parallel(
                service, [c for c in wanted if str(c) not in not_live], run_id=run_id,
                today=today, dry_run=not args.apply, tops=tops, workers=workers,
                fetch=get_settings().t5_worker_fetch,
                order_hint=load_order_hint(get_settings().t5_order_hint))
            campaigns, skipped, tops = out["campaigns"], out["skipped"], out["tops"]
            for c in campaigns:
                for key in totals:
                    totals[key] += c[key]
            report["parallel"] = out["stats"]
            wanted = []  # done
        for campaign_id in wanted:
            if str(campaign_id) in not_live:
                continue
            t = time.monotonic()
            try:
                counts = service.generate_both(campaign_id, run_id=run_id, today=today,
                                               dry_run=not args.apply, tops=tops)
            except DiscoveryRejected as exc:
                skipped.append({"campaign": str(campaign_id), "reason": str(exc)})
                continue
            except Exception as exc:  # one campaign must not stop the others (nightly run)
                session.rollback()
                failed.append({"campaign": str(campaign_id), "error": type(exc).__name__})
                continue
            for key in totals:
                totals[key] += counts[key]
            campaigns.append({"campaign": str(campaign_id), **counts,
                              "seconds": round(time.monotonic() - t, 2)})
        if campaigns:
            # Each creator's top campaigns (CREATOR_TO_BRAND), after every campaign was scored.
            creators = service.write_creator_tops(
                tops, [UUID(c["campaign"]) for c in campaigns], run_id=run_id,
                dry_run=not args.apply, today=today)
            totals["creator_scores"] = creators["written"]
            totals["scores"] += creators["written"]
            totals["evidence"] += creators["evidence"]
            report["creator_rows"] = creators
        report["applied"] = bool(args.apply)
        from app.core.config import get_settings
        purged = service.purge_ended(days=get_settings().matching_keep_ended_days, today=today,
                                     dry_run=not args.apply)
        report["ended_purged"] = purged
    report.update({
        "live_campaigns": len(live), "campaigns": len(campaigns), "not_live": not_live,
        "skipped": skipped, "failed": failed, "totals": totals,
        "would_write" if not args.apply else "written": {
            k: totals[k] for k in ("scores", "evidence", "exclusions")},
        "seconds": round(time.monotonic() - started, 1),
        "slowest": sorted(campaigns, key=lambda c: -c["seconds"])[:3],
    })
    if args.verbose:
        report["per_campaign"] = campaigns
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m scripts.discovery")
    sub = p.add_subparsers(dest="command", required=True)
    g = sub.add_parser("generate-all", help="score every live campaign, both directions")
    g.add_argument("--campaign", action="append", default=[], metavar="ID",
                   help="only these live campaigns (repeatable)")
    g.add_argument("--apply", action="store_true", help="write (typed confirmation)")
    g.add_argument("--yes-local", action="store_true",
                   help="with --apply: skip the typed confirmation, accepted only when the "
                        "database host is 127.0.0.1 or localhost (a throwaway local copy)")
    g.add_argument("--yes-scheduled", action="store_true",
                   help="with --apply: skip the typed confirmation, accepted only when "
                        f"{SCHEDULED_ENV}=true is set (the nightly job)")
    g.add_argument("--verbose", action="store_true", help="counts per campaign")
    return p


COMMANDS = {"generate-all": generate_all}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    if getattr(args, "yes_scheduled", False):
        deps.out(json.dumps(summary(result), default=str))
    else:
        deps.out(json.dumps(result, indent=2, default=str))
    return result


def summary(result: dict[str, Any]) -> dict[str, Any]:
    """The nightly job's one-line log: what ran, what was written and removed, what failed."""
    creators = result.get("creator_rows") or {}
    purged = result.get("ended_purged") or {}
    return {
        "run_id": result.get("run_id"), "applied": result.get("applied"),
        "refused": result.get("refused"), "live_campaigns": result.get("live_campaigns"),
        "campaigns": result.get("campaigns"),
        "rows_written": (result.get("written") or {}).get("scores"),
        "rows_removed": (creators.get("not_live_dropped", 0) + creators.get("dropped", 0)
                         + purged.get("scores", 0)) if result.get("applied") else None,
        "ended_purged": purged, "skipped": len(result.get("skipped") or []),
        "failed": result.get("failed") or [], "seconds": result.get("seconds"),
    }


def exit_code(result: dict[str, Any]) -> int:
    return 1 if result.get("refused") or result.get("failed") else 0


if __name__ == "__main__":
    sys.exit(exit_code(main()))
