"""Pipeline span timer for Topic 5 (HPC capstone): where does a flow spend its time?

    from hpc.profiling.spans import span, spanned, count_rows, llm_attempt, encode_call, mark_idle

    with span("campaign.generate", campaign_id=str(cid)):
        with span("campaign.generate.load_facts"):
            ...
            count_rows(len(facts))

    @spanned("campaign.parse")
    def parse_brief(...): ...

Off by default. Only PIPELINE_TIMERS=1 turns it on; otherwise span() returns one shared no-op
context manager and @spanned calls the function straight through (measured cost: see
hpc/t5/reports/P2_spans.md, target < 5 us per span).

When on, every span writes one JSON line to profiles/spans/<run_id>.jsonl (a child process
writes <run_id>.<pid>.jsonl; the run id is passed down in PIPELINE_RUN_ID). Fields, units in the
name: wall_s, self_s (wall minus the children's wall), cpu_s (process CPU, all threads),
rss_mb / d_rss_mb (resident set at exit / change since entry), sql_n / sql_ms, rows, llm_n /
llm_ms, enc_n / enc_texts / enc_ms, idle_s, attrs. sql_*, llm_*, enc_* and idle_s are inclusive
(added to every open span of the current nesting chain); rows is added to the innermost span only.
Times are stored with 6 decimals (microseconds). The first line of each file is a "meta" record
with the clock resolutions: Windows reports process_time() resolution as 1e-07 s but the counter
ticks every 15.625 ms, so the measured tick is recorded too and cpu_low_precision is set when
either is above 1 ms.

PIPELINE_PROFILE=<span name> also runs that span under pyinstrument and writes
profiles/pyinstrument/<span>_<run_id>.html (the span gets attrs.profiled=true: its times include
the profiler's overhead).

Never put secrets, emails or row values in attrs: they are written to disk as they are.
"""

from __future__ import annotations

import atexit
import contextvars
import functools
import hashlib
import itertools
import json
import os
import platform
import re
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self, TypeVar

REPO_ROOT = Path(__file__).resolve().parents[2]
LOW_PRECISION_S = 1e-3
_F = TypeVar("_F", bound=Callable[..., Any])

_enabled = os.environ.get("PIPELINE_TIMERS") == "1"
_profile_span = os.environ.get("PIPELINE_PROFILE") or None
_out_dir = Path(os.environ.get("PIPELINE_PROFILES_DIR") or REPO_ROOT / "profiles")
_current: contextvars.ContextVar[_Span | None] = contextvars.ContextVar("pipeline_span",
                                                                         default=None)
_lock = threading.Lock()
_buffer: list[dict[str, Any]] = []
_ids = itertools.count(1)
_meta_written: set[Path] = set()
_profiler_active = False
_sql_installed = False


# ---------------------------------------------------------------- configuration

def enabled() -> bool:
    return _enabled


def configure(*, enabled: bool | None = None, out_dir: str | Path | None = None,
              profile_span: str | None = "", run_id: str | None = None) -> None:
    """Change settings at run time (tests, demos). profile_span="" keeps the current value."""
    global _enabled, _out_dir, _profile_span
    flush()
    if out_dir is not None:
        _out_dir = Path(out_dir)
    if profile_span != "":
        _profile_span = profile_span
    if run_id is not None:
        os.environ["PIPELINE_RUN_ID"] = run_id
        os.environ["PIPELINE_RUN_PID"] = str(os.getpid())
    if enabled is not None:
        _enabled = enabled
    if _enabled:
        instrument_sqlalchemy()


def new_run_id(prefix: str = "run") -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}-{stamp}-{os.urandom(2).hex()}"


def run_id() -> str:
    """This run's id: PIPELINE_RUN_ID if set (inherited by child processes), else a new one."""
    rid = os.environ.get("PIPELINE_RUN_ID")
    if not rid:
        rid = new_run_id()
        os.environ["PIPELINE_RUN_ID"] = rid
        os.environ["PIPELINE_RUN_PID"] = str(os.getpid())
    return rid


def spans_path(rid: str | None = None) -> Path:
    rid = rid or run_id()
    owner = os.environ.get("PIPELINE_RUN_PID")
    name = f"{rid}.jsonl" if owner in (None, str(os.getpid())) else f"{rid}.{os.getpid()}.jsonl"
    return _out_dir / "spans" / name


# ---------------------------------------------------------------- measurements

try:  # psutil is a dev-only dependency (hpc/t5/requirements-t5.txt)
    import psutil

    _proc = psutil.Process()

    def _rss_mb() -> float | None:
        return _proc.memory_info().rss / 1048576
except ImportError:  # pragma: no cover - depends on the environment
    def _rss_mb() -> float | None:
        try:
            import resource
        except ImportError:
            return None
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak / (1048576 if sys.platform == "darwin" else 1024)  # peak, not current


def measured_process_time_tick(limit_s: float = 0.1) -> float | None:
    """Smallest step process_time() actually makes (busy-waits until it moves, <= limit_s)."""
    start = time.process_time()
    deadline = time.perf_counter() + limit_s
    while time.perf_counter() < deadline:
        now = time.process_time()
        if now != start:
            return now - start
    return None


