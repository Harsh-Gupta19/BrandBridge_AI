"""Task D (30 Nov 2026): move SEEDED published campaigns' dates into 20 Nov - 31 Dec 2026.

Most seeded campaigns had ended, so the site looked empty. Scheme B (decided by Harshit on
29 Nov 2026 after a read-only simulation on Supabase):

- only seeded campaigns (version-5 ids, seeded brand, see app/repositories/ai_routing_repo.py)
  with status PUBLISHED; a campaign with any proposal or collaboration is left alone;
- new start dates are spread evenly from FIRST_START to LAST_START, in the order of the original
  start date (then id);
- each campaign keeps its original length, the end is capped at END_CAP, but a window is never
  shorter than MIN_WINDOW_DAYS;
- the status stays; creator availability is not changed (its rows already cover the period);
- the brief and raw brief state their own dates ("go-live 24 Sep 2026 - 28 Nov 2026", "drafts
  on BrandBridge by 23 Sep 2026", "ships free by 16 Sep 2026"): every "D Mon YYYY" date moves by
  the campaign's start offset, and the go-live range becomes the new start - end exactly.

The plan is pure (no database); ``CampaignDateRedistribution`` reads, applies and undoes it
through CampaignDatesRepository and owns the transaction.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

FIRST_START = date(2026, 11, 20)
LAST_START = date(2026, 12, 17)
END_CAP = date(2026, 12, 31)
MIN_WINDOW_DAYS = 14


@dataclass(frozen=True)
class Window:
    """The date window of a run: starts are spread from ``first_start`` to ``last_start`` and an
    end is capped at ``end_cap``. The defaults are the 29 Nov 2026 run (20 Nov - 31 Dec 2026)."""

    first_start: date = FIRST_START
    last_start: date = LAST_START
    end_cap: date = END_CAP

    @property
    def is_default(self) -> bool:
        return (self.first_start, self.last_start, self.end_cap) == (
            FIRST_START, LAST_START, END_CAP)

    def validate(self) -> Window:
        if not self.first_start <= self.last_start <= self.end_cap:
            raise ValueError(
                "a window needs first start <= last start <= end cap (got "
                f"{self.first_start}, {self.last_start}, {self.end_cap})")
        return self

    def describe(self) -> str:
        return (f"first start {self.first_start}, last start {self.last_start}, "
                f"end cap {self.end_cap}")

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MON = "|".join(MONTHS)


def _date_re(tag: str) -> str:
    return rf"(?P<d{tag}>\d{{1,2}}) (?P<m{tag}>{_MON}) (?P<y{tag}>\d{{4}})"


# At each position the go-live range is tried first, so its two dates are never moved twice.
SHIFT_RE = re.compile(r"(?P<lead>go-live )" + _date_re("1") + r"(?P<dash> [–-] )"
                      + _date_re("2") + r"\b|\b" + _date_re("") + r"\b")


@dataclass(frozen=True)
class CampaignDates:
    """What the plan needs from one seeded published campaign."""

    id: UUID
    starts_on: date
    ends_on: date
    brief: str | None
    raw_brief: str | None
    has_activity: bool = False  # a proposal or collaboration exists: never moved


@dataclass(frozen=True)
class Change:
    id: UUID
    old_starts_on: date
    old_ends_on: date
    new_starts_on: date
    new_ends_on: date
    old_brief: str | None
    new_brief: str | None
    old_raw_brief: str | None
    new_raw_brief: str | None
    dates_shifted: int  # "D Mon YYYY" dates rewritten in brief + raw brief
    go_live_found: bool  # the brief carries a go-live range (rewritten exactly)
    go_live_matched: bool  # ...and its start equalled the old starts_on before the change


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    skipped: list[tuple[UUID, str]] = field(default_factory=list)
    window: Window = field(default_factory=Window)

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.changes, self.window)


def fmt(day: date) -> str:
    """The briefs' own format: '7 Sep 2026' (no leading zero)."""
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _parse(day: str, month: str, year: str) -> date | None:
    try:
        return date(int(year), MONTHS.index(month) + 1, int(day))
    except ValueError:  # e.g. "31 Feb 2026" in free text: left as written
        return None


def shift_text(text: str | None, offset: timedelta, new_start: date,
               new_end: date) -> tuple[str | None, int, bool, date | None]:
    """(new text, dates rewritten, go-live range found, old go-live start). The go-live range
    becomes new_start - new_end; every other 'D Mon YYYY' date moves by ``offset``."""
    if not text:
        return text, 0, False, None
    count = 0
    found = False
    old_go_live: date | None = None

    def rewrite(m: re.Match) -> str:
        nonlocal count, found, old_go_live
        if m.group("lead") is not None:  # the go-live range: exactly the new window
            found = True
            old_go_live = old_go_live or _parse(m.group("d1"), m.group("m1"), m.group("y1"))
            count += 2
            return f"{m.group('lead')}{fmt(new_start)}{m.group('dash')}{fmt(new_end)}"
        old = _parse(m.group("d"), m.group("m"), m.group("y"))
        if old is None:  # not a real date: left as written
            return m.group(0)
        count += 1
        return fmt(old + offset)

    return SHIFT_RE.sub(rewrite, text), count, found, old_go_live


