"""Database round trips for the step profiler (HPC Topic 2, P2).

``install()`` adds SQLAlchemy engine listeners (every engine: Postgres, the SQLite tests). Each
statement sent to the database (``SELECT``, ``INSERT``, ``SET LOCAL``…) and each ``COMMIT`` /
``ROLLBACK`` counts as one round trip:

- trace totals ``db_round_trips`` and ``db_ms`` (time spent waiting for the database);
- the same counters on the step that was running, so the report shows which step talked to the
  database and how often.

The listeners return at once when profiling is off. Called from ``app.main`` when
``HPC_STEP_PROFILING=1``.
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.observability import steps

_installed = False
_KEY = "hpc_db_started"


def _before(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any,
            executemany: bool) -> None:
    if steps.enabled():
        conn.info.setdefault(_KEY, []).append(time.perf_counter_ns())


def _after(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any,
           executemany: bool) -> None:
    started = conn.info.get(_KEY)
    if not started:
        return
    elapsed_ms = (time.perf_counter_ns() - started.pop()) / 1_000_000
    steps.count("db_round_trips", on_step=True)
    steps.count("db_ms", round(elapsed_ms, 3), on_step=True)


def _error(context: Any) -> None:
    started = getattr(context, "connection", None)
    info = getattr(started, "info", None) if started is not None else None
    if info and info.get(_KEY):
        info[_KEY].pop()
        steps.count("db_round_trips", on_step=True)


def _transaction_end(conn: Any) -> None:
    if steps.enabled():
        steps.count("db_round_trips", on_step=True)


def install() -> None:
    """Add the listeners once (idempotent)."""
    global _installed
    if _installed:
        return
    event.listen(Engine, "before_cursor_execute", _before)
    event.listen(Engine, "after_cursor_execute", _after)
    event.listen(Engine, "handle_error", _error)
    event.listen(Engine, "commit", _transaction_end)
    event.listen(Engine, "rollback", _transaction_end)
    _installed = True