def _env_lock_hash() -> str:
    """sha256 over the sorted name==version list of the running interpreter's packages."""
    from importlib import metadata

    pins = sorted({f"{(d.metadata['Name'] or '').lower()}=={d.version}"
                   for d in metadata.distributions()})
    return hashlib.sha256("\n".join(pins).encode()).hexdigest()


def _cpu_model() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                 r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def run_metadata(rid: str) -> dict[str, Any]:
    reported = time.get_clock_info("process_time").resolution
    tick = measured_process_time_tick()
    cores_physical = None
    try:
        cores_physical = psutil.cpu_count(logical=False)  # type: ignore[name-defined]
    except NameError:
        pass
    return {
        "type": "meta", "run_id": rid, "pid": os.getpid(), "ppid": os.getppid(),
        "started_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(), "os": f"{platform.system()} {platform.release()}",
        "cpu_model": _cpu_model(), "cores_logical": os.cpu_count(),
        "cores_physical": cores_physical,
        "process_time_resolution_s": reported,
        "process_time_tick_measured_s": None if tick is None else round(tick, 6),
        "perf_counter_resolution_s": time.get_clock_info("perf_counter").resolution,
        "cpu_low_precision": reported > LOW_PRECISION_S
        or (tick is not None and tick > LOW_PRECISION_S),
        "env_lock_hash": _env_lock_hash(),
        "profile_span": _profile_span,
    }


# ---------------------------------------------------------------- spans

class _Span:
    __slots__ = ("attrs", "child_wall", "cpu0", "enc_ms", "enc_n", "enc_texts", "flow",
                 "idle_s", "llm", "llm_ms", "llm_n", "name", "parent", "perf0", "profiler",
                 "rows", "rss0", "span_id", "sql_ms", "sql_n", "token", "ts0")

    def __init__(self, name: str, attrs: dict[str, Any]) -> None:
        self.name = name
        self.attrs = attrs
        self.parent: _Span | None = None
        self.child_wall = 0.0
        self.sql_n = self.rows = self.llm_n = self.enc_n = self.enc_texts = 0
        self.sql_ms = self.llm_ms = self.enc_ms = self.idle_s = 0.0
        self.llm: dict[str, int] = {}
        self.profiler = None

    def __enter__(self) -> Self:
        global _profiler_active
        self.parent = _current.get()
        self.flow = str(self.attrs.pop("flow", None)
                        or (self.parent.flow if self.parent else self.name.split(".", 1)[0]))
        self.span_id = f"{os.getpid()}:{next(_ids)}"
        if _profile_span == self.name and not _profiler_active:
            try:
                from pyinstrument import Profiler

                self.profiler = Profiler(interval=0.001)
                self.profiler.start()
                _profiler_active = True
                self.attrs["profiled"] = True
            except ImportError:
                self.attrs["profiled"] = "pyinstrument missing"
        self.token = _current.set(self)
        self.rss0 = _rss_mb()
        self.ts0 = time.time()
        self.cpu0 = time.process_time()
        self.perf0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        global _profiler_active
        wall = time.perf_counter() - self.perf0
        cpu = time.process_time() - self.cpu0
        rss = _rss_mb()
        _current.reset(self.token)
        if self.profiler is not None:
            self.profiler.stop()
            _profiler_active = False
            _write_profile(self.profiler, self.name)
        if self.parent is not None:
            self.parent.child_wall += wall
        if exc_type is not None:
            self.attrs["error"] = exc_type.__name__
        parent = self.parent
        record = {
            "type": "span", "run_id": run_id(), "flow": self.flow, "span": self.name,
            "span_id": self.span_id,
            "parent": parent.name if parent else os.environ.get("PIPELINE_PARENT_SPAN"),
            "parent_id": parent.span_id if parent else os.environ.get("PIPELINE_PARENT_SPAN_ID"),
            "depth": _depth(self), "pid": os.getpid(), "ts_start": round(self.ts0, 6),
            "wall_s": round(wall, 6), "self_s": round(max(wall - self.child_wall, 0.0), 6),
            "cpu_s": round(cpu, 6),
            "rss_mb": None if rss is None else round(rss, 3),
            "d_rss_mb": None if rss is None or self.rss0 is None else round(rss - self.rss0, 3),
            "sql_n": self.sql_n, "sql_ms": round(self.sql_ms, 6), "rows": self.rows,
            "llm_n": self.llm_n, "llm_ms": round(self.llm_ms, 6), "llm": self.llm or None,
            "enc_n": self.enc_n, "enc_texts": self.enc_texts, "enc_ms": round(self.enc_ms, 6),
            "idle_s": round(self.idle_s, 6), "attrs": self.attrs,
        }
        with _lock:
            _buffer.append(record)
        if parent is None:
            flush()

    def set(self, **attrs: Any) -> None:
        """Add attributes after entry, e.g. sp.set(n_creators=len(pool))."""
        self.attrs.update(attrs)


