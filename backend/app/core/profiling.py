"""Optional stage timers for performance work (hpc/profiling).

``span(name)`` times a block when PIPELINE_TIMERS=1 and the repository's hpc/ package is
importable (the profiling harness puts it on the path). Otherwise, including in the backend
image, it is a shared no-op: nothing is measured, imported or written.

``stage_clock(sp)`` gives a loop sub-timers without a span per item: each ``lap(bucket)`` adds the
time since the previous lap to that bucket, and the totals become attrs of ``sp`` (``<bucket>_s``
and ``<bucket>_n``). It yields None unless timers are on, so a loop only pays an ``is None`` test.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any

_NOOP = nullcontext()

try:
    from hpc.profiling.spans import enabled as _enabled
    from hpc.profiling.spans import span as _span
except ImportError:  # the backend image ships without hpc/
    _span = None
    _enabled = None


def span(name: str, **attrs: Any) -> AbstractContextManager[Any]:
    return _NOOP if _span is None else _span(name, **attrs)


class StageClock:
    """Seconds summed per bucket between laps. ``time.perf_counter`` is looked up on each call
    (not bound at import) so the profiling harness's real-timer restore under freezegun applies."""

    __slots__ = ("_last", "counts", "totals")

    def __init__(self) -> None:
        self.totals: dict[str, float] = {}
        self.counts: dict[str, int] = {}
        self._last = time.perf_counter()

    def lap(self, bucket: str) -> None:
        now = time.perf_counter()
        self.totals[bucket] = self.totals.get(bucket, 0.0) + (now - self._last)
        self.counts[bucket] = self.counts.get(bucket, 0) + 1
        self._last = now

    def attrs(self) -> dict[str, float | int]:
        out: dict[str, float | int] = {}
        for bucket, seconds in self.totals.items():
            out[f"{bucket}_s"] = round(seconds, 6)
            out[f"{bucket}_n"] = self.counts[bucket]
        return out


@contextmanager
def stage_clock(sp: Any) -> Iterator[StageClock | None]:
    if sp is None or _enabled is None or not _enabled():
        yield None
        return
    clock = StageClock()
    try:
        yield clock
    finally:
        sp.set(**clock.attrs())
