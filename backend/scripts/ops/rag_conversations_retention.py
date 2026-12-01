"""B4: remove old saved Ask conversations (retention).

    cd backend
    python -m scripts.ops.rag_conversations_retention               # dry run (default)
    python -m scripts.ops.rag_conversations_retention --apply       # asks for a typed phrase

A thread (the rows of rag_messages with one conversation_id and user) is removed when
  1. its newest message is older than --days (default RAG_CONVERSATION_RETENTION_DAYS, 90), or
  2. the user has more than --max-threads (default RAG_CONVERSATION_MAX_THREADS, 50) threads
     left after (1): the least recently active ones go first.
Whole threads only, never single messages. The dry run reads only and prints counts (no
question or answer text, no emails, no database URL). --apply needs an interactive terminal and
the typed phrase "delete old conversations", and deletes in one transaction. --yes-local replaces
the phrase for a database on 127.0.0.1 / localhost only (tests on a throwaway copy).

Safe to run when the feature is off (the table is simply empty). Take a backup before --apply on
the shared database (handover rule).
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, tuple_

import app.models  # noqa: F401  (registers every mapper)
from app.core.config import get_settings
from app.models.rag_message import RagMessage
from scripts.content_intelligence import connection_session
from scripts.discovery import LOCAL_HOSTS, database_target

PHRASE = "delete old conversations"


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print
    target: Callable[[], tuple] = database_target
    now: Callable[[], datetime] = lambda: datetime.now(UTC)


@dataclass(frozen=True)
class Plan:
    threads: int
    messages: int
    expired: list[tuple[UUID, UUID]]  # (user_id, conversation_id)
    over_cap: list[tuple[UUID, UUID]]
    users_over_cap: int

    @property
    def doomed(self) -> list[tuple[UUID, UUID]]:
        return [*self.expired, *self.over_cap]


def make_plan(session, *, days: int, max_threads: int, now: datetime) -> Plan:
    rows = session.execute(
        select(RagMessage.user_id, RagMessage.conversation_id, func.max(RagMessage.created_at),
               func.count())
        .group_by(RagMessage.user_id, RagMessage.conversation_id)).all()
    cutoff = now - timedelta(days=days)
    expired, kept = [], defaultdict(list)
    for user_id, conversation_id, last, _count in rows:
        last = last if last.tzinfo else last.replace(tzinfo=UTC)
        if last < cutoff:
            expired.append((user_id, conversation_id))
        else:
            kept[user_id].append((last, conversation_id))
    over_cap, users = [], 0
    for user_id, threads in kept.items():
        if len(threads) > max_threads:
            users += 1
            threads.sort(key=lambda t: (t[0], str(t[1])), reverse=True)
            over_cap += [(user_id, cid) for _last, cid in threads[max_threads:]]
    return Plan(threads=len(rows), messages=sum(r[3] for r in rows), expired=expired,
                over_cap=over_cap, users_over_cap=users)


def apply_plan(session, plan: Plan) -> int:
    """Delete the planned threads; returns the number of messages removed."""
    removed = 0
    doomed = plan.doomed
    for i in range(0, len(doomed), 500):
        chunk = doomed[i:i + 500]
        removed += session.execute(delete(RagMessage).where(
            tuple_(RagMessage.user_id, RagMessage.conversation_id).in_(chunk)
            if session.get_bind().dialect.name == "postgresql" else
            or_(*[and_(RagMessage.user_id == u, RagMessage.conversation_id == c)
                  for u, c in chunk]))).rowcount
    return removed


def _confirm(deps: Deps, yes_local: bool) -> str | None:
    """None when confirmed, else why not."""
    if yes_local:
        if (deps.target()[0] or "").lower() not in LOCAL_HOSTS:
            return "--yes-local is accepted only for a database on 127.0.0.1 or localhost"
        return None
    if not deps.isatty():
        return "a write needs an interactive terminal for the typed confirmation"
    if deps.input(f"Type '{PHRASE}' to continue: ").strip() != PHRASE:
        return "confirmation did not match; nothing written"
    return None


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    deps = deps or Deps()
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=settings.rag_conversation_retention_days)
    parser.add_argument("--max-threads", type=int, default=settings.rag_conversation_max_threads)
    parser.add_argument("--apply", action="store_true", help="delete (asks for a typed phrase)")
    parser.add_argument("--yes-local", action="store_true",
                        help="skip the typed phrase, local database only")
    args = parser.parse_args(argv)
    if args.days < 1 or args.max_threads < 1:
        deps.out("--days and --max-threads must be at least 1")
        return 2
    host, port, path = deps.target()
    deps.out(f"database: {host}:{port}{path}; {'APPLY' if args.apply else 'DRY RUN (read-only)'}")
    with deps.session() as session:
        plan = make_plan(session, days=args.days, max_threads=args.max_threads, now=deps.now())
        deps.out(f"threads: {plan.threads}, messages: {plan.messages}")
        deps.out(f"older than {args.days} days: {len(plan.expired)} threads")
        deps.out(f"over {args.max_threads} per user: {len(plan.over_cap)} threads "
                 f"({plan.users_over_cap} users)")
        deps.out(f"would delete: {len(plan.doomed)} threads")
        if not args.apply:
            deps.out("dry run: nothing written")
            return 0
        if not plan.doomed:
            deps.out("nothing to delete")
            return 0
        why = _confirm(deps, args.yes_local)
        if why:
            deps.out(why)
            return 1
        removed = apply_plan(session, plan)
        session.commit()
        deps.out(f"deleted: {len(plan.doomed)} threads, {removed} messages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