class _NoSpan:
    __slots__ = ()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def set(self, **attrs: Any) -> None:
        return None


_NO_SPAN = _NoSpan()


def _depth(sp: _Span) -> int:
    depth, node = 0, sp.parent
    while node is not None:
        depth, node = depth + 1, node.parent
    return depth


def span(name: str, **attrs: Any) -> _Span | _NoSpan:
    """Time a block. Disabled: returns a shared no-op (no allocation beyond the kwargs)."""
    if not _enabled:
        return _NO_SPAN
    return _Span(name, attrs)


def spanned(name: str | None = None, **attrs: Any) -> Callable[[_F], _F]:
    """Decorator form of span(). The enabled check happens per call, so PIPELINE_TIMERS can be
    switched with configure() after import. Works for plain and async functions."""
    def decorate(fn: _F) -> _F:
        label = name or f"{fn.__module__}.{fn.__qualname__}"
        if _is_coroutine(fn):
            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                if not _enabled:
                    return await fn(*args, **kwargs)
                with _Span(label, dict(attrs)):
                    return await fn(*args, **kwargs)
            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not _enabled:
                return fn(*args, **kwargs)
            with _Span(label, dict(attrs)):
                return fn(*args, **kwargs)
        return wrapper  # type: ignore[return-value]
    return decorate


def _is_coroutine(fn: Callable[..., Any]) -> bool:
    import inspect

    return inspect.iscoroutinefunction(fn)


def current() -> _Span | _NoSpan:
    """The innermost open span (a no-op object when none is open or timers are off)."""
    return (_current.get() if _enabled else None) or _NO_SPAN


def _chain() -> list[_Span]:
    out, node = [], _current.get()
    while node is not None:
        out.append(node)
        node = node.parent
    return out


# ---------------------------------------------------------------- helpers

def count_rows(n: int) -> None:
    """Rows produced or handled by the innermost span (not rolled up to parents)."""
    if _enabled and (sp := _current.get()) is not None:
        sp.rows += int(n)


def llm_attempt(provider: str, attempt: int, ms: float, outcome: str) -> None:
    """One LLM HTTP attempt (retries count separately), e.g. ("groq", 1, 1850.0, "ok")."""
    if not _enabled:
        return
    key = f"{provider}:{outcome}"
    for sp in _chain():
        sp.llm_n += 1
        sp.llm_ms += ms
        sp.llm[key] = sp.llm.get(key, 0) + 1
        if attempt > 1:
            sp.llm["retries"] = sp.llm.get("retries", 0) + 1


def encode_call(n_texts: int, ms: float) -> None:
    """One encoder batch of n_texts texts that took ms milliseconds."""
    if not _enabled:
        return
    for sp in _chain():
        sp.enc_n += 1
        sp.enc_texts += int(n_texts)
        sp.enc_ms += ms


def mark_idle(seconds: float) -> None:
    """Time spent waiting (sleep, backoff, queue) inside the open spans."""
    if not _enabled:
        return
    for sp in _chain():
        sp.idle_s += seconds


# ---------------------------------------------------------------- SQLAlchemy

def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    if _enabled and _current.get() is not None:
        conn.info.setdefault("_t5_sql_t0", []).append(time.perf_counter())


def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    stack = conn.info.get("_t5_sql_t0")
    if not stack:
        return
    ms = (time.perf_counter() - stack.pop()) * 1000.0
    for sp in _chain():
        sp.sql_n += 1
        sp.sql_ms += ms


def instrument_sqlalchemy() -> bool:
    """Count every cursor execution of every Engine (an executemany counts once)."""
    global _sql_installed
    if _sql_installed:
        return True
    try:
        from sqlalchemy import event
        from sqlalchemy.engine import Engine
    except ImportError:
        return False
    event.listen(Engine, "before_cursor_execute", _before_cursor_execute)
    event.listen(Engine, "after_cursor_execute", _after_cursor_execute)
    _sql_installed = True
    return True


# ---------------------------------------------------------------- output

def flush() -> Path | None:
    """Write buffered spans (called when a root span closes and at exit)."""
    with _lock:
        if not _buffer:
            return None
        records = list(_buffer)
        _buffer.clear()
    path = spans_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        if path not in _meta_written and not (path.exists() and path.stat().st_size):
            fh.write(json.dumps(run_metadata(run_id())) + "\n")
        _meta_written.add(path)
        for record in records:
            fh.write(json.dumps(record, default=str) + "\n")
    return path


def _write_profile(profiler: Any, name: str) -> None:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
    out = _out_dir / "pyinstrument" / f"{safe}_{run_id()}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(profiler.output_html(), encoding="utf-8")


def format_duration(seconds: float | None) -> str:
    """'2.35 ms' under one second, '1.85 s' otherwise; '-' for None."""
    if seconds is None:
        return "-"
    if abs(seconds) < 1.0:
        return f"{seconds * 1000.0:.2f} ms"
    return f"{seconds:.2f} s"


atexit.register(flush)
if _enabled:
    instrument_sqlalchemy()
