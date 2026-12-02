"""B4 retention script: a dry run changes nothing; --apply removes whole expired threads and the
oldest threads over a user's cap, and only after the typed phrase."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.models.rag_message import RagMessage
from app.models.user import User
from app.models.user_role import UserRoleRow
from scripts.ops import rag_conversations_retention as script
from tests.unit.test_knowledge_conversations import _jsonb_sqlite  # noqa: F401  (JSONB on SQLite)

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def make_db():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[User.__table__, UserRoleRow.__table__,
                                             RagMessage.__table__])
    return Session(engine)


def thread(db, user_id, age_days, messages=2):
    cid = uuid4()
    for m in range(messages):
        db.add(RagMessage(id=uuid4(), conversation_id=cid, user_id=user_id, role="BRAND",
                          question="q", answer="a", status="ANSWERED", citations=[],
                          created_at=NOW - timedelta(days=age_days, minutes=-m)))
    db.commit()
    return cid


def seeded():
    db = make_db()
    users = [User(id=uuid4(), email=f"{i}@example.test", hashed_password="x") for i in range(2)]
    db.add_all(users)
    db.commit()
    a, b = users
    old = thread(db, a.id, 120)                           # expired
    fresh = [thread(db, a.id, 1 + n) for n in range(4)]   # 4 recent threads for user a
    other = thread(db, b.id, 5)
    return db, a, b, old, fresh, other


class Run:
    def __init__(self, db, *, tty=True, typed=""):
        self.lines, self.db, self.tty, self.typed = [], db, tty, typed

    def __call__(self, *argv):
        @contextmanager
        def session():
            yield self.db

        deps = script.Deps(session=session, input=lambda _p: self.typed, isatty=lambda: self.tty,
                           out=self.lines.append, target=lambda: ("127.0.0.1", 5432, "/test"),
                           now=lambda: NOW)
        return script.main(list(argv), deps)


def count(db):
    return db.scalar(select(func.count()).select_from(RagMessage))


def test_dry_run_reports_and_writes_nothing():
    db, *_ = seeded()
    run = Run(db)
    assert run("--max-threads", "3") == 0
    out = "\n".join(run.lines)
    assert "older than 90 days: 1 threads" in out and "over 3 per user: 1 threads" in out
    assert "dry run: nothing written" in out
    assert count(db) == 12


def test_apply_deletes_expired_and_the_least_recent_over_the_cap_whole_threads_only():
    db, a, b, old, fresh, other = seeded()
    assert Run(db, typed=script.PHRASE)("--apply", "--max-threads", "3") == 0
    left = set(db.scalars(select(RagMessage.conversation_id).distinct()))
    assert old not in left                  # older than 90 days
    assert fresh[3] not in left             # the least recent of user a's 4 fresh threads
    assert left == {*fresh[:3], other}      # user b is unaffected
    assert count(db) == 8                   # no thread was cut in half


def test_apply_without_the_typed_phrase_or_a_terminal_writes_nothing():
    db, *_ = seeded()
    assert Run(db, typed="yes")("--apply") == 1 and count(db) == 12
    assert Run(db, tty=False)("--apply") == 1 and count(db) == 12


def test_nothing_to_delete_and_bad_arguments():
    db, *_ = seeded()
    run = Run(db)
    assert run("--apply", "--days", "365") == 0 and "nothing to delete" in run.lines[-1]
    assert Run(db)("--days", "0") == 2
