"""Run requests on PostgreSQL: the JSONB queue query, the ml_split filter and closing a request
(row lock) through `worker --watch --once`.

Set TEST_DATABASE_URL to run; each test migrates its own schema.
"""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.services.content_analysis_runs import ContentAnalysisQueue, record_request
from scripts import content_intelligence as cli
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.content_worker_stubs import StubRuntimes

engine = base.engine
db = base.db
creator_with_posts = base.creator_with_posts


def test_open_requests_split_filter_and_close_on_postgres(db):
    start = datetime(2026, 11, 22, 9, tzinfo=UTC)
    late_test, early_test, train, unsplit = (
        creator_with_posts(db, ["post"] * 2, f"r{i}") for i in range(4))
    for minutes, profile in ((3, late_test), (1, early_test), (0, train), (2, unsplit)):
        record_request(profile, start + timedelta(minutes=minutes))
    db.execute(sa.text("UPDATE creator_profiles SET ml_split = :s, ml_split_assigned_at = now() "
                       "WHERE id = :c"), [{"s": "test", "c": late_test.id},
                                          {"s": "test", "c": early_test.id},
                                          {"s": "train", "c": train.id}])
    db.commit()

    everyone = ContentAnalysisQueue(db).open_requests(limit=10)
    assert [c for c, _ in everyone] == [train.id, early_test.id, unsplit.id, late_test.id]
    queue = ContentAnalysisQueue(db, ["test"])
    assert [c for c, _ in queue.open_requests(limit=10)] == [early_test.id, late_test.id]
    assert queue.waiting_outside_split() == 2

    @contextmanager
    def session(isolation_level=None):
        yield db

    deps = cli.Deps(session=session, runtimes=StubRuntimes, env={}, out=lambda text: None,
                    on_stop=lambda: lambda: None)
    # No model is registered in this schema, so each request closes as no_models.
    report = cli.main(["worker", "--watch", "--once", "--split", "test"], deps)
    assert report["outcomes"] == {"no_models": 2}
    rows = dict(db.execute(sa.text(
        "SELECT id, content_analysis -> 'run_request' ->> 'outcome' FROM creator_profiles")).all())
    assert rows == {late_test.id: "no_models", early_test.id: "no_models",
                    train.id: None, unsplit.id: None}
    # queue-count reads the same JSONB filter: two requests are still open, none of them in test.
    assert cli.main(["queue-count"], deps) == 2
    assert cli.main(["queue-count", "--split", "test"], deps) == 0
    assert cli.main(["queue-count", "--split", "train"], deps) == 1


def test_one_watcher_at_a_time_on_postgres(db, engine):
    # Advisory locks are PostgreSQL-only; SQLite has no equivalent (the unit tests stub the lock).
    if engine.dialect.name != "postgresql":
        pytest.skip("advisory locks need PostgreSQL")
    from app.repositories.content_intelligence_repo import (
        WATCH_LOCK_KEY,
        ContentIntelligenceRepository,
    )

    profile = creator_with_posts(db, ["post"] * 2, "lock")
    record_request(profile, datetime(2026, 11, 22, 9, tzinfo=UTC))
    db.commit()
    with engine.connect() as other:  # a second container
        try_lock = sa.text("SELECT pg_try_advisory_lock(:k)")
        assert other.scalar(try_lock, {"k": WATCH_LOCK_KEY}) is True
        try:
            report = ContentAnalysisQueue(db).process(object())
            assert report == {"processed": 0, "outcomes": {}, "skipped": "another_watcher"}
        finally:
            other.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": WATCH_LOCK_KEY})
            other.commit()
        # Free again: this watcher takes it and releases it after its tick.
        repo = ContentIntelligenceRepository(db)
        assert repo.try_watch_lock() is True
        assert other.scalar(try_lock, {"k": WATCH_LOCK_KEY}) is False
        repo.release_watch_lock()
        assert other.scalar(try_lock, {"k": WATCH_LOCK_KEY}) is True
        other.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": WATCH_LOCK_KEY})
        other.commit()
