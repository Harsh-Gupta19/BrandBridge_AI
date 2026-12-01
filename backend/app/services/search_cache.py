"""In-process search corpus cache (HPC Topic 8, E1; PERF_SEARCH_CORPUS_CACHE, off by default).

Without it every ``GET /search`` reads the whole corpus from the database (every public brand,
published campaign and discoverable creator, with up to 10 captions per creator: ~46k rows),
loads every current vector, and normalises every document's text for keyword scoring. The
corpus changes only when something is saved, so this keeps, per audience (creator view or brand
view) and fallback mode, the documents, the (n, 384) float32 matrix, the missing-vector set,
the corpus version and each document's keyword tokens. A search then costs one query encode,
one matrix-vector product and the ranking.

Freshness:
- ``invalidate()`` (called by app/services/search_refresh.py after every brand, campaign or
  creator save in this process) bumps a version counter, so the next search rebuilds;
- an entry older than PERF_SEARCH_CORPUS_TTL_S is rebuilt, which bounds how stale the cache can
  be after a change made by another process (a second worker, a script, another backend);
- a build that fails (e.g. SearchIndexUnavailable) is never cached.

Concurrency: one build at a time per key; requests arriving during a build wait for it and use
its result instead of starting their own (no thundering herd). Entries are immutable once built.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from app.schemas.search import SearchDocument


@dataclass(frozen=True)
class CorpusEntry:
    docs: list[SearchDocument]
    matrix: np.ndarray
    missing: frozenset[int]
    version: str
    words: list[frozenset[str]]      # \w+ tokens of normalised title + text, per document
    titles: list[str]                # normalised titles, per document
    built_at: float
    generation: int


def keyword_tokens(normalise: Callable[[str], str], doc: SearchDocument) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", normalise(f"{doc.title}\n{doc.text}")))


class SearchCorpusCache:
    def __init__(self, ttl_s: float, clock: Callable[[], float] = time.monotonic):
        self.ttl_s = ttl_s
        self._clock = clock
        self._entries: dict[tuple, CorpusEntry] = {}
        self._locks: dict[tuple, threading.Lock] = {}
        self._guard = threading.Lock()
        self._generation = 0
        self.hits = self.misses = 0

    def invalidate(self) -> None:
        with self._guard:
            self._generation += 1

    def _fresh(self, entry: CorpusEntry | None) -> bool:
        return (entry is not None and entry.generation == self._generation
                and self._clock() - entry.built_at < self.ttl_s)

    def get(self, key: tuple, build: Callable[[], CorpusEntry]) -> tuple[CorpusEntry, bool]:
        """The entry for ``key`` and whether it came from the cache. ``build`` must return a
        CorpusEntry (``generation``/``built_at`` are overwritten here)."""
        entry = self._entries.get(key)
        if self._fresh(entry):
            self.hits += 1
            return entry, True
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            entry = self._entries.get(key)
            if self._fresh(entry):  # another thread built it while we waited
                self.hits += 1
                return entry, True
            generation = self._generation  # read before building: a save during the build
            built = build()                # leaves this entry stale, not falsely fresh
            entry = CorpusEntry(**{**built.__dict__, "generation": generation,
                                   "built_at": self._clock()})
            self._entries[key] = entry
            self.misses += 1
            return entry, False


_cache: SearchCorpusCache | None = None
_cache_lock = threading.Lock()


def corpus_cache() -> SearchCorpusCache | None:
    """The process's cache when PERF_SEARCH_CORPUS_CACHE is on, else None."""
    from app.core.config import settings

    if not settings.perf_search_corpus_cache:
        return None
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = SearchCorpusCache(settings.perf_search_corpus_ttl_s)
        return _cache


def invalidate() -> None:
    """A search source changed in this process: the next search rebuilds its corpus."""
    if _cache is not None:
        _cache.invalidate()
