"""Documents and RAG ingestion (docs/rag/README.md).

``KnowledgeService.ingest(document_id)``: PROCESSING -> read the file (file:// storage_uri)
-> extract (PDF or text, by mime_type) -> chunk -> embed only the chunks whose text
changed -> replace the document's chunks -> READY. A PDF without a text layer is FAILED
("no text layer"); any other error is FAILED with a short message. One transaction per
document; this service commits, the repository never does.

When the encoder is unavailable the chunks are stored without vectors (embedding NULL,
metadata {"embedding": "pending"}) and the document is still READY: full-text retrieval
works, and ``embed_pending()`` fills the vectors later.

Never logs document text, only ids, counts and error types. Layer rule (Build Manual
§3.1): the only service allowed to reach the retriever.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.ai.rag.chunk import Chunk, chunk
from app.ai.rag.extract import ExtractedDoc, NoTextLayer, extract_pdf, extract_text
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.repositories.document_repo import DocumentRepository

logger = logging.getLogger(__name__)

PENDING, PROCESSING, READY, FAILED = "PENDING", "PROCESSING", "READY", "FAILED"
PDF_MIME = "application/pdf"
TEXT_MIMES = {"text/plain", "text/markdown"}
EMBED_BATCH = 64
NO_TEXT_LAYER = "no text layer"
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


class PassageEncoder(Protocol):
    revision: str

    def count_tokens(self, text: str) -> int: ...

    def passages(self, texts: list[str]) -> np.ndarray: ...


class DocumentNotFound(Exception):
    pass


@dataclass(frozen=True)
class IngestResult:
    document_id: UUID
    status: str
    chunks: int = 0
    embedded: int = 0
    reused: int = 0
    pending: int = 0
    error: str | None = None


def estimate_tokens(text: str) -> int:
    """A conservative stand-in for the E5 tokenizer when it can't be loaded."""
    return max(math.ceil(len(text.split()) * 1.6), math.ceil(len(text) / 3))


