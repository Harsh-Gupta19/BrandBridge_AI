"""Candidate retrieval over document_chunks (PostgreSQL + pgvector), scoped IN SQL.

Every query joins through ``scoped_documents`` (``_scope_sql``): READY documents the scope
may see. Nothing is filtered after retrieval, so a caller never receives another brand's
chunks or an INTERNAL document it may not see.

- ``vector_candidates``: cosine distance (``<=>``) on the HNSW index; score = 1 - distance.
  ``hnsw.iterative_scan`` is on so a filtered index scan still fills ``n`` rows.
- ``keyword_candidates``: ``websearch_to_tsquery('simple', …)`` against the generated
  ``tsv`` column (same 'simple' config as migration 0017), ranked with ``ts_rank_cd``.

Both leave out chunks marked ``provenance = AI_SAMPLE`` (app/ai/rag/samples.py) unless the
scope's ``include_ai_samples`` is True (``_sample_filter``), so with
RAG_SAMPLE_GUIDELINES_ENABLED off no path can return them.

Layer rule: SQL only; never commits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai.rag.samples import FILENAME_PREFIX as SAMPLE_FILENAME_PREFIX
from app.ai.rag.samples import PROVENANCE as SAMPLE_PROVENANCE
from app.ai.rag.scope import BrandScope, CreatorScope, GlobalScope, is_empty

TS_CONFIG = "simple"  # must match the tsv generation in 0017_rag_documents
# A chunk that is not an AI sample (no provenance, or another one).
NOT_A_SAMPLE = f"(c.metadata ->> 'provenance') IS DISTINCT FROM '{SAMPLE_PROVENANCE}'"
# ``documents d`` is an AI sample guideline: brand-wide GUIDELINE with the loader's filename and
# AI_SAMPLE chunks (app/ai/rag/samples.py). Needs ``sample_params()``. Also used by
# knowledge_campaigns_repo for the B15 side card.
SAMPLE_DOCUMENT = (
    "(d.document_type = 'GUIDELINE' AND d.product_id IS NULL AND d.campaign_id IS NULL "
    "AND d.filename LIKE :sample_filename AND EXISTS (SELECT 1 FROM document_chunks k "
    "WHERE k.document_id = d.id AND k.metadata ->> 'provenance' = :sample_provenance))"
)


def sample_params() -> dict[str, str]:
    return {"sample_filename": f"{SAMPLE_FILENAME_PREFIX}%",
            "sample_provenance": SAMPLE_PROVENANCE}

LINKED_CAMPAIGNS = """
    SELECT p.campaign_id FROM proposals p
     WHERE p.creator_profile_id = :creator_id
       AND p.status NOT IN ('WITHDRAWN', 'REJECTED')
       AND NOT (p.status = 'DRAFT' AND p.initiated_by = 'BRAND')
    UNION
    SELECT c.campaign_id FROM collaborations c
     WHERE c.creator_id = :creator_id AND c.status <> 'CANCELLED'
    UNION
    SELECT m.campaign_id FROM match_scores m
     WHERE m.creator_id = :creator_id AND m.eligibility_status = 'PASS'
