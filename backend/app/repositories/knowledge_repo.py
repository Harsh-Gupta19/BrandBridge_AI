"""Repository for documents and document_chunks (RAG). SQL only; never commits."""

from __future__ import annotations

import json
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_chunk import DocumentChunk


class KnowledgeRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_document(self, document_id: UUID) -> Document | None:
        return self._db.get(Document, document_id)

    def documents_for(self, owner_type: str, owner_id: UUID) -> list[Document]:
        stmt = (
            select(Document)
            .where(Document.owner_type == owner_type, Document.owner_id == owner_id)
            .order_by(Document.created_at)
        )
        return list(self._db.execute(stmt).scalars())

    def replace_chunks(self, document_id: UUID, rows: Sequence[DocumentChunk]) -> int:
        self._db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        if rows:
            self._db.add_all(rows)
        self._db.flush()
        return len(rows)

    def chunk_count(self, document_id: UUID) -> int:
        stmt = select(func.count()).where(DocumentChunk.document_id == document_id)
        return int(self._db.execute(stmt).scalar_one())

    def nearest_chunks(
        self,
        query_vector,
        *,
        owner_type: str,
        owner_id: UUID,
        limit: int = 6,
        ef_search: int = 100,
    ) -> list[tuple[DocumentChunk, Document, float]]:
        """The owner's chunks nearest to the query (cosine, HNSW): retrieval never crosses an
        owner boundary, so one brand's guidelines can never answer for another."""
        self._db.execute(
            text("SELECT set_config('hnsw.ef_search', :value, true)"),
            {"value": str(int(ef_search))},
        )
        distance = DocumentChunk.embedding.cosine_distance(query_vector)
        stmt = (
            select(DocumentChunk, Document, distance.label("distance"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.owner_type == owner_type, Document.owner_id == owner_id)
            .order_by(distance)
            .limit(limit)
        )
        return [(chunk, doc, 1.0 - float(dist)) for chunk, doc, dist in self._db.execute(stmt)]

    def all_chunks(self, owner_type: str, owner_id: UUID) -> list[tuple[DocumentChunk, Document]]:
        """For small owners (and SQLite tests): every chunk, scored in Python."""
        stmt = (
            select(DocumentChunk, Document)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.owner_type == owner_type, Document.owner_id == owner_id)
            .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
        )
        return [(c, d) for c, d in self._db.execute(stmt)]


def vector_of(chunk: DocumentChunk) -> list[float]:
    value = chunk.embedding
    if isinstance(value, str):
        return [float(x) for x in json.loads(value)]
    return [float(x) for x in value]