def plan(campaigns: Iterable[CampaignDates], *, first_start: date = FIRST_START,
         last_start: date = LAST_START, end_cap: date = END_CAP,
         min_window_days: int = MIN_WINDOW_DAYS, window: Window | None = None) -> Plan:
    """Scheme B: deterministic for the same input. ``window`` (when given) replaces
    first_start, last_start and end_cap."""
    if window is not None:
        first_start, last_start, end_cap = window.first_start, window.last_start, window.end_cap
    result = Plan(window=Window(first_start, last_start, end_cap))
    movable = []
    for c in campaigns:
        if c.has_activity:
            result.skipped.append((c.id, "has a proposal or collaboration"))
        elif c.starts_on is None or c.ends_on is None:
            result.skipped.append((c.id, "no start or end date"))
        else:
            movable.append(c)
    movable.sort(key=lambda c: (c.starts_on, str(c.id)))
    span = (last_start - first_start).days
    n = len(movable)
    for i, c in enumerate(movable):
        new_start = first_start + timedelta(days=(i * span) // max(n - 1, 1))
        new_end = new_start + (c.ends_on - c.starts_on)
        if new_end > end_cap:
            new_end = max(end_cap, new_start + timedelta(days=min_window_days - 1))
        offset = new_start - c.starts_on
        brief, n1, found, go1 = shift_text(c.brief, offset, new_start, new_end)
        raw, n2, _, _ = shift_text(c.raw_brief, offset, new_start, new_end)
        result.changes.append(Change(
            id=c.id, old_starts_on=c.starts_on, old_ends_on=c.ends_on,
            new_starts_on=new_start, new_ends_on=new_end,
            old_brief=c.brief, new_brief=brief, old_raw_brief=c.raw_brief, new_raw_brief=raw,
            dates_shifted=n1 + n2, go_live_found=found, go_live_matched=go1 == c.starts_on))
    return result


def _sha(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def fingerprint(changes: Sequence[Change], window: Window | None = None) -> str:
    """Short hash of every before/after value: --apply must name the dry run's fingerprint, so
    it writes exactly what the person reviewed (any change in the data in between refuses). A
    window other than the default is part of the hash, so a plan reviewed under one window is
    never applied under another; the default window leaves the hash as it always was."""
    h = hashlib.sha256()
    if window is not None and not window.is_default:
        h.update(f"window|{window.first_start}|{window.last_start}|{window.end_cap}\n".encode())
    for c in sorted(changes, key=lambda c: str(c.id)):
        h.update("|".join((str(c.id), c.old_starts_on.isoformat(), c.old_ends_on.isoformat(),
                           c.new_starts_on.isoformat(), c.new_ends_on.isoformat(),
                           _sha(c.old_brief), _sha(c.new_brief), _sha(c.old_raw_brief),
                           _sha(c.new_raw_brief))).encode())
        h.update(b"\n")
    return h.hexdigest()[:16]


def running_per_week(windows: Iterable[tuple[date, date]], first_week: date,
                     weeks: int) -> list[tuple[date, int]]:
    """Campaigns whose window overlaps each week (Monday-based weeks from first_week)."""
    windows = list(windows)
    out = []
    for i in range(weeks):
        start = first_week + timedelta(days=7 * i)
        end = start + timedelta(days=6)
        out.append((start, sum(1 for s, e in windows if s <= end and e >= start)))
    return out


class UndoMismatchError(Exception):
    """The database no longer holds the values the undo file says were written."""


class PlanChangedError(Exception):
    """The plan recomputed inside the transaction differs from the reviewed dry run."""


class CampaignDateRedistribution:
    """Reads the seeded published campaigns, applies a reviewed plan or undoes one. Owns the
    transaction: one commit, or a rollback when anything differs."""

    def __init__(self, db: Session):
        from app.repositories.campaign_dates_repo import CampaignDatesRepository

        self.db = db
        self.repo = CampaignDatesRepository(db)

    def compute(self, *, lock: bool = False, window: Window | None = None) -> Plan:
        return plan(self.repo.seeded_published(lock=lock), window=window)

    def apply(self, expected_fingerprint: str, before_write=None,
              window: Window | None = None) -> Plan:
        """Recompute the plan with the rows locked; refuse unless it is the reviewed one.
        ``before_write(plan)`` runs before the first UPDATE (the script writes the undo file
        there); any exception rolls everything back."""
        try:
            current = self.compute(lock=True, window=window)
            if current.fingerprint != expected_fingerprint:
                raise PlanChangedError(
                    f"the plan is now {current.fingerprint} (window: {current.window.describe()}), "
                    f"not {expected_fingerprint}: run the dry run again with the same window and "
                    "review it")
            if before_write is not None:
                before_write(current)
            updated = self.repo.write(
                (c.id, c.new_starts_on, c.new_ends_on, c.new_brief, c.new_raw_brief)
                for c in current.changes)
            if updated != len(current.changes):
                raise PlanChangedError(f"updated {updated} rows, planned {len(current.changes)}")
            self.db.commit()
            return current
        except Exception:
            self.db.rollback()
            raise

    def undo(self, rows: Sequence[dict[str, str]]) -> int:
        """Restore the old values from an undo file, only where the database still holds the new
        ones (all rows or nothing)."""
        try:
            ids = [UUID(r["id"]) for r in rows]
            now = self.repo.current(ids, lock=True)
            mismatched = [
                r["id"] for r in rows
                if (UUID(r["id"]) not in now
                    or now[UUID(r["id"])] != (date.fromisoformat(r["new_starts_on"]),
                                              date.fromisoformat(r["new_ends_on"]),
                                              r["new_brief"] or None, r["new_raw_brief"] or None))]
            if mismatched:
                raise UndoMismatchError(
                    f"{len(mismatched)} campaign(s) changed since the apply (first: "
                    f"{mismatched[0]}); nothing restored")
            updated = self.repo.write(
                (UUID(r["id"]), date.fromisoformat(r["old_starts_on"]),
                 date.fromisoformat(r["old_ends_on"]), r["old_brief"] or None,
                 r["old_raw_brief"] or None) for r in rows)
            self.db.commit()
            return updated
        except Exception:
            self.db.rollback()
            raise
