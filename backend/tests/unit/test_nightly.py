"""The nightly job: step order and selection, one log row per step, a failing step isolated,
the stale-cluster rule, and the count summary.

    pytest tests/unit/test_nightly.py
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.base import Base
from app.models.ai_execution_log import AIExecutionLog
from app.services.nightly import DEFAULT_STEPS, STEPS, NightlyJob, is_stale, summarise

TABLES = {"ai_execution_logs", "users"}


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def add_now(connection, _record) -> None:
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
        )

    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n in TABLES]
    )
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as session:
        yield session
    engine.dispose()


def test_steps_run_in_order_each_logged_and_a_failure_is_isolated(db):
    calls: list[str] = []

    def ok(name, **counts):
        def run():
            calls.append(name)
            return counts

        return run

    def boom():
        calls.append("clusters")
        raise RuntimeError("encoder not installed")

    job = NightlyJob(
        db,
        runners={
            "posts": ok("posts", accounts=3, refreshed=2, failed=1),
            "representations": ok("representations", built=5, unchanged=100),
            "campaign_vectors": ok("campaign_vectors", campaigns_built=2),
            "clusters": boom,
            "scores": ok("scores", campaigns=4, scored=4, failed=0),
            "feeds": ok("feeds", creators=1, refreshed=1),
        },
    )
    # Asked out of order, with one unknown step: runs in dependency order, unknown ignored.
    summary = job.run(["scores", "clusters", "representations", "nonsense"])
    assert calls == ["representations", "clusters", "scores"]
    assert summary["steps"]["representations"]["status"] == "SUCCESS"
    assert summary["steps"]["clusters"]["status"] == "FAILED"
    assert "encoder not installed" in summary["steps"]["clusters"]["error"]
    assert summary["steps"]["scores"] == {"status": "SUCCESS", "seconds": summary["steps"]["scores"]["seconds"], "campaigns": 4, "scored": 4, "failed": 0}  # fmt: skip

    rows = db.execute(select(AIExecutionLog).order_by(AIExecutionLog.created_at)).scalars().all()
    assert [r.subject_type for r in rows] == ["representations", "clusters", "scores"]
    assert {r.correlation_id for r in rows} == {summary["run_id"]}
    assert all(r.workflow_type == "NIGHTLY_SYNC" and r.state_version == "nightly-v1" for r in rows)
    assert rows[0].model == "built=5 unchanged=100" and rows[0].status == "SUCCESS"
    assert rows[1].status == "FAILED" and rows[1].error_category.startswith("encoder not")
    assert rows[2].model == "campaigns=4 scored=4 failed=0"

    # The default run leaves the opt-in steps (posts, feeds) out.
    calls.clear()
    NightlyJob(db, runners=job._runners).run()  # noqa: SLF001 - reuse the fakes
    assert calls == list(DEFAULT_STEPS)
    assert set(DEFAULT_STEPS) < set(STEPS) and "posts" not in DEFAULT_STEPS


def test_stale_rule_and_summary():
    now = datetime.now(UTC)
    assert is_stale(None, None) is True  # never built
    assert is_stale(now, None) is True
    assert is_stale(None, now) is False  # no posts, clusters exist
    assert is_stale(now - timedelta(days=2), now) is False
    assert is_stale(now, now - timedelta(hours=1)) is True
    assert is_stale(now.replace(tzinfo=None), now - timedelta(hours=1)) is True  # naive dates
    assert summarise({"built": 1, "nested": {"a": 1}, "tags": [1], "ok": True}) == "built=1 ok=True"
    assert len(summarise({f"k{i}": i for i in range(40)})) <= 80
