"""Request instrumentation for the HPC Topic 8 test bed (PERF_INSTRUMENTATION, off by default).

When on, every HTTP request gets:

- a ``Server-Timing`` header: ``app`` (time to first byte), ``db`` (SQL time, with the
  statement count in ``desc``) and one entry per named stage (``encode``, ``score``, ``llm``…);
- one JSON log line on the ``brandbridge.perf`` logger: route template, status, time to first
  byte and total, SQL count and ms, stages, worker threads busy, and event-loop lag.

Code marks a stage with ``with perf.stage("encode"): ...``; outside a request, or with
instrumentation off, that costs one context-variable read. SQL is counted with SQLAlchemy
cursor events on the engine (:func:`install_sql_hooks`), which can also add a fixed delay per
statement (PERF_DB_DELAY_MS) so a local database behaves like a remote one. Nothing here changes
what a request returns.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, event
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("brandbridge.perf")

_LAG_INTERVAL_S = 0.1


@dataclass
class RequestStats:
    started: float
    sql_count: int = 0
    sql_ms: float = 0.0
    stages: dict[str, float] = field(default_factory=dict)


# The middleware sets one RequestStats per request. Sync handlers run in worker threads, which
# receive a copy of the context: the copy holds the same object, so their updates are seen here.
_current: ContextVar[RequestStats | None] = ContextVar("perf_request_stats", default=None)


_hooked: weakref.WeakSet[Engine] = weakref.WeakSet()


def current() -> RequestStats | None:
    return _current.get()


@contextmanager
def stage(name: str) -> Iterator[None]:
    """Add the time spent inside the block to stage ``name`` of the current request."""
    stats = _current.get()
    if stats is None:
        yield
        return
    start = time.perf_counter()
    try:
        yield
    finally:
        stats.stages[name] = stats.stages.get(name, 0.0) + (time.perf_counter() - start) * 1000


def install_sql_hooks(engine: Engine, *, delay_ms: float = 0.0) -> None:
    """Count statements and SQL time per request on ``engine``; optionally sleep ``delay_ms``
    before each statement (a stand-in for network latency). Installing twice is a no-op."""
    if engine in _hooked:
        return
    _hooked.add(engine)
    delay_s = max(delay_ms, 0.0) / 1000

    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        if delay_s:
            time.sleep(delay_s)
        conn.info.setdefault("perf_t0", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        started = conn.info.get("perf_t0")
        if not started:
            return
        elapsed_ms = (time.perf_counter() - started.pop()) * 1000
        stats = _current.get()
        if stats is not None:
            stats.sql_count += 1
            stats.sql_ms += elapsed_ms

    @event.listens_for(engine, "handle_error")
    def _error(context):  # noqa: ANN001
        if context.connection is not None:
            started = context.connection.info.get("perf_t0")
            if started:
                started.pop()


class _LoopLag:
    """How late the event loop wakes from a short sleep; the worst value since the last read."""

    def __init__(self) -> None:
        self.worst_ms = 0.0
        self._task: asyncio.Task[None] | None = None

    def ensure_started(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            start = time.perf_counter()
            await asyncio.sleep(_LAG_INTERVAL_S)
            lag_ms = (time.perf_counter() - start - _LAG_INTERVAL_S) * 1000
            self.worst_ms = max(self.worst_ms, lag_ms)

    def read_and_reset(self) -> float:
        worst, self.worst_ms = self.worst_ms, 0.0
        return worst


_loop_lag = _LoopLag()


def _threads_busy() -> int | None:
    try:
        from anyio import to_thread

        return int(to_thread.current_default_thread_limiter().borrowed_tokens)
    except Exception:  # noqa: BLE001 - a gauge must never break a request
        return None


def _route(scope: Scope) -> str:
    route = scope.get("route")
    return getattr(route, "path", None) or scope.get("path", "")


def server_timing(stats: RequestStats, elapsed_ms: float) -> str:
    parts = [
        f"app;dur={elapsed_ms:.1f}",
        f'db;dur={stats.sql_ms:.1f};desc="{stats.sql_count} q"',
    ]
    parts += [f"{name};dur={ms:.1f}" for name, ms in sorted(stats.stages.items())]
    return ", ".join(parts)


class PerfMiddleware:
    """Outermost middleware: times the whole request, adds Server-Timing, logs one JSON line."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        _loop_lag.ensure_started()
        stats = RequestStats(started=time.perf_counter())
        token = _current.set(stats)
        status: dict[str, Any] = {"code": None, "ttfb_ms": None}
        busy_at_start = _threads_busy()

        async def send_timed(message: Message) -> None:
            if message["type"] == "http.response.start":
                elapsed_ms = (time.perf_counter() - stats.started) * 1000
                status["code"] = message["status"]
                status["ttfb_ms"] = elapsed_ms
                headers = list(message.get("headers", []))
                headers.append((b"server-timing", server_timing(stats, elapsed_ms).encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_timed)
        except Exception:
            # Unhandled errors become a 500 in Starlette's outer ServerErrorMiddleware, after
            # this one; record them as that 500 here.
            if status["code"] is None:
                status["code"] = 500
            raise
        finally:
            _current.reset(token)
            total_ms = (time.perf_counter() - stats.started) * 1000
            logger.info(
                json.dumps(
                    {
                        "ts": round(time.time(), 3),
                        "method": scope.get("method"),
                        "route": _route(scope),
                        "status": status["code"],
                        "ttfb_ms": round(status["ttfb_ms"] or total_ms, 2),
                        "total_ms": round(total_ms, 2),
                        "sql_count": stats.sql_count,
                        "sql_ms": round(stats.sql_ms, 2),
                        "stages": {k: round(v, 2) for k, v in stats.stages.items()},
                        "threads_busy": busy_at_start,
                        "loop_lag_ms": round(_loop_lag.read_and_reset(), 2),
                    },
                    separators=(",", ":"),
                )
            )