"""


@dataclass(frozen=True)
class Candidate:
    chunk_id: UUID
    document_id: UUID
    rank: int  # 1-based
    score: float  # vector: cosine similarity; keyword: ts_rank_cd


@dataclass(frozen=True)
class ChunkRow:
    chunk_id: UUID
    document_id: UUID
    chunk_index: int
    title: str
    section_title: str | None
    page_from: int | None
    page_to: int | None
    text: str
    # Filled by ``chunks`` only (the public answer): the chunk's metadata provenance and the
    # name of the brand that owns its document.
    provenance: str | None = None
    brand_name: str | None = None


def _sample_filter(scope: Any) -> str:
    """The extra WHERE condition on ``document_chunks c`` for this scope ("" = none)."""
    return "" if getattr(scope, "include_ai_samples", False) else f"AND {NOT_A_SAMPLE}"


def _scope_sql(scope: Any) -> tuple[str, dict[str, Any]]:
    """``scoped_documents`` CTE body and its parameters.

    Without ``include_ai_samples`` this is exactly the rule documented in app/ai/rag/scope.py.
    With it (RAG_SAMPLE_GUIDELINES_ENABLED), AI sample guidelines (brand-wide, so no product
    and no campaign) are added, and only they: a creator gets the sample of a brand they have
    a linked campaign of; a product narrowing keeps that product's brand's sample; and
    ``sample_brand_id`` (the campaign asked about) pins samples to that one brand. Product
    sheets and every other document are scoped exactly as without the flag."""
    samples = bool(getattr(scope, "include_ai_samples", False))
    where = ["d.ingest_status = 'READY'"]
    params: dict[str, Any] = sample_params() if samples else {}
    if isinstance(scope, BrandScope):
        where.append("d.brand_profile_id = :brand_id")
        params["brand_id"] = scope.brand_profile_id
    elif isinstance(scope, CreatorScope):
        where.append("d.visibility = 'SHARED_WITH_CREATORS'")
        linked = (
            "d.product_id IN (SELECT cp.product_id FROM campaigns cp "
            f"WHERE cp.product_id IS NOT NULL AND cp.id IN ({LINKED_CAMPAIGNS})) "
            f"OR d.campaign_id IN ({LINKED_CAMPAIGNS})"
        )
        if samples:
            linked += (f" OR ({SAMPLE_DOCUMENT} AND d.brand_profile_id IN (SELECT "
                       f"cs.brand_profile_id FROM campaigns cs WHERE cs.id IN "
                       f"({LINKED_CAMPAIGNS})))")
        where.append(f"({linked})")
        params["creator_id"] = scope.creator_id
    elif not isinstance(scope, GlobalScope):
        raise TypeError(f"unknown scope {type(scope).__name__}")
    if scope.product_id is not None:
        where.append(f"(d.product_id = :product_id OR {SAMPLE_DOCUMENT})" if samples
                     else "d.product_id = :product_id")
        params["product_id"] = scope.product_id
    pin = getattr(scope, "sample_brand_id", None)
    if samples and (pin is not None or scope.product_id is not None):
        brand = (":sample_brand_id" if pin is not None
                 else "(SELECT bp.brand_id FROM brand_products bp WHERE bp.id = :product_id)")
        where.append(f"(NOT {SAMPLE_DOCUMENT} OR d.brand_profile_id = {brand})")
        if pin is not None:
            params["sample_brand_id"] = pin
    if scope.document_type is not None:
        where.append("d.document_type = :document_type")
        params["document_type"] = scope.document_type
    return "SELECT d.id FROM documents d WHERE " + " AND ".join(where), params


def _vector_literal(vector: Any) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in vector) + "]"


class ChunkSearchRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def vector_candidates(self, qvec: Any, scope: Any, n: int) -> list[Candidate]:
        if is_empty(scope) or n <= 0:
            return []
        scoped, params = _scope_sql(scope)
        # A filtered HNSW scan keeps going until it has n rows (pgvector >= 0.8).
        self._db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        self._db.execute(text(f"SET LOCAL hnsw.ef_search = {max(40, 2 * int(n))}"))
        rows = self._db.execute(text(f"""
            WITH scoped_documents AS ({scoped})
            SELECT c.id, c.document_id, c.embedding <=> CAST(:qvec AS vector) AS distance
              FROM document_chunks c
             WHERE c.document_id IN (SELECT id FROM scoped_documents)
               AND c.embedding IS NOT NULL
               {_sample_filter(scope)}
             ORDER BY distance
             LIMIT :n
        """), {**params, "qvec": _vector_literal(qvec), "n": int(n)}).all()
        rows = sorted(rows, key=lambda r: (r.distance, str(r.id)))  # relaxed_order -> exact
        return [Candidate(r.id, r.document_id, i, 1.0 - float(r.distance))
                for i, r in enumerate(rows, start=1)]

    def keyword_candidates(self, query: str, scope: Any, n: int) -> list[Candidate]:
        """``query`` is a websearch string, e.g. "price or box or hashtag"."""
        if is_empty(scope) or n <= 0 or not query.strip():
            return []
        scoped, params = _scope_sql(scope)
        rows = self._db.execute(text(f"""
            WITH scoped_documents AS ({scoped}),
                 q AS (SELECT websearch_to_tsquery('{TS_CONFIG}', :query) AS query)
            SELECT c.id, c.document_id, ts_rank_cd(c.tsv, q.query) AS rank
              FROM document_chunks c, q
             WHERE c.tsv @@ q.query
               AND c.document_id IN (SELECT id FROM scoped_documents)
               {_sample_filter(scope)}
             ORDER BY rank DESC, c.id
             LIMIT :n
        """), {**params, "query": query, "n": int(n)}).all()
        return [Candidate(r.id, r.document_id, i, float(r.rank))
                for i, r in enumerate(rows, start=1)]

    def fused_candidates(self, qvec: Any, query: str, scope: Any, n: int, *, k: int,
                         rrf_k: int) -> tuple[list[Candidate], list[Candidate],
                                              dict[UUID, ChunkRow]]:
        """HPC Topic 2 P9 (O6, RAG_FUSED_SQL): ``vector_candidates``, ``keyword_candidates``
        and ``chunks`` of the fused top ``k`` in ONE statement (plus one for the HNSW
        settings) instead of five. Same ORDER BY / LIMIT as the separate queries, so the
        candidate lists are identical; reciprocal-rank fusion is repeated in SQL only to
        pick which rows carry their text. The caller still fuses in Python (``rrf_fuse``) and
        loads any chunk the SQL didn't include, so the result never depends on the SQL
        ranking."""
        if is_empty(scope) or n <= 0:
            return [], [], {}
        scoped, params = _scope_sql(scope)
        self._db.execute(text(
            "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true), "
            "set_config('hnsw.ef_search', :ef, true)"), {"ef": str(max(40, 2 * int(n)))})
        rows = self._db.execute(text(f"""
            WITH scoped_documents AS ({scoped}),
                 q AS (SELECT websearch_to_tsquery('{TS_CONFIG}', :query) AS query),
                 vec_raw AS (
                     SELECT c.id, c.document_id,
                            c.embedding <=> CAST(:qvec AS vector) AS distance
                       FROM document_chunks c
                      WHERE c.document_id IN (SELECT id FROM scoped_documents)
                        AND c.embedding IS NOT NULL
                      ORDER BY distance
                      LIMIT :n),
                 vec AS (SELECT id, document_id, distance,
                                row_number() OVER (ORDER BY distance, id::text) AS rank
                           FROM vec_raw),
                 kw_raw AS (
                     SELECT c.id, c.document_id, ts_rank_cd(c.tsv, q.query) AS score
                       FROM document_chunks c, q
                      WHERE :query <> ''
                        AND c.tsv @@ q.query
                        AND c.document_id IN (SELECT id FROM scoped_documents)
                      ORDER BY score DESC, c.id
                      LIMIT :n),
                 kw AS (SELECT id, document_id, score,
                               row_number() OVER (ORDER BY score DESC, id) AS rank
                          FROM kw_raw),
                 fused AS (
                     SELECT coalesce(v.id, w.id) AS id,
                            coalesce(v.document_id, w.document_id) AS document_id,
                            v.rank AS vrank, v.distance, w.rank AS krank, w.score AS kscore,
                            row_number() OVER (ORDER BY
                                coalesce(1.0::float8 / (:rrf_k + v.rank), 0)
                                + coalesce(1.0::float8 / (:rrf_k + w.rank), 0) DESC,
                                least(v.rank, w.rank), coalesce(v.rank, 1000000000),
                                coalesce(v.id, w.id)::text) AS pos
                       FROM vec v FULL OUTER JOIN kw w ON w.id = v.id)
            SELECT f.id, f.document_id, f.vrank, f.distance, f.krank, f.kscore,
                   f.pos <= :k AS top, c.chunk_index, d.title, c.section_title,
                   c.page_from, c.page_to,
                   CASE WHEN f.pos <= :k THEN c.chunk_text END AS chunk_text
              FROM fused f
              JOIN document_chunks c ON c.id = f.id
              JOIN documents d ON d.id = f.document_id
        """), {**params, "qvec": _vector_literal(qvec), "query": query, "n": int(n),
               "k": int(k), "rrf_k": int(rrf_k)}).all()
        vector = sorted((r for r in rows if r.vrank is not None), key=lambda r: r.vrank)
        keyword = sorted((r for r in rows if r.krank is not None), key=lambda r: r.krank)
        return (
            [Candidate(r.id, r.document_id, r.vrank, 1.0 - float(r.distance)) for r in vector],
            [Candidate(r.id, r.document_id, r.krank, float(r.kscore)) for r in keyword],
            {r.id: ChunkRow(r.id, r.document_id, r.chunk_index, r.title, r.section_title,
                            r.page_from, r.page_to, r.chunk_text) for r in rows if r.top},
        )

    def corpus_version(self, scope: Any) -> str:
        """A fingerprint of the documents a scope can see (ids and ``updated_at``): changes
        when a document is added, re-ingested, removed, re-scoped, or when a creator's linked
        campaigns change. Keys the retrieval cache (O6)."""
        if is_empty(scope):
            return "empty"
        scoped, params = _scope_sql(scope)
        row = self._db.execute(text(f"""
            WITH scoped_documents AS ({scoped})
            SELECT count(*) AS n,
                   md5(coalesce(string_agg(d.id::text || '@' || d.updated_at::text, ','
                                           ORDER BY d.id), '')) AS digest
              FROM documents d
             WHERE d.id IN (SELECT id FROM scoped_documents)
        """), params).one()
        return f"{row.n}:{row.digest}"

    def chunks(self, chunk_ids: list[UUID]) -> dict[UUID, ChunkRow]:
        if not chunk_ids:
            return {}
        rows = self._db.execute(text("""
            SELECT c.id, c.document_id, c.chunk_index, d.title, c.section_title,
                   c.page_from, c.page_to, c.chunk_text,
                   c.metadata ->> 'provenance' AS provenance, b.brand_name
              FROM document_chunks c JOIN documents d ON d.id = c.document_id
              LEFT JOIN brand_profiles b ON b.id = d.brand_profile_id
             WHERE c.id = ANY(:ids)
        """), {"ids": list(chunk_ids)}).all()
        return {r.id: ChunkRow(r.id, r.document_id, r.chunk_index, r.title, r.section_title,
                               r.page_from, r.page_to, r.chunk_text, r.provenance,
                               r.brand_name) for r in rows}

    def brand_names(self, document_ids: list[UUID]) -> list[str]:
        """Names of the brands that own these documents (the extractive fallback leaves
        their words out of the match)."""
        if not document_ids:
            return []
        rows = self._db.execute(text("""
            SELECT DISTINCT b.brand_name
              FROM documents d JOIN brand_profiles b ON b.id = d.brand_profile_id
             WHERE d.id = ANY(:ids)
        """), {"ids": list(dict.fromkeys(document_ids))}).all()
        return [r.brand_name for r in rows]

    def brand_names_and_contacts(self, document_ids: list[UUID]) -> list[tuple[str, str | None]]:
        """(brand name, contact name) of the brands that own these documents (the names Ask
        swaps for placeholders before a model call)."""
        if not document_ids:
            return []
        rows = self._db.execute(text("""
            SELECT DISTINCT b.brand_name, b.contact_name
              FROM documents d JOIN brand_profiles b ON b.id = d.brand_profile_id
             WHERE d.id = ANY(:ids)
        """), {"ids": list(dict.fromkeys(document_ids))}).all()
        return [(r.brand_name, r.contact_name) for r in rows]

    def neighbours(self, chunks: list[ChunkRow]) -> dict[UUID, list[ChunkRow]]:
        """For each chunk, the adjacent chunks (index ±1) of the same document and section.
        Only called for chunks already inside the scope, so neighbours are too."""
        if not chunks:
            return {}
        rows = self._db.execute(text("""
            SELECT n.id, n.document_id, n.chunk_index, d.title, n.section_title,
                   n.page_from, n.page_to, n.chunk_text, x.id AS of_id
              FROM document_chunks x
              JOIN document_chunks n ON n.document_id = x.document_id
                                    AND abs(n.chunk_index - x.chunk_index) = 1
                                    AND n.section_title IS NOT DISTINCT FROM x.section_title
              JOIN documents d ON d.id = n.document_id
             WHERE x.id = ANY(:ids)
             ORDER BY n.chunk_index
        """), {"ids": [c.chunk_id for c in chunks]}).all()
        out: dict[UUID, list[ChunkRow]] = {}
        for r in rows:
            out.setdefault(r.of_id, []).append(ChunkRow(
                r.id, r.document_id, r.chunk_index, r.title, r.section_title,
                r.page_from, r.page_to, r.chunk_text))
        return out


class KnowledgeAccessRepository:
    """Which campaigns and products a caller may name in POST /knowledge/ask."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def linked_campaign_ids(self, creator_id: UUID) -> set[UUID]:
        rows = self._db.execute(text(LINKED_CAMPAIGNS), {"creator_id": creator_id}).all()
        return {r[0] for r in rows}

    def campaign_brand_and_product(self, campaign_id: UUID) -> tuple[UUID, UUID | None] | None:
        row = self._db.execute(text(
            "SELECT brand_profile_id, product_id FROM campaigns WHERE id = :c"),
            {"c": campaign_id}).first()
        return (row[0], row[1]) if row else None

    def products_of_campaigns(self, campaign_ids: set[UUID]) -> set[UUID]:
        if not campaign_ids:
            return set()
        rows = self._db.execute(text(
            "SELECT product_id FROM campaigns WHERE id = ANY(:ids) AND product_id IS NOT NULL"),
            {"ids": list(campaign_ids)}).all()
        return {r[0] for r in rows}

    def product_brand(self, product_id: UUID) -> UUID | None:
        return self._db.execute(text("SELECT brand_id FROM brand_products WHERE id = :p"),
                                {"p": product_id}).scalar()
