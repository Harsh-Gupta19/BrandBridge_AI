"""Hybrid retrieval (docs/rag/README.md, Retrieval): E5 vector search + Postgres full-text
search, fused with reciprocal-rank fusion, inside an access scope enforced in SQL.

``Retriever.search(query, scope, k, mode)`` returns the top-k chunks and timings. Modes:
"hybrid" (default), "vector", "keyword". If the encoder is unavailable, a hybrid or vector
search falls back to keyword-only and says so (``fallback_keyword_only``).

HPC Topic 2 P9, O6 (both off by default, same results as without them):
- RAG_FUSED_SQL: a hybrid search runs its vector and keyword candidate queries and loads the
  top chunks in one statement (2 round trips instead of 5).
- RAG_RETRIEVAL_CACHE: a repeated question in the same scope returns the stored result
  without the question encoder or the candidate SQL. The key holds the question (spaces
  normalised), the scope, the retrieval settings and the scope's corpus version (one small
  query), so a new, changed or removed document, or a new campaign link, is a miss. Keyword
  fallbacks (encoder unavailable) are not stored.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.ai.rag.retrieve import RetrievedChunk, expand_neighbours, keyword_query, rrf_fuse
from app.ai.rag.scope import is_empty
from app.core.config import settings
from app.observability.steps import step
from app.repositories.chunk_search_repo import Candidate, ChunkRow, ChunkSearchRepository
from app.services.ttl_cache import TTLCache

logger = logging.getLogger(__name__)

Mode = Literal["hybrid", "vector", "keyword"]


class QueryEncoder(Protocol):
    def query(self, text: str) -> np.ndarray: ...


@dataclass
class SearchResult:
    chunks: list[RetrievedChunk]
    mode: Mode  # the mode actually used
    fallback_keyword_only: bool = False
    timings_ms: dict[str, float] = field(default_factory=dict)
    vector_candidates: list[Candidate] = field(default_factory=list)
    keyword_candidates: list[Candidate] = field(default_factory=list)
    cache_hit: bool = False  # O6: served by the retrieval cache


_retrieval_cache: TTLCache | None = None


def retrieval_cache() -> TTLCache:
    """The process-wide retrieval cache (O6)."""
    global _retrieval_cache
    if _retrieval_cache is None:
        _retrieval_cache = TTLCache(settings.rag_retrieval_cache_ttl_seconds)
    return _retrieval_cache


def clear_retrieval_cache() -> None:
    if _retrieval_cache is not None:
        _retrieval_cache.clear()


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


class Retriever:
    def __init__(
        self,
        db: Session,
        encoder: QueryEncoder | None,
        *,
        candidates: int | None = None,
        rrf_k: int | None = None,
        neighbours: bool | None = None,
        cache: TTLCache | None = None,
    ) -> None:
        self._repo = ChunkSearchRepository(db)
        self._encoder = encoder
        self.candidates = candidates if candidates is not None else settings.rag_candidates
        self.rrf_k = rrf_k if rrf_k is not None else settings.rag_rrf_k
        self.neighbours = neighbours if neighbours is not None else settings.rag_neighbours
        self._cache = cache

    def embed(self, query: str) -> np.ndarray | None:
        """The E5 "query: " vector, or None when the encoder is unavailable."""
        if self._encoder is None:
            return None
        try:
            return self._encoder.query(query)
        except Exception as exc:  # model files missing or unloadable
            logger.warning("rag.retrieve encoder unavailable (%s); keyword only",
                           type(exc).__name__)
            return None

    def search(
        self,
        query: str,
        scope: object,
        k: int | None = None,
        mode: Mode = "hybrid",
        *,
        qvec: np.ndarray | None = None,
    ) -> SearchResult:
        k = k if k is not None else settings.rag_top_k
        started = time.perf_counter()
        timings: dict[str, float] = {}
        if is_empty(scope) or not query.strip():
            return SearchResult([], mode, timings_ms={"total": _ms(started)})

        key = None
        if settings.rag_retrieval_cache and qvec is None:  # a caller's own vector: not cached
            t = time.perf_counter()
            with step("rag.retrieval_cache") as s:
                key = self.cache_key(query, scope, k, mode)
                cached = self._cache_store().get(key)
                s.set(cache_hit=cached is not None)
            if cached is not None:
                return replace(cached, cache_hit=True, timings_ms={
                    "retrieval_cache": _ms(t), "total": _ms(started)})
            timings["retrieval_cache"] = _ms(t)
        result = self._search(query, scope, k, mode, qvec, started, timings)
        if key is not None and not result.fallback_keyword_only:
            self._cache_store().set(key, replace(result, chunks=list(result.chunks),
                                                 timings_ms={}))
        return result

    def cache_key(self, query: str, scope: object, k: int, mode: Mode) -> str:
        """O6: (question with spaces normalised, scope, retrieval settings, corpus version).
        Case is kept: the E5 tokenizer is case-sensitive, so "Price" and "price" can
        retrieve differently."""
        parts = [" ".join(query.split()), repr(scope), str(k), mode, str(self.candidates),
                 str(self.rrf_k), str(self.neighbours),
                 str(getattr(self._encoder, "revision", None)),
                 self._repo.corpus_version(scope)]
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()

    def _cache_store(self) -> TTLCache:
        return self._cache if self._cache is not None else retrieval_cache()

    def _search(self, query: str, scope: object, k: int, mode: Mode,
                qvec: np.ndarray | None, started: float,
                timings: dict[str, float]) -> SearchResult:
        fallback = False
        if mode in ("hybrid", "vector") and qvec is None:
            t = time.perf_counter()
            with step("rag.encode_question") as s:
                qvec = self.embed(query)
                if s.active:
                    s.set(dims=len(qvec) if qvec is not None else None)
            timings["embed"] = _ms(t)
            if qvec is None:
                mode, fallback = "keyword", True

        vector: list[Candidate] = []
        keyword: list[Candidate] = []
        prefetched: dict | None = None
        if settings.rag_fused_sql and mode == "hybrid":
            t = time.perf_counter()
            with step("rag.sql_fused", candidates=self.candidates) as s:
                vector, keyword, prefetched = self._repo.fused_candidates(
                    qvec, keyword_query(query), scope, self.candidates, k=k, rrf_k=self.rrf_k)
                if s.active:
                    s.set(vector_rows=len(vector), keyword_rows=len(keyword))
            timings["sql_fused"] = _ms(t)
        elif mode in ("hybrid", "vector"):
            t = time.perf_counter()
            with step("rag.sql_vector", candidates=self.candidates) as s:
                vector = self._repo.vector_candidates(qvec, scope, self.candidates)
                if s.active:
                    s.set(rows=len(vector))
            timings["vector"] = _ms(t)
        if prefetched is None and mode in ("hybrid", "keyword"):
            t = time.perf_counter()
            with step("rag.sql_keyword", candidates=self.candidates) as s:
                keyword = self._repo.keyword_candidates(keyword_query(query), scope,
                                                        self.candidates)
                if s.active:
                    s.set(rows=len(keyword))
            timings["keyword"] = _ms(t)

        t = time.perf_counter()
        chunks = self.fuse(vector, keyword, k, prefetched=prefetched)
        timings["fuse"] = _ms(t)
        if self.neighbours and chunks:
            t = time.perf_counter()
            with step("rag.neighbours"):
                rows = self._repo.neighbours(_rows(chunks))
            extra = {cid: [_chunk(r, 0.0) for r in found] for cid, found in rows.items()}
            chunks = expand_neighbours(chunks, extra, limit=k)
            timings["neighbours"] = _ms(t)
        timings["total"] = _ms(started)
        return SearchResult(chunks, mode, fallback, timings, vector, keyword)

    def fuse(self, vector: list[Candidate], keyword: list[Candidate], k: int,
             *, candidates: int | None = None, rrf_k: int | None = None,
             prefetched: dict[UUID, ChunkRow] | None = None) -> list[RetrievedChunk]:
        """Fuse (already scoped) candidate lists into the top-k chunks. ``candidates`` and
        ``rrf_k`` override the instance settings (used by the evaluation sweeps).
        ``prefetched``: chunk rows already loaded (O6 fused SQL); only the rest are read."""
        n = candidates if candidates is not None else self.candidates
        vector, keyword = vector[:n], keyword[:n]
        lists = [ids for ids in ([c.chunk_id for c in vector], [c.chunk_id for c in keyword])
                 if ids]
        with step("rag.rrf", lists=len(lists)):
            fused = rrf_fuse(lists, k=rrf_k if rrf_k is not None else self.rrf_k)[:k]
        ids = [cid for cid, _ in fused]
        if prefetched is None:
            with step("rag.load_chunks", rows=len(fused)):
                rows = self._repo.chunks(ids)
        else:
            rows = {cid: prefetched[cid] for cid in ids if cid in prefetched}
            missing = [cid for cid in ids if cid not in rows]
            if missing:  # the SQL ranking and rrf_fuse disagreed: read what's missing
                with step("rag.load_chunks", rows=len(missing)):
                    rows.update(self._repo.chunks(missing))
        v = {c.chunk_id: c for c in vector}
        kw = {c.chunk_id: c for c in keyword}
        out = []
        for cid, score in fused:
            row = rows.get(cid)
            if row is None:
                continue
            out.append(_chunk(row, score, v.get(cid), kw.get(cid)))
        return out


def _chunk(row: ChunkRow, score: float, vector: Candidate | None = None,
           keyword: Candidate | None = None) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.chunk_id, document_id=row.document_id, title=row.title,
        section_title=row.section_title, page_from=row.page_from, page_to=row.page_to,
        text=row.text, fused_score=score,
        vector_rank=vector.rank if vector else None,
        vector_score=vector.score if vector else None,
        keyword_rank=keyword.rank if keyword else None,
    )


def _rows(chunks: list[RetrievedChunk]) -> list[ChunkRow]:
    return [ChunkRow(c.chunk_id, c.document_id, -1, c.title, c.section_title, c.page_from,
                     c.page_to, c.text) for c in chunks]
