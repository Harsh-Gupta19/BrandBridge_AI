"""Documents and RAG (Build Manual F11, track 5c): ingest a PDF into chunks with vectors,
answer a question over one owner's documents with a refusal threshold, log every query.

    ingest(document_id)                      extract, chunk (800/120), embed as passages, store
    query(user, owner_type, owner_id, q)     owner-scoped retrieval -> ANSWER | REFUSED
                                             ANSWER = provider text that cites [n], else the
                                             quoted passages (FALLBACK); one ai_execution_logs
                                             row per question (RAG_QUERY)

Who may ask: the brand about its own documents; a creator about a brand whose campaign is in
their feed. Retrieval never crosses the owner boundary. The test split rule for research:
documents of test campaigns are never ingested into a training index (not relevant to the
app database, enforced in the research scripts).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.embeddings.encoder import EncoderUnavailableError, TextEncoder, get_encoder
from app.ai.llm.provider import LLMError, LLMProvider, get_provider
from app.ai.rag.ingest import extract_pages, split_pages
from app.ai.rag.retriever import (
    PROMPT_VERSION,
    REFUSAL_TEXT,
    REFUSAL_THRESHOLD,
    Hit,
    cites_sources,
    decide,
    fallback_answer,
    render_prompt,
)
from app.models.ai_execution_log import AIExecutionLog
from app.models.document_chunk import DocumentChunk
from app.models.user import User
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.brand_repo import BRAND_OWNER, BrandRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.knowledge_repo import KnowledgeRepository, vector_of
from app.repositories.match_repo import MatchRepository
from app.schemas.brand import DocumentIngestStatus

logger = logging.getLogger(__name__)

WORKFLOW = "RAG_QUERY"
SUBJECT = "DOCUMENT_OWNER"
STATE_VERSION = "rag-state-v1"
TOP_K = 6
MAX_TOKENS = 350


class KnowledgeError(Exception):
    pass


class KnowledgeForbiddenError(KnowledgeError):
    pass


@dataclass
class IngestReport:
    document_id: UUID
    status: str
    pages: int
    chunks: int
    error: str | None = None


@dataclass
class Answer:
    question: str
    status: str  # ANSWER | FALLBACK | REFUSED
    text: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    best_similarity: float | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str = PROMPT_VERSION


class KnowledgeService:
    """Owns the transaction."""

    def __init__(
        self,
        db: Session,
        *,
        encoder: TextEncoder | None = None,
        provider: LLMProvider | None = None,
        use_configured_provider: bool = True,
        threshold: float = REFUSAL_THRESHOLD,
    ) -> None:
        self._db = db
        self._threshold = threshold  # encoder-specific: tuned for multilingual-e5-small
        self._encoder = encoder
        self._provider = (
            provider
            if provider is not None
            else (get_provider() if use_configured_provider else None)
        )
        self._docs = KnowledgeRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._matches = MatchRepository(db)
        self._logs = AILogRepository(db)

    @property
    def encoder(self) -> TextEncoder:
        if self._encoder is None:
            self._encoder = get_encoder()
        return self._encoder

    # ---- ingestion -----------------------------------------------------------------------

    def ingest(
        self, document_id: UUID, *, data: bytes | None = None, commit: bool = True
    ) -> IngestReport:
        """Chunks and vectors for one document. Needs the encoder; without it the document
        stays READY (text found) and the backfill script ingests it later."""
        document = self._docs.get_document(document_id)
        if document is None:
            raise KnowledgeError("Document not found.")
        if data is None:
            data = _read(document.storage_uri)
        try:
            pages = extract_pages(data)
        except Exception as exc:  # noqa: BLE001 - a broken PDF is a status, not a crash
            document.ingest_status = DocumentIngestStatus.FAILED.value
            if commit:
                self._db.commit()
            return IngestReport(document_id, "FAILED", 0, 0, f"unreadable PDF: {exc}"[:200])
        chunks = split_pages(pages)
        if not chunks:
            document.ingest_status = DocumentIngestStatus.FAILED.value
            if commit:
                self._db.commit()
            return IngestReport(document_id, "FAILED", len(pages), 0, "no text (a scan?)")
        document.ingest_status = DocumentIngestStatus.PROCESSING.value
        vectors = self.encoder.encode([c.text for c in chunks], kind="passage")
        rows = [
            DocumentChunk(
                document_id=document.id,
                chunk_index=c.index,
                chunk_text=c.text,
                page_number=c.page,
                embedding=v,
                token_count=min(c.token_estimate, 32767),
                chunk_metadata={"encoder": self.encoder.name, "chars": len(c.text)},
            )
            for c, v in zip(chunks, vectors, strict=True)
        ]
        self._docs.replace_chunks(document.id, rows)
        document.ingest_status = DocumentIngestStatus.READY.value
        document.page_count = document.page_count or len(pages)
        if commit:
            self._db.commit()
        logger.info("ingested %s: %d pages, %d chunks", document.id, len(pages), len(rows))
        return IngestReport(document.id, "READY", len(pages), len(rows))

    def try_ingest(self, document_id: UUID, data: bytes) -> IngestReport | None:
        """Ingest when the encoder is installed; otherwise leave it for the backfill."""
        try:
            return self.ingest(document_id, data=data, commit=False)
        except EncoderUnavailableError as exc:
            logger.warning("document %s uploaded without chunks: %s", document_id, exc)
            return None

    # ---- questions -----------------------------------------------------------------------

    def query(
        self,
        user: User,
        *,
        owner_type: str,
        owner_id: UUID,
        question: str,
        top_k: int = TOP_K,
        campaign_id: UUID | None = None,
    ) -> Answer:
        question = (question or "").strip()
        if len(question) < 3:
            raise KnowledgeError("Ask a question of at least a few words.")
        self._check_access(user, owner_type, owner_id, campaign_id)
        hits = self._retrieve(question, owner_type, owner_id, top_k)
        verdict = decide(hits, threshold=self._threshold)
        correlation = uuid.uuid4().hex
        answer = Answer(question=question, status="REFUSED", text=REFUSAL_TEXT,
                        best_similarity=hits[0].similarity if hits else None)  # fmt: skip
        tokens, latency, cost, error = (None, None), None, None, None
        if verdict == "ANSWER":
            answer.sources = [
                {"n": i, "document_id": str(h.document_id), "filename": h.filename, "page": h.page,
                 "similarity": round(h.similarity, 3)}
                for i, h in enumerate(hits, start=1)
            ]  # fmt: skip
            answer.status, answer.text = "FALLBACK", fallback_answer(hits)
            if self._provider is not None:
                system, prompt = render_prompt(question, hits)
                try:
                    result = self._provider.complete(system, prompt, max_tokens=MAX_TOKENS)
                    answer.provider, answer.model = result.provider, result.model
                    tokens, latency, cost = (
                        (result.input_tokens, result.output_tokens),
                        result.latency_ms,
                        result.estimated_cost,
                    )
                    if result.text and cites_sources(result.text, hits):
                        answer.status, answer.text = "ANSWER", result.text
                    else:
                        error = "no_citation" if result.text else "empty_answer"
                except LLMError as exc:
                    error = exc.category
            else:
                error = "no_provider"
        else:
            error = "below_threshold"
        self._logs.add(
            AIExecutionLog(
                workflow_type=WORKFLOW,
                subject_type=SUBJECT,
                subject_id=owner_id,
                actor_user_id=user.id,
                provider=answer.provider,
                model=answer.model,
                prompt_version=PROMPT_VERSION,
                state_version=STATE_VERSION,
                latency_ms=latency,
                estimated_cost=Decimal(str(cost)) if cost is not None else None,
                input_tokens=tokens[0],
                output_tokens=tokens[1],
                status=answer.status,
                error_category=error if answer.status != "ANSWER" else None,
                correlation_id=correlation,
            )
        )
        self._db.commit()
        return answer

    def _retrieve(self, question: str, owner_type: str, owner_id: UUID, top_k: int) -> list[Hit]:
        [vector] = self.encoder.encode([question], kind="query")
        try:
            rows = self._docs.nearest_chunks(
                vector, owner_type=owner_type, owner_id=owner_id, limit=top_k
            )
        except Exception:  # noqa: BLE001 - no pgvector (SQLite): score every chunk in Python
            self._db.rollback()
            scored = []
            for chunk, doc in self._docs.all_chunks(owner_type, owner_id):
                v = vector_of(chunk)
                sim = sum(a * b for a, b in zip(v, vector, strict=False))
                scored.append((chunk, doc, sim))
            rows = sorted(scored, key=lambda t: -t[2])[:top_k]
        return [
            Hit(doc.id, doc.filename, chunk.page_number, chunk.chunk_index, chunk.chunk_text, sim)
            for chunk, doc, sim in rows
        ]

    def _check_access(
        self, user: User, owner_type: str, owner_id: UUID, campaign_id: UUID | None
    ) -> None:
        if owner_type != BRAND_OWNER:
            raise KnowledgeError("Only brand documents can be asked about for now.")
        brand = self._brands.get_by_user(user.id)
        if brand is not None and brand.id == owner_id:
            return
        creator = self._creators.get_by_user(user.id)
        if creator is not None and campaign_id is not None:
            rows = self._matches.pair_scores(campaign_id, creator.id)
            if rows:
                from app.repositories.campaign_repo import CampaignRepository

                campaign = CampaignRepository(self._db).get(campaign_id)
                if campaign is not None and campaign.brand_profile_id == owner_id:
                    return
        raise KnowledgeForbiddenError("You can only ask about documents you have access to.")

    def documents(self, owner_type: str, owner_id: UUID) -> list[dict[str, Any]]:
        out = []
        for d in self._docs.documents_for(owner_type, owner_id):
            out.append({"id": d.id, "filename": d.filename, "document_type": d.document_type,
                        "page_count": d.page_count, "ingest_status": d.ingest_status,
                        "sections": self._docs.chunk_count(d.id), "created_at": d.created_at})  # fmt: skip
        return out


def _read(storage_uri: str) -> bytes:
    parsed = urlparse(storage_uri)
    if parsed.scheme == "file":
        path = unquote(parsed.path)
        if path.startswith("/") and len(path) > 2 and path[2] == ":":  # /C:/... on Windows
            path = path[1:]
        return Path(path).read_bytes()
    return Path(storage_uri).read_bytes()


def utcnow() -> datetime:
    return datetime.now(UTC)
