"""Hybrid retrieval (docs/rag/README.md, Retrieval): E5 vector search + Postgres full-text
search, fused with reciprocal-rank fusion, inside an access scope enforced in SQL.

``Retriever.search(query, scope, k, mode)`` returns the top-k chunks and timings. Modes:
"hybrid" (default), "vector", "keyword". If the encoder is unavailable, a hybrid or vector
search falls back to keyword-only and says so (``fallback_keyword_only``).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Literal, Protocol

import numpy as np
from sqlalchemy.orm import Session

from app.ai.rag.retrieve import RetrievedChunk, expand_neighbours, keyword_query, rrf_fuse
from app.ai.rag.scope import is_empty
from app.core.config import settings
from app.repositories.chunk_search_repo import Candidate, ChunkRow, ChunkSearchRepository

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
    ) -> None:
        self._repo = ChunkSearchRepository(db)
        self._encoder = encoder
        self.candidates = candidates if candidates is not None else settings.rag_candidates
        self.rrf_k = rrf_k if rrf_k is not None else settings.rag_rrf_k
        self.neighbours = neighbours if neighbours is not None else settings.rag_neighbours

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

        fallback = False
        if mode in ("hybrid", "vector") and qvec is None:
            t = time.perf_counter()
            qvec = self.embed(query)
            timings["embed"] = _ms(t)
            if qvec is None:
                mode, fallback = "keyword", True

        vector: list[Candidate] = []
        keyword: list[Candidate] = []
        if mode in ("hybrid", "vector"):
            t = time.perf_counter()
            vector = self._repo.vector_candidates(qvec, scope, self.candidates)
            timings["vector"] = _ms(t)
        if mode in ("hybrid", "keyword"):
            t = time.perf_counter()
            keyword = self._repo.keyword_candidates(keyword_query(query), scope,
                                                    self.candidates)
            timings["keyword"] = _ms(t)

        t = time.perf_counter()
        chunks = self.fuse(vector, keyword, k)
        timings["fuse"] = _ms(t)
        if self.neighbours and chunks:
            t = time.perf_counter()
            rows = self._repo.neighbours(_rows(chunks))
            extra = {cid: [_chunk(r, 0.0) for r in found] for cid, found in rows.items()}
            chunks = expand_neighbours(chunks, extra, limit=k)
            timings["neighbours"] = _ms(t)
        timings["total"] = _ms(started)
        return SearchResult(chunks, mode, fallback, timings, vector, keyword)

    def fuse(self, vector: list[Candidate], keyword: list[Candidate], k: int,
             *, candidates: int | None = None, rrf_k: int | None = None
             ) -> list[RetrievedChunk]:
        """Fuse (already scoped) candidate lists into the top-k chunks. ``candidates`` and
        ``rrf_k`` override the instance settings (used by the evaluation sweeps)."""
        n = candidates if candidates is not None else self.candidates
        vector, keyword = vector[:n], keyword[:n]
        lists = [ids for ids in ([c.chunk_id for c in vector], [c.chunk_id for c in keyword])
                 if ids]
        fused = rrf_fuse(lists, k=rrf_k if rrf_k is not None else self.rrf_k)[:k]
        rows = self._repo.chunks([cid for cid, _ in fused])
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
