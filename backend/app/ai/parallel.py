"""Run independent model calls at the same time (HPC Topic 2 P9, O2).

``ordered_map(fn, items, workers=…)`` calls ``fn(item)`` on a bounded thread pool and returns
the results **in the items' order**. A call that raises does not stop the others: its slot holds
the exception (``Failed``), so the caller decides what happens next, exactly as it would have in
a plain loop.

Only for work that touches no database session: SQLAlchemy sessions must not be shared across
threads. The callers keep their reads and writes on the request thread (see
``MatchExplanationService.explain_many``). Profiler steps made inside ``fn`` join the caller's
trace (``steps.in_context``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from app.observability import steps


@dataclass(frozen=True)
class Failed:
    """The exception one call raised."""

    error: BaseException


def ordered_map[T, R](fn: Callable[[T], R], items: Sequence[T], *, workers: int,
                      thread_name: str = "ai-parallel") -> list[R | Failed]:
    """``[fn(item) for item in items]`` on up to ``workers`` threads, order kept, each
    exception caught into ``Failed``. ``workers <= 1`` or one item: in this thread."""

    def safe(item: T) -> R | Failed:
        try:
            return fn(item)
        except Exception as exc:  # returned to the caller, which re-raises it in order
            return Failed(exc)

    if workers <= 1 or len(items) <= 1:
        return [safe(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(workers, len(items)),
                            thread_name_prefix=thread_name) as pool:
        futures = [pool.submit(steps.in_context(safe), item) for item in items]
        return [f.result() for f in futures]


def unwrap(result: Any) -> Any:
    """The value, or raise the call's exception."""
    if isinstance(result, Failed):
        raise result.error
    return result
