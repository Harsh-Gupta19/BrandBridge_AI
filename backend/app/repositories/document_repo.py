"""Repository for documents and document_chunks (RAG, docs/rag/README.md).

Layer rule: repositories own SQL; they never commit (the service owns the transaction)
and never call other layers.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.document_chunk import DocumentChunk


class DocumentRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ---- documents ----------------------------------------------------------

    def get(self, document_id: UUID) -> Document | None:
        return self._db.get(Document, document_id)

    def list_for_brand(self, brand_id: UUID) -> list[Document]:
        stmt = (
            select(Document)
            .where(Document.brand_profile_id == brand_id)
            .order_by(Document.created_at, Document.id)
        )
        return list(self._db.execute(stmt).scalars())

    def add(self, document: Document) -> Document:
        self._db.add(document)
        self._db.flush()
        return document

    def set_status(self, document_id: UUID, status: str, error: str | None = None) -> None:
        self._db.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(ingest_status=status, ingest_error=error, updated_at=func.now())
        )

    def find_by_checksum(self, brand_id: UUID, sha256: str) -> Document | None:
        stmt = select(Document).where(
            Document.brand_profile_id == brand_id, Document.checksum == sha256
        )
        return self._db.execute(stmt.limit(1)).scalar_one_or_none()

    def ids_with_status(
        self,
        statuses: Sequence[str],
        *,
        brand_id: UUID | None = None,
        document_type: str | None = None,
        limit: int | None = None,
    ) -> list[UUID]:
        stmt = select(Document.id).where(Document.ingest_status.in_(list(statuses)))
        if brand_id is not None:
            stmt = stmt.where(Document.brand_profile_id == brand_id)
        if document_type is not None:
            stmt = stmt.where(Document.document_type == document_type)
        stmt = stmt.order_by(Document.created_at, Document.id)
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(self._db.execute(stmt).scalars())

    def checksums_for_brands(self, brand_ids: Iterable[UUID]) -> set[tuple[UUID, str]]:
        ids = list(brand_ids)
        if not ids:
            return set()
        stmt = select(Document.brand_profile_id, Document.checksum).where(
            Document.brand_profile_id.in_(ids), Document.checksum.is_not(None)
        )
        return {(brand, checksum) for brand, checksum in self._db.execute(stmt)}

    # ---- document_chunks ----------------------------------------------------

    def existing_chunk_hashes(self, document_id: UUID) -> dict[str, DocumentChunk]:
        stmt = select(DocumentChunk).where(DocumentChunk.document_id == document_id)
        return {
            chunk.text_sha256: chunk
            for chunk in self._db.execute(stmt).scalars()
            if chunk.text_sha256
        }

    def replace_chunks(
        self, document_id: UUID, chunks: Sequence[DocumentChunk]
    ) -> dict[str, int]:
        """Delete the document's chunks and insert ``chunks``. A new chunk without an
        embedding whose ``text_sha256`` matches a stored chunk that has one reuses that
        vector (and its encoder_revision). Returns counts: inserted, reused, deleted."""
        stored: dict[str, tuple[Any, str | None]] = {
            sha: (chunk.embedding, chunk.encoder_revision)
            for sha, chunk in self.existing_chunk_hashes(document_id).items()
            if chunk.embedding is not None
        }
        deleted = self._db.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
        ).rowcount
        self._db.flush()
        reused = 0
        for chunk in chunks:
            chunk.document_id = document_id
            if chunk.embedding is None and chunk.text_sha256 in stored:
                chunk.embedding, chunk.encoder_revision = stored[chunk.text_sha256]
                reused += 1
            self._db.add(chunk)
        self._db.flush()
        return {"inserted": len(chunks), "reused": reused, "deleted": int(deleted or 0)}

    def chunk_count(self, document_id: UUID) -> int:
        stmt = select(func.count()).where(DocumentChunk.document_id == document_id)
        return int(self._db.execute(stmt).scalar_one())

    def chunks_without_embedding(self, limit: int) -> list[DocumentChunk]:
        stmt = (
            select(DocumentChunk)
            .where(DocumentChunk.embedding.is_(None))
            .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
            .limit(limit)
        )
        return list(self._db.execute(stmt).scalars())
