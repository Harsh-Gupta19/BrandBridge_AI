"""Batch generation for Matching v3.1, run when MATCHING_V2_ENABLED is turned on.

    cd backend
    python -m scripts.discovery generate-all                       # dry run: counts only
    python -m scripts.discovery generate-all --campaign <id> ...   # only these live campaigns
    python -m scripts.discovery generate-all --apply               # write (typed confirmation)

For every live campaign (published, discoverable brand and campaign, confirmed requirements, not
ended) it scores each pair once and writes both directions through replace_scores: the campaign's
ranking (BRAND_TO_CREATOR) and the creators' Opportunities rows on it (CREATOR_TO_BRAND), one
campaign per transaction, all with one run_id. The creator-side ranks are set at the end.

--apply needs an interactive terminal and the typed confirmation, and refuses the LOCAL COPY
(127.0.0.1:55440/brandbridge), which stays equal to Supabase: use a throwaway copy, or, after the
final merge, Supabase (a person runs it). Uses DATABASE_URL; it is never printed.
"""

from __future__ import annotations

import argparse
import json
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


def _confirm(deps: Deps, report: dict) -> bool:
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
    if args.apply and not _confirm(deps, report):
        return report
    today = datetime.now(UTC).date()
    run_id = str(uuid4())
    report["run_id"] = run_id
    started = time.monotonic()
    totals = {"candidates": 0, "eligible": 0, "review": 0, "excluded": 0, "scores": 0,
              "evidence": 0, "exclusions": 0}
    campaigns, skipped = [], []
    with deps.session() as session:
        live = [c.id for c in CampaignRepository(session).list_opportunity_candidates(today)]
        wanted = [UUID(c) for c in args.campaign] if args.campaign else live
        not_live = [str(c) for c in wanted if c not in set(live)]
        service = DiscoveryService(session)
        for campaign_id in wanted:
            if str(campaign_id) in not_live:
                continue
            t = time.monotonic()
            try:
                counts = service.generate_both(campaign_id, run_id=run_id, today=today,
                                               dry_run=not args.apply)
            except DiscoveryRejected as exc:
                skipped.append({"campaign": str(campaign_id), "reason": str(exc)})
                continue
            for key in totals:
                totals[key] += counts[key]
            campaigns.append({"campaign": str(campaign_id), **counts,
                              "seconds": round(time.monotonic() - t, 2)})
        if args.apply and campaigns:
            report["creator_rows_ranked"] = service.rerank_creators(
                [UUID(c["campaign"]) for c in campaigns])
        report["applied"] = bool(args.apply)
    report.update({
        "live_campaigns": len(live), "campaigns": len(campaigns), "not_live": not_live,
        "skipped": skipped, "totals": totals,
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
    g.add_argument("--verbose", action="store_true", help="counts per campaign")
    return p


COMMANDS = {"generate-all": generate_all}


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args, deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


def exit_code(result: dict[str, Any]) -> int:
    return 1 if result.get("refused") else 0


if __name__ == "__main__":
    sys.exit(exit_code(main()))
