"""Optional stage timers for performance work (hpc/profiling).

``span(name)`` times a block when PIPELINE_TIMERS=1 and the repository's hpc/ package is
importable (the profiling harness puts it on the path). Otherwise, including in the backend
image, it is a shared no-op: nothing is measured, imported or written.
"""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from typing import Any

_NOOP = nullcontext()

try:
    from hpc.profiling.spans import span as _span
except ImportError:  # the backend image ships without hpc/
    _span = None


def span(name: str, **attrs: Any) -> AbstractContextManager[Any]:
    return _NOOP if _span is None else _span(name, **attrs)
