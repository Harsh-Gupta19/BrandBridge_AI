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
from app.core.config import settings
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

    def passages(self, texts: list[str], batch_size: int = 32) -> np.ndarray: ...


class DocumentNotFound(Exception):
    pass


@dataclass(frozen=True)
class _Prepared:
    """One document between chunking and writing (ingest / ingest_many)."""

    document: Document
    extracted: ExtractedDoc
    chunks: list[Chunk]
    exact: bool
    revision: str | None
    reusable: set[str]
    to_embed: list[Chunk]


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
        self.batch_stats: dict = {}  # T5_INGEST_BATCH: batches, slots, pieces, tokens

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

    def _prepare(self, document: Document) -> _Prepared:
        """Extract and chunk the document; which chunks need a new vector."""
        extracted = self._extract(document)
        count, exact = self._count_tokens()
        if settings.t5_ingest_linear_chunk:
            chunks: list[Chunk] = chunk(extracted, count, self._max_tokens, self._overlap,
                                        linear=True)
        else:
            chunks = chunk(extracted, count, self._max_tokens, self._overlap)
        revision = getattr(self._encoder, "revision", None)

        stored = self._documents.existing_chunk_hashes(document.id)
        reusable = {
            sha for sha, old in stored.items()
            if old.embedding is not None and (revision is None or old.encoder_revision == revision)
        }
        to_embed = [c for c in chunks if c.text_sha256 not in reusable]
        return _Prepared(document, extracted, chunks, exact, revision, reusable, to_embed)

    def _rows(self, p: _Prepared, vectors: np.ndarray | None,
              ) -> tuple[list[DocumentChunk], dict[str, np.ndarray], int]:
        fresh = ({c.text_sha256: v for c, v in zip(p.to_embed, vectors, strict=True)}
                 if vectors is not None else {})
        rows: list[DocumentChunk] = []
        pending = 0
        for c in p.chunks:
            vector = fresh.get(c.text_sha256)
            reuse = c.text_sha256 in p.reusable
            metadata: dict[str, str] = {}
            if vector is None and not reuse:
                metadata["embedding"] = "pending"
                pending += 1
            if not p.exact:
                metadata["token_count"] = "estimated"
            rows.append(DocumentChunk(
                document_id=p.document.id,
                chunk_index=c.index,
                chunk_text=c.text,
                page_number=c.page_from,
                page_from=c.page_from,
                page_to=c.page_to,
                section_title=(c.section_title or None) and c.section_title[:255],
                token_count=c.token_count,
                text_sha256=c.text_sha256,
                embedding=vector.tolist() if vector is not None else None,
                encoder_revision=p.revision if vector is not None else None,
                embedding_role="passage",
                chunk_metadata=metadata,
            ))
        return rows, fresh, pending

    def _finish(self, p: _Prepared, rows: list[DocumentChunk], fresh: dict, pending: int,
                reused: int) -> IngestResult:
        document = p.document
        document.page_count = document.page_count or len(p.extracted.pages)
        document.language = detect_language(" ".join(pg.text for pg in p.extracted.pages))
        self._documents.set_status(document.id, READY)
        return IngestResult(
            document.id, READY, chunks=len(rows), embedded=len(fresh),
            reused=reused, pending=pending,
        )

    def _write(self, p: _Prepared, vectors: np.ndarray | None) -> IngestResult:
        rows, fresh, pending = self._rows(p, vectors)
        counts = self._documents.replace_chunks(p.document.id, rows)
        return self._finish(p, rows, fresh, pending, counts["reused"])

    def _ingest(self, document: Document) -> IngestResult:
        p = self._prepare(document)
        return self._write(p, self._embed([c.text for c in p.to_embed]))

    # ---- batch ingestion (T5_INGEST_BATCH / T5_INGEST_BULKWRITE) -------------------

    def ingest_many(self, document_ids: list[UUID]) -> list[IngestResult]:
        """A group of documents for a batch load (scripts/load_product_docs.py). Each is
        extracted and chunked as in ``ingest`` (a failure marks only that document FAILED);
        the group's new chunks are embedded together, length-sorted, T5_INGEST_BATCH_SIZE
        per encoder call (T5_INGEST_BATCH; otherwise one call per document as in ``ingest``);
        then each document is written as in ``ingest``, with one commit per document, or one
        per group (T5_INGEST_BULKWRITE; mode "copy" writes the group's chunks with COPY). If a
        group write fails, the group is rolled back and its documents go through ``ingest``
        one by one."""
        results: dict[UUID, IngestResult] = {}
        prepared: list[_Prepared] = []
        for document_id in document_ids:
            document = self._documents.get(document_id)
            if document is None:
                raise DocumentNotFound(str(document_id))
            try:
                prepared.append(self._prepare(document))
            except NoTextLayer:
                self._db.rollback()
                results[document_id] = self._fail(document_id, NO_TEXT_LAYER)
            except Exception as exc:  # as ingest(): FAILED with a short message only
                self._db.rollback()
                logger.warning("rag.ingest document=%s failed: %s", document_id,
                               type(exc).__name__)
                results[document_id] = self._fail(
                    document_id, f"ingestion failed ({type(exc).__name__})")
        if settings.t5_ingest_batch:
            vectors = self._embed_group([p.to_embed for p in prepared])
        else:
            vectors = [self._embed([c.text for c in p.to_embed]) for p in prepared]
        bulk = settings.t5_ingest_bulkwrite
        try:
            if bulk and settings.t5_ingest_write_mode == "copy":
                built = [(p, *self._rows(p, v)) for p, v in zip(prepared, vectors, strict=True)]
                counts = self._documents.replace_chunks_copy(
                    {p.document.id: rows for p, rows, _, _ in built})
                for p, rows, fresh, pending in built:
                    results[p.document.id] = self._finish(p, rows, fresh, pending,
                                                          counts[p.document.id]["reused"])
                self._db.commit()
            else:
                for p, v in zip(prepared, vectors, strict=True):
                    results[p.document.id] = self._write(p, v)
                    if not bulk:
                        self._db.commit()
                if bulk:
                    self._db.commit()
        except Exception as exc:
            self._db.rollback()
            logger.warning("rag.ingest group write failed (%s); documents one by one",
                           type(exc).__name__)
            for p in prepared:
                results[p.document.id] = self.ingest(p.document.id)
        return [results[i] for i in document_ids if i in results]

    def _embed_group(self, groups: list[list[Chunk]]) -> list[np.ndarray | None]:
        """Every document's new chunks embedded together: sorted by token count (longest
        first), T5_INGEST_BATCH_SIZE per encoder call, put back in each document's order.
        None for every document if the encoder is unavailable (vectors pending)."""
        flat = [(g, k, c) for g, chunks in enumerate(groups) for k, c in enumerate(chunks)]
        if self._encoder is None:
            return [None if chunks else np.empty((0, 384), dtype=np.float32)
                    for chunks in groups]
        order = sorted(range(len(flat)), key=lambda i: (-(flat[i][2].token_count or 0), i))
        size = max(1, settings.t5_ingest_batch_size)
        out = np.empty((len(flat), 384), dtype=np.float32)
        try:
            for start in range(0, len(order), size):
                batch = order[start:start + size]
                out[batch] = self._encoder.passages([flat[i][2].text for i in batch],
                                                    batch_size=len(batch))
                lengths = [(flat[i][2].token_count or 0) + 2 for i in batch]
                st = self.batch_stats
                st["batches"] = st.get("batches", 0) + 1
                st["slots"] = st.get("slots", 0) + size
                st["pieces"] = st.get("pieces", 0) + len(batch)
                st["real_tokens"] = st.get("real_tokens", 0) + sum(lengths)
                st["padded_tokens"] = st.get("padded_tokens", 0) + max(lengths) * len(batch)
        except Exception as exc:  # encoder unavailable: store chunks, embed later
            logger.warning("rag.ingest encoder unavailable (%s); vectors pending",
                           type(exc).__name__)
            return [None if chunks else np.empty((0, 384), dtype=np.float32)
                    for chunks in groups]
        result: list[np.ndarray | None] = []
        start = 0
        for chunks in groups:
            result.append(out[start:start + len(chunks)])
            start += len(chunks)
        return result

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
