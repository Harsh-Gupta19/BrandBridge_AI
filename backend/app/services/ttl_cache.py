"""In-process LRU cache with a time-to-live (one per worker process).

Used by the RAG answer cache, the retrieval cache (HPC Topic 2 P9, O6) and the match
explanation cache. Locked, because sync FastAPI endpoints run on a thread pool.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

CACHE_SIZE = 1000


class TTLCache:
    """In-process LRU cache with a time-to-live (one per worker process)."""

    def __init__(self, ttl_seconds: int, size: int = CACHE_SIZE,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl, self._size, self._clock = ttl_seconds, size, clock
        self._items: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            stored_at, value = item
            if self._clock() - stored_at > self._ttl:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._items[key] = (self._clock(), value)
            self._items.move_to_end(key)
            while len(self._items) > self._size:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
