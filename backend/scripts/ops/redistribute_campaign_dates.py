"""Task D: move SEEDED published campaigns' dates into 20 Nov - 31 Dec 2026 (scheme B).

    cd backend
    python -m scripts.ops.redistribute_campaign_dates                        # dry run (default)
    python -m scripts.ops.redistribute_campaign_dates --apply --expect <fingerprint>
    python -m scripts.ops.redistribute_campaign_dates --first-start 2026-12-15 --last-start 2027-02-14 \
        --end-cap 2027-02-28                                           # another window (dry run)
    python -m scripts.ops.redistribute_campaign_dates --undo <undo.csv>

What changes, and why: app/services/campaign_date_redistribution.py. Creator availability is
not changed. Only seeded PUBLISHED campaigns without proposals or collaborations move.

- The dry run prints every campaign's before/after dates, the brief-date counts, the published
  campaigns running per week before and after, and the plan's FINGERPRINT.
- --apply needs --expect <the dry run's fingerprint>, an interactive terminal and the typed
  phrase "redistribute dates". In ONE transaction it locks the rows, recomputes the plan
  (refuses if it is not the reviewed one), writes the UNDO CSV (every old and new value) and
  updates. Nothing is written when anything differs.
- --first-start / --last-start / --end-cap (ISO dates, first <= last <= cap) choose the window;
  the defaults are the 29 Nov run (20 Nov, 17 Dec, 31 Dec 2026). The window is part of the
  fingerprint when it is not the default, so --apply must be given the same window as the dry
  run it names (another window is another plan and is refused).
- --undo <csv> restores the old values, only if every campaign still holds the values that file
  wrote (all or nothing); typed phrase "undo redistribute dates".
- --yes-local replaces the typed phrase for a database on 127.0.0.1 / localhost only (tests on a
  throwaway copy). The LOCAL COPY (127.0.0.1:55440/brandbridge) is refused for writes.

After an apply: rebuild the campaign search vectors (python -m scripts.search_index rebuild),
then regenerate matches (python -m scripts.discovery generate-all --apply).
Uses DATABASE_URL (never printed; only host:port/db).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import app.models  # noqa: F401  (registers every mapper)
from app.services.campaign_date_redistribution import END_CAP, FIRST_START, LAST_START, Window
from scripts.content_intelligence import connection_session
from scripts.discovery import LOCAL_COPY, LOCAL_HOSTS, database_target

PHRASE = "redistribute dates"
UNDO_PHRASE = "undo redistribute dates"
REPO_ROOT = Path(__file__).resolve().parents[3]
BACKUP_DIR = REPO_ROOT / ".local" / "backups" / "campaign_dates"
CSV_FIELDS = ("id", "old_starts_on", "old_ends_on", "new_starts_on", "new_ends_on",
              "old_brief", "new_brief", "old_raw_brief", "new_raw_brief")
REPORT_FROM = date(2026, 11, 16)  # weeks shown in the report (Mondays)
REPORT_WEEKS = 7

csv.field_size_limit(10_000_000)  # briefs are long


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print
    target: Callable[[], tuple] = database_target
    today: Callable[[], date] = lambda: datetime.now(UTC).date()
    now: Callable[[], datetime] = lambda: datetime.now(UTC)


def _confirm(deps: Deps, phrase: str, yes_local: bool) -> str | None:
    """None when confirmed, else why not."""
    if yes_local:
        if (deps.target()[0] or "").lower() not in LOCAL_HOSTS:
            return "--yes-local is accepted only for a database on 127.0.0.1 or localhost"
        return None
    if not deps.isatty():
        return "a write needs an interactive terminal for the typed confirmation"
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        return "confirmation did not match; nothing written"
    return None


def write_undo(path: Path, changes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="", encoding="utf-8") as fh:  # never overwrite an undo file
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        w.writeheader()
        for c in changes:
            w.writerow({"id": str(c.id), "old_starts_on": c.old_starts_on.isoformat(),
                        "old_ends_on": c.old_ends_on.isoformat(),
                        "new_starts_on": c.new_starts_on.isoformat(),
                        "new_ends_on": c.new_ends_on.isoformat(),
                        "old_brief": c.old_brief or "", "new_brief": c.new_brief or "",
                        "old_raw_brief": c.old_raw_brief or "",
                        "new_raw_brief": c.new_raw_brief or ""})


def read_undo(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or set(CSV_FIELDS) - set(rows[0]):
        raise SystemExit(f"{path.name} is not an undo file of this script")
    return rows


def _report_weeks(window) -> tuple[date, int]:
    """The Mondays the 'running per week' table shows: the original 7 weeks for the default
    window, else from the Monday on or before the first start to the week of the end cap."""
    if window.is_default:
        return REPORT_FROM, REPORT_WEEKS
    first = window.first_start - timedelta(days=window.first_start.weekday())
    return first, (window.end_cap - first).days // 7 + 1


def _window_args(window) -> str:
    """The command-line words that select a non-default window (empty for the default)."""
    if window.is_default:
        return ""
    return (f" --first-start {window.first_start} --last-start {window.last_start}"
            f" --end-cap {window.end_cap}")


def _report(deps: Deps, plan, windows, today: date, verbose: bool) -> None:
    from app.services.campaign_date_redistribution import running_per_week

    out = deps.out
    changes = plan.changes
    out(f"window: {plan.window.describe()}" + (" (default)" if plan.window.is_default else ""))
    out(f"\nseeded PUBLISHED campaigns to move: {len(changes)}  |  left alone: "
        f"{len(plan.skipped)}")
    for cid, why in plan.skipped:
        out(f"  skipped {cid}: {why}")
    rows = changes if verbose else changes[:12]
    out("\n  campaign                              old start   old end     ->  new start   "
        "new end     days")
    for c in rows:
        out(f"  {c.id}  {c.old_starts_on}  {c.old_ends_on}  ->  {c.new_starts_on}  "
            f"{c.new_ends_on}  {(c.new_ends_on - c.new_starts_on).days + 1:>4}")
    if not verbose and len(changes) > len(rows):
        out(f"  ... {len(changes) - len(rows)} more (--verbose lists all)")
    if changes:
        days = sorted((c.new_ends_on - c.new_starts_on).days + 1 for c in changes)
        out(f"\nnew starts {min(c.new_starts_on for c in changes)} .. "
            f"{max(c.new_starts_on for c in changes)}; ends {min(c.new_ends_on for c in changes)}"
            f" .. {max(c.new_ends_on for c in changes)}; window days p10/p50/p90 "
            f"{days[len(days) // 10]}/{days[len(days) // 2]}/{days[len(days) * 9 // 10]}")
        out(f"brief dates rewritten: {sum(c.dates_shifted for c in changes)} | go-live range "
            f"found in {sum(c.go_live_found for c in changes)}/{len(changes)} briefs, start "
            f"matched the old starts_on in {sum(c.go_live_matched for c in changes)}")
    moved = {c.id: (c.new_starts_on, c.new_ends_on) for c in changes}
    before = [(s, e) for _, s, e in windows]
    after = [moved.get(i, (s, e)) for i, s, e in windows]
    out("\npublished, visible, confirmed campaigns running per week (Monday):")
    out("  week         before  after")
    first_week, weeks = _report_weeks(plan.window)
    for (wk, b), (_, a) in zip(running_per_week(before, first_week, weeks),
                               running_per_week(after, first_week, weeks), strict=True):
        out(f"  {wk}   {b:>6}  {a:>5}")
    out(f"live today ({today}): before {sum(1 for _, e in before if e >= today)}, after "
        f"{sum(1 for _, e in after if e >= today)}")
    out("creator availability: no change (its rows already cover Nov 2026 - Feb 2027)")


def run(args, deps: Deps) -> int:
    from app.services.campaign_date_redistribution import (
        CampaignDateRedistribution,
        PlanChangedError,
        UndoMismatchError,
    )

    host, port, path = deps.target()
    deps.out(f"target: {host}:{port}{path}")
    writes = args.apply or args.undo
    if writes and (host, port, path) == LOCAL_COPY:
        deps.out("REFUSED: the LOCAL COPY stays equal to Supabase; use a throwaway copy")
        return 2
    if args.yes_local and not writes:
        deps.out("REFUSED: --yes-local only goes with --apply or --undo")
        return 2

    if args.undo:
        rows = read_undo(Path(args.undo))
        deps.out(f"undo file: {Path(args.undo).name} ({len(rows)} campaigns)")
        why = _confirm(deps, UNDO_PHRASE, args.yes_local)
        if why:
            deps.out(f"REFUSED: {why}")
            return 2
        with deps.session() as session:
            try:
                restored = CampaignDateRedistribution(session).undo(rows)
            except UndoMismatchError as exc:
                deps.out(f"REFUSED: {exc}")
                return 3
        deps.out(f"restored {restored} campaigns. Next: search_index rebuild, then "
                 "discovery generate-all --apply.")
        return 0

    with deps.session() as session:
        service = CampaignDateRedistribution(session)
        plan = service.compute(window=args.window)
        _report(deps, plan, service.repo.published_windows(), deps.today(), args.verbose)
        session.rollback()  # the dry run ends its read transaction
    deps.out(f"\nFINGERPRINT {plan.fingerprint}")
    if not args.apply:
        deps.out("dry run: nothing written. To apply this exact plan:\n  python -m "
                 f"scripts.ops.redistribute_campaign_dates{_window_args(args.window)} --apply "
                 f"--expect {plan.fingerprint}")
        return 0
    if args.expect != plan.fingerprint:
        deps.out(f"REFUSED: --expect {args.expect!r} is not this plan ({plan.fingerprint}); "
                 "review the dry run first")
        return 2
    why = _confirm(deps, PHRASE, args.yes_local)
    if why:
        deps.out(f"REFUSED: {why}")
        return 2
    undo_path = Path(args.backup_dir) / (
        f"redistribute_{deps.now():%Y%m%dT%H%M%SZ}_{plan.fingerprint}.csv")
    with deps.session() as session:
        try:
            applied = CampaignDateRedistribution(session).apply(
                plan.fingerprint, before_write=lambda p: write_undo(undo_path, p.changes),
                window=args.window)
        except PlanChangedError as exc:
            deps.out(f"REFUSED (rolled back, nothing written): {exc}")
            return 3
    deps.out(f"applied: {len(applied.changes)} campaigns moved. Undo file (keep it): "
             f"{undo_path}\nNext: python -m scripts.search_index rebuild --apply, then "
             "python -m scripts.discovery generate-all --apply")
    return 0


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an ISO date (YYYY-MM-DD)") from None


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m scripts.ops.redistribute_campaign_dates",
                                description=__doc__.split("\n\n")[0])
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="write (needs --expect)")
    mode.add_argument("--undo", metavar="CSV", help="restore the values in this undo file")
    p.add_argument("--expect", help="the dry run's FINGERPRINT (required with --apply)")
    p.add_argument("--yes-local", action="store_true",
                   help="skip the typed phrase on a 127.0.0.1/localhost database only")
    p.add_argument("--first-start", type=_iso_date, metavar="YYYY-MM-DD",
                   help=f"first new start date (default {FIRST_START})")
    p.add_argument("--last-start", type=_iso_date, metavar="YYYY-MM-DD",
                   help=f"last new start date (default {LAST_START})")
    p.add_argument("--end-cap", type=_iso_date, metavar="YYYY-MM-DD",
                   help=f"latest end date (default {END_CAP})")
    p.add_argument("--backup-dir", default=str(BACKUP_DIR), help="where the undo CSV is written")
    p.add_argument("--verbose", action="store_true", help="list every campaign")
    return p


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    args = parser().parse_args(argv)
    if args.apply and not args.expect:
        parser().error("--apply needs --expect <fingerprint from the dry run>")
    try:
        args.window = Window(args.first_start or FIRST_START, args.last_start or LAST_START,
                             args.end_cap or END_CAP).validate()
    except ValueError as exc:
        parser().error(str(exc))
    return run(args, deps or Deps())


if __name__ == "__main__":
    sys.exit(main())