def detect_language(text: str) -> str | None:
    """'hi' when more than 20% of the letters are Devanagari, else 'en'; None if no text."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    share = sum(bool(DEVANAGARI.match(c)) for c in letters) / len(letters)
    return "hi" if share > 0.2 else "en"


def file_path(storage_uri: str) -> Path:
    parsed = urlparse(storage_uri)
    if parsed.scheme != "file":
        raise ValueError(f"unsupported storage_uri scheme {parsed.scheme!r}")
    return Path(url2pathname(unquote(parsed.path)))


class KnowledgeService:
    def __init__(
        self,
        db: Session,
        encoder: PassageEncoder | None,
        *,
        max_tokens: int = 300,
        overlap: int = 50,
    ) -> None:
        self._db = db
        self._documents = DocumentRepository(db)
        self._encoder = encoder
        self._max_tokens = max_tokens
        self._overlap = overlap

    # ---- registration ----------------------------------------------------------

    def register(self, documents: list[Document]) -> list[Document]:
        """Save new PENDING document rows (one transaction for the batch)."""
        for document in documents:
            self._documents.add(document)
        self._db.commit()
        return documents

    # ---- ingestion -------------------------------------------------------------

    def ingest(self, document_id: UUID) -> IngestResult:
        document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFound(str(document_id))
        try:
            self._documents.set_status(document_id, PROCESSING)
            self._db.flush()
            result = self._ingest(document)
            self._db.commit()
        except NoTextLayer:
            self._db.rollback()
            return self._fail(document_id, NO_TEXT_LAYER)
        except Exception as exc:  # any extraction/storage error: FAILED, short message only
            self._db.rollback()
            logger.warning("rag.ingest document=%s failed: %s", document_id, type(exc).__name__)
            return self._fail(document_id, f"ingestion failed ({type(exc).__name__})")
        logger.info(
            "rag.ingest document=%s status=%s chunks=%d embedded=%d reused=%d pending=%d",
            document_id, result.status, result.chunks, result.embedded, result.reused,
            result.pending,
        )
        return result

    def _fail(self, document_id: UUID, message: str) -> IngestResult:
        self._documents.set_status(document_id, FAILED, message)
        self._db.commit()
        logger.info("rag.ingest document=%s status=FAILED error=%s", document_id, message)
        return IngestResult(document_id, FAILED, error=message)

    def _extract(self, document: Document) -> ExtractedDoc:
        data = file_path(document.storage_uri).read_bytes()
        mime = (document.mime_type or "").lower()
        title = document.title or document.filename
        if mime == PDF_MIME or (not mime and document.filename.lower().endswith(".pdf")):
            return extract_pdf(data, title)  # heading rule: RAG_SENTENCE_CASE_HEADINGS
        if mime in TEXT_MIMES or document.filename.lower().endswith((".txt", ".md")):
            return extract_text(data.decode("utf-8"), title)
        raise ValueError(f"unsupported mime_type {mime!r}")

    def _count_tokens(self) -> tuple[Callable[[str], int], bool]:
        """The encoder's tokenizer, or a conservative estimate when it isn't available."""
        if self._encoder is None:
            return estimate_tokens, False
        try:
            self._encoder.count_tokens("probe")
        except Exception:  # tokenizer files missing or unreadable
            return estimate_tokens, False
        return self._encoder.count_tokens, True

    def _embed(self, texts: list[str]) -> np.ndarray | None:
        if not texts or self._encoder is None:
            return None if texts else np.empty((0, 384), dtype=np.float32)
        try:
            return np.concatenate([
                self._encoder.passages(texts[i:i + EMBED_BATCH])
                for i in range(0, len(texts), EMBED_BATCH)
            ])
        except Exception as exc:  # encoder unavailable: store chunks, embed later
            logger.warning("rag.ingest encoder unavailable (%s); vectors pending",
                           type(exc).__name__)
            return None

    def _ingest(self, document: Document) -> IngestResult:
        extracted = self._extract(document)
        count, exact = self._count_tokens()
        chunks: list[Chunk] = chunk(extracted, count, self._max_tokens, self._overlap)
        revision = getattr(self._encoder, "revision", None)

        stored = self._documents.existing_chunk_hashes(document.id)
        reusable = {
            sha for sha, old in stored.items()
            if old.embedding is not None and (revision is None or old.encoder_revision == revision)
        }
        to_embed = [c for c in chunks if c.text_sha256 not in reusable]
        vectors = self._embed([c.text for c in to_embed])
        fresh = ({c.text_sha256: v for c, v in zip(to_embed, vectors, strict=True)}
                 if vectors is not None else {})

        rows: list[DocumentChunk] = []
        pending = 0
        for c in chunks:
            vector = fresh.get(c.text_sha256)
            reuse = c.text_sha256 in reusable
            metadata: dict[str, str] = {}
            if vector is None and not reuse:
                metadata["embedding"] = "pending"
                pending += 1
            if not exact:
                metadata["token_count"] = "estimated"
            rows.append(DocumentChunk(
                document_id=document.id,
                chunk_index=c.index,
                chunk_text=c.text,
                page_number=c.page_from,
                page_from=c.page_from,
                page_to=c.page_to,
                section_title=(c.section_title or None) and c.section_title[:255],
                token_count=c.token_count,
                text_sha256=c.text_sha256,
                embedding=vector.tolist() if vector is not None else None,
                encoder_revision=revision if vector is not None else None,
                embedding_role="passage",
                chunk_metadata=metadata,
            ))
        counts = self._documents.replace_chunks(document.id, rows)

        document.page_count = document.page_count or len(extracted.pages)
        document.language = detect_language(" ".join(p.text for p in extracted.pages))
        self._documents.set_status(document.id, READY)
        return IngestResult(
            document.id, READY, chunks=len(rows), embedded=len(fresh),
            reused=counts["reused"], pending=pending,
        )

    # ---- vectors filled later ----------------------------------------------------

    def embed_pending(self, limit: int = 500) -> int:
        """Embed up to ``limit`` stored chunks that have no vector yet; returns how many."""
        if self._encoder is None:
            return 0
        rows = self._documents.chunks_without_embedding(limit)
        if not rows:
            return 0
        vectors = self._embed([row.chunk_text for row in rows])
        if vectors is None:
            return 0
        for row, vector in zip(rows, vectors, strict=True):
            row.embedding = vector.tolist()
            row.encoder_revision = self._encoder.revision
            row.chunk_metadata = {k: v for k, v in (row.chunk_metadata or {}).items()
                                  if k != "embedding"}
        self._db.commit()
        logger.info("rag.embed_pending embedded=%d", len(rows))
        return len(rows)


_encoder_lock = threading.Lock()


def default_encoder() -> PassageEncoder | None:
    """The pinned E5 encoder (one per process, loaded lazily), or None when the snapshot
    isn't downloaded. Locked, so the start-up warm-up thread and a request arriving at the
    same time share one encoder (one model in memory) instead of loading two."""
    with _encoder_lock:
        return _build_default_encoder()


@lru_cache(maxsize=1)
def _build_default_encoder() -> PassageEncoder | None:
    from app.ai.embeddings.search_encoder import E5SearchEncoder, EncoderUnavailable
    from app.core.config import settings

    try:
        return E5SearchEncoder(settings.search_model_path)
    except EncoderUnavailable:
        return None


def ingest_in_background(document_id: UUID) -> None:
    """FastAPI BackgroundTask: its own session (the request's session is closed by now)."""
    from app.database import session as session_module

    db = session_module.SessionLocal()
    try:
        KnowledgeService(db, default_encoder()).ingest(document_id)
    except DocumentNotFound:
        logger.warning("rag.ingest document=%s not found", document_id)
    finally:
        db.close()
