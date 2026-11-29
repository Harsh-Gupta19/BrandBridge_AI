"""Stage timings (seconds, items/s, peak RAM, free disk) and the free-disk floor."""

from __future__ import annotations

import resource
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

BYTES_PER_GB = 1024 ** 3
BYTES_PER_MB = 1024 ** 2


class DiskSpaceError(RuntimeError):
    """Writing would take free disk below the configured floor."""


def free_disk_gb(path: Path) -> float:
    """Free space, in GiB, on the volume holding `path`."""
    return shutil.disk_usage(Path(path)).free / BYTES_PER_GB


def require_free_disk(path: Path, min_free_gb: float, needed_bytes: int = 0,
                      free_gb: Callable[[Path], float] = free_disk_gb) -> float:
    """Return free GiB at `path`; raise DiskSpaceError if writing `needed_bytes` would pass the floor."""
    free = free_gb(path)
    if free - needed_bytes / BYTES_PER_GB < min_free_gb:
        raise DiskSpaceError(f"free disk {free:.2f} GiB; writing {needed_bytes / BYTES_PER_GB:.2f} GiB "
                             f"would pass the {min_free_gb:.1f} GiB floor")
    return free


def peak_rss_mb() -> float:
    """Peak resident memory of this process so far, in MiB (macOS reports bytes, Linux KiB)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / BYTES_PER_MB if sys.platform == "darwin" else peak / 1024


@dataclass
class StageTiming:
    """One timed stage; `items` may be set while the stage runs."""

    name: str
    items: int = 0
    seconds: float = 0.0
    items_per_second: float | None = None
    peak_rss_mb: float = 0.0
    free_disk_gb_start: float | None = None
    free_disk_gb_end: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """The timing as a JSON-ready dict, rounded for reading."""
        out = asdict(self)
        for key in ("seconds", "items_per_second", "peak_rss_mb", "free_disk_gb_start", "free_disk_gb_end"):
            if out[key] is not None:
                out[key] = round(out[key], 3)
        return out


@contextmanager
def stage(name: str, timings: list[StageTiming], *, disk_path: Path | None = None,
          clock: Callable[[], float] = time.perf_counter,
          free_gb: Callable[[Path], float] = free_disk_gb) -> Iterator[StageTiming]:
    """Time a stage and append its StageTiming to `timings` (also when the stage fails)."""
    timing = StageTiming(name=name)
    if disk_path is not None:
        timing.free_disk_gb_start = free_gb(disk_path)
    start = clock()
    try:
        yield timing
    finally:
        timing.seconds = clock() - start
        timing.items_per_second = timing.items / timing.seconds if timing.items and timing.seconds > 0 else None
        timing.peak_rss_mb = peak_rss_mb()
        if disk_path is not None:
            timing.free_disk_gb_end = free_gb(disk_path)
        timings.append(timing)
