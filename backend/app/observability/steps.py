"""Step profiler (HPC Topic 2, P1): wall time, CPU time and memory for every named step.

Usage::

    from app.observability.steps import step, timed_step

    with step("rag.encode_question", model="e5-small") as s:
        vector = encoder.query(question)
        s.set(dims=len(vector))

    @timed_step("chain.render_prompt")
    def build_messages(...): ...

- **Off by default.** ``HPC_STEP_PROFILING=1`` switches it on. When off, ``step()`` returns one
  shared no-op object, so an instrumented line costs well under 2 microseconds and nothing is
  recorded or written.
- **One trace per request.** ``trace("POST /api/v1/knowledge/ask")`` (opened by
  ``app.observability.asgi.StepTraceMiddleware``) holds every step of that request in a
  ``contextvars`` variable. Steps nest: each records its parent and depth, so the request becomes
  a tree. A ``step`` used with no open trace opens one for itself (scripts, notebooks).
- **Threads.** FastAPI copies the context into the thread that runs a sync ``def`` route, so steps
  there join the request's trace. A ``ThreadPoolExecutor`` does not: submit
  ``in_context(fn)`` instead of ``fn`` so the worker's steps join the trace too, as children of the
  step that submitted them. Call ``in_context`` in the submitting thread (it copies the context
  of the thread it runs in), e.g. ``pool.submit(in_context(fn), arg)``, not inside a lambda that
  runs on the worker.
- **Per step:** ``wall_ms`` (``time.perf_counter_ns``: what the user waits for), ``cpu_ms``
  (``time.thread_time_ns``: CPU used by this thread during the step), ``rss_delta_kb`` (resident
  memory change with psutil if installed, otherwise the growth of the peak RSS from
  ``resource``), ``start_ms`` (offset from the trace start, for waterfalls), ``thread``,
  ``attrs`` and ``error`` (the exception class, when the step raised).
- **Per trace:** ``total_wall_ms``, ``process_cpu_ms`` (``time.process_time``: all threads of the
  process, so concurrent requests add to it), ``totals`` (counters such as ``db_round_trips``).
- **Sink:** one JSON line per finished trace, appended to
  ``hpc/t2/traces/steps-YYYYMMDD.jsonl`` (or ``HPC_STEP_TRACE_DIR``). Writing never breaks a
  request.

Reading a step: ``wall_ms`` much larger than ``cpu_ms`` means the step was waiting (network, DB,
another thread, a GPU elsewhere); ``cpu_ms`` close to ``wall_ms`` means our own code was busy.

No third-party dependency (psutil is optional). Never record prompt text, answers or secrets in
``attrs``: only sizes, counts, names and timings.
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import json
import logging
import sys
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

try:  # optional: the current RSS, not just the peak
    import psutil

    _PROCESS = psutil.Process()
except ImportError:  # pragma: no cover - depends on the environment
    _PROCESS = None
try:
    import resource
except ImportError:  # pragma: no cover - Windows
    resource = None  # type: ignore[assignment]

RSS_SOURCE = "psutil" if _PROCESS is not None else "maxrss" if resource is not None else None
TRACE_HEADER = "X-Step-Trace-Id"
DEFAULT_TRACE_DIR = Path(__file__).resolve().parents[3] / "hpc" / "t2" / "traces"

_enabled = False
_trace_dir = DEFAULT_TRACE_DIR
_write_lock = threading.Lock()
_trace: contextvars.ContextVar[Trace | None] = contextvars.ContextVar("hpc_trace", default=None)
_current: contextvars.ContextVar[Step | None] = contextvars.ContextVar("hpc_step", default=None)


def _rss_kb() -> int | None:
    if _PROCESS is not None:
        return _PROCESS.memory_info().rss // 1024
    if resource is not None:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak // 1024 if sys.platform == "darwin" else peak  # bytes on macOS, KB on Linux
    return None


def _ms(ns: int) -> float:
    return round(ns / 1_000_000, 3)


# ---- configuration ------------------------------------------------------------------------


def configure(*, enabled: bool | None = None, trace_dir: str | Path | None = None) -> None:
    """Switch the profiler on or off and choose where traces go (startup, tests)."""
    global _enabled, _trace_dir
    if enabled is not None:
        _enabled = bool(enabled)
    if trace_dir is not None:
        _trace_dir = Path(trace_dir)


def enabled() -> bool:
    return _enabled


def trace_dir() -> Path:
    return _trace_dir


def _load_settings() -> None:
    try:
        from app.core.config import settings
    except Exception:  # pragma: no cover - the profiler must never stop the app from starting
        return
    configure(enabled=settings.hpc_step_profiling,
              trace_dir=settings.hpc_step_trace_dir or DEFAULT_TRACE_DIR)


# ---- records --------------------------------------------------------------------------------


class Trace:
    """Everything recorded for one request. Thread-safe: worker threads add steps to it."""

    __slots__ = ("trace_id", "path", "attrs", "totals", "steps", "started_at",
                 "_t0", "_cpu0", "_lock", "_ids")

    def __init__(self, path: str, trace_id: str | None = None, **attrs: Any) -> None:
        self.trace_id = trace_id or uuid.uuid4().hex
        self.path = path
        self.attrs: dict[str, Any] = attrs
        self.totals: dict[str, float] = {}
        self.steps: list[dict[str, Any]] = []
        self.started_at = datetime.now(UTC).isoformat(timespec="milliseconds")
        self._t0 = time.perf_counter_ns()
        self._cpu0 = time.process_time_ns()
        self._lock = threading.Lock()
        self._ids = 0

    def _next_id(self) -> int:
        with self._lock:
            self._ids += 1
            return self._ids

    def _add(self, record: dict[str, Any]) -> None:
        with self._lock:
            self.steps.append(record)

    def count(self, key: str, n: float = 1) -> None:
        with self._lock:
            self.totals[key] = self.totals.get(key, 0) + n

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            steps = sorted(self.steps, key=lambda s: (s["start_ms"], s["id"]))
            totals = dict(self.totals)
        wall_ms = _ms(time.perf_counter_ns() - self._t0)
        if "total_llm_ms" in totals:  # time outside model calls (0 when calls overlapped)
            totals["non_llm_ms"] = round(max(0.0, wall_ms - totals["total_llm_ms"]), 3)
        return {
            "trace_id": self.trace_id, "path": self.path, "started_at": self.started_at,
            "total_wall_ms": wall_ms,
            "process_cpu_ms": _ms(time.process_time_ns() - self._cpu0),
            "rss_source": RSS_SOURCE, "attrs": self.attrs, "totals": totals, "steps": steps,
        }


class Step:
    """One timed step. Use through ``step()``; ``set(**attrs)`` adds attributes while it runs."""

    __slots__ = ("name", "attrs", "id", "depth", "_trace", "_parent", "_owns", "_tokens",
                 "_t0", "_c0", "_r0")
    active = True  # a real step: build expensive attrs only ``if s.active``

    def __init__(self, name: str, attrs: dict[str, Any]) -> None:
        self.name = name
        self.attrs = attrs

    def set(self, **attrs: Any) -> None:
        self.attrs.update(attrs)

    def __enter__(self) -> Step:
        trace = _trace.get()
        self._owns = trace is None
        self._tokens: list[tuple[contextvars.ContextVar, contextvars.Token]] = []
        if trace is None:  # no request around us: this step is its own trace
            trace = Trace(self.name)
            self._tokens.append((_trace, _trace.set(trace)))
        parent = _current.get()
        if parent is not None and parent._trace is not trace:
            parent = None
        self._trace = trace
        self._parent = parent.id if parent is not None else None
        self.depth = parent.depth + 1 if parent is not None else 0
        self.id = trace._next_id()
        self._tokens.append((_current, _current.set(self)))
        self._r0 = _rss_kb()
        self._c0 = time.thread_time_ns()
        self._t0 = time.perf_counter_ns()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        t1 = time.perf_counter_ns()
        c1 = time.thread_time_ns()
        r1 = _rss_kb()
        trace = self._trace
        if exc_type is not None:
            self.attrs.setdefault("error", exc_type.__name__)
        trace._add({
            "id": self.id, "parent": self._parent, "depth": self.depth, "name": self.name,
            "start_ms": _ms(self._t0 - trace._t0), "wall_ms": _ms(t1 - self._t0),
            "cpu_ms": _ms(c1 - self._c0),
            "rss_delta_kb": (r1 - self._r0) if r1 is not None and self._r0 is not None else None,
            "thread": threading.current_thread().name, "attrs": self.attrs,
        })
        for var, token in reversed(self._tokens):
            var.reset(token)
        if self._owns:
            _flush(trace)
        return False  # never swallow the exception


class _NoopStep:
    """What ``step()`` returns when profiling is off: does nothing, as fast as possible."""

    __slots__ = ()
    name = None
    active = False  # profiling is off: skip computing attrs (arguments run even for a no-op)
    attrs: dict[str, Any] = {}

    def __enter__(self) -> _NoopStep:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def set(self, **attrs: Any) -> None:
        pass


NOOP = _NoopStep()


class _TraceScope:
    """``with trace(path):`` opens a request trace (or joins the one already open)."""

    __slots__ = ("_path", "_attrs", "_trace_id", "_trace", "_tokens")

    def __init__(self, path: str, trace_id: str | None, attrs: dict[str, Any]) -> None:
        self._path, self._trace_id, self._attrs = path, trace_id, attrs
        self._trace: Trace | None = None
        self._tokens: list[tuple[contextvars.ContextVar, contextvars.Token]] = []

    def __enter__(self) -> Trace | None:
        if not _enabled:
            return None
        if _trace.get() is not None:  # already inside a trace: join it
            return _trace.get()
        self._trace = Trace(self._path, self._trace_id, **self._attrs)
        self._tokens = [(_trace, _trace.set(self._trace)), (_current, _current.set(None))]
        return self._trace

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self._trace is None:
            return False
        if exc_type is not None:
            self._trace.attrs.setdefault("error", exc_type.__name__)
        for var, token in reversed(self._tokens):
            var.reset(token)
        _flush(self._trace)
        return False


# ---- public API -----------------------------------------------------------------------------


def step(name: str, **attrs: Any) -> Step | _NoopStep:
    """Time the ``with`` block as a step named ``name`` (a no-op when profiling is off)."""
    if not _enabled:
        return NOOP
    return Step(name, attrs)


def timed_step(name: str | None = None, **attrs: Any) -> Callable:
    """Decorator: every call of the function is a step (sync or async functions)."""

    def decorate(fn: Callable) -> Callable:
        label = name or fn.__qualname__
        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                if not _enabled:
                    return await fn(*args, **kwargs)
                with Step(label, dict(attrs)):
                    return await fn(*args, **kwargs)

            return async_wrapper

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not _enabled:
                return fn(*args, **kwargs)
            with Step(label, dict(attrs)):
                return fn(*args, **kwargs)

        return wrapper

    return decorate


def trace(path: str, *, trace_id: str | None = None, **attrs: Any) -> _TraceScope:
    """Open the trace of one request; its JSON line is written when the block ends."""
    return _TraceScope(path, trace_id, attrs)


def current_trace() -> Trace | None:
    return _trace.get() if _enabled else None


def current_trace_id() -> str | None:
    found = current_trace()
    return found.trace_id if found is not None else None


def annotate(**attrs: Any) -> None:
    """Add attributes to the step that is running now (nothing when off or outside a step)."""
    if _enabled:
        current = _current.get()
        if current is not None:
            current.attrs.update(attrs)


def count(key: str, n: float = 1, *, on_step: bool = False) -> None:
    """Add ``n`` to a per-request counter, e.g. ``count("db_round_trips")``. With ``on_step``
    the running step gets the same counter in its attrs (so the report can say which step made
    the DB round trips)."""
    if _enabled:
        found = _trace.get()
        if found is not None:
            found.count(key, n)
            if on_step:
                current = _current.get()
                if current is not None and current._trace is found:
                    current.attrs[key] = round(current.attrs.get(key, 0) + n, 3)


def set_path(path: str) -> None:
    """Rename the current trace (e.g. to ``chain.explain_match_v1``)."""
    found = current_trace()
    if found is not None:
        found.path = path


def in_context[F: Callable](fn: F) -> F:
    """``fn`` bound to a copy of the caller's context, for ``executor.submit(in_context(fn))``,
    so the worker's steps join the caller's trace. Make one per submit (a context can't be
    entered by two threads at once). Returns ``fn`` itself when profiling is off."""
    if not _enabled:
        return fn
    return functools.partial(contextvars.copy_context().run, fn)  # type: ignore[return-value]


# ---- sink -----------------------------------------------------------------------------------


def trace_file(day: datetime | None = None) -> Path:
    day = day or datetime.now(UTC)
    return _trace_dir / f"steps-{day:%Y%m%d}.jsonl"


def _flush(found: Trace) -> None:
    try:
        line = json.dumps(found.to_dict(), separators=(",", ":"), default=str)
        path = trace_file()
        with _write_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception as exc:  # profiling must never break a request
        logger.warning("hpc.steps trace not written: %s", type(exc).__name__)


_load_settings()
