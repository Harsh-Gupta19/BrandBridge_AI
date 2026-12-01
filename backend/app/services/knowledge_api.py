"""POST /knowledge/ask: who is asking, what they may name, limits, and the public answer
(docs/rag/README.md §16).

- The scope is built here from the signed-in user and the active role, never from the
  request: a brand asks about its own documents (BrandScope), a creator about the products
  of campaigns they're linked to (CreatorScope).
- ``campaign_id`` / ``product_id`` must be visible to the caller, otherwise the same
  "not found" as a missing one (no existence leak). For a creator, ``campaign_id`` narrows
  the answer to that campaign's product.
- Per-user limits raise ``KnowledgeRateLimited`` (→ 429). Model-call slots and the daily
  model-call cap make the answer extractive (``LLMGate``).
- The response carries no chunk ids, scores or log internals; each citation gets a snippet
  (≤ 200 characters) of a chunk the caller can see.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.llm.provider import get_chat_model
from app.ai.prompts.knowledge_answer_v1 import PROMPT_VERSION as RAG_PROMPT
from app.ai.rag.scope import BrandScope, CreatorScope
from app.core.config import settings
from app.models.enums import UserRole
from app.models.user import User
from app.observability.steps import step
from app.repositories.brand_repo import BrandRepository
from app.repositories.chunk_search_repo import ChunkSearchRepository, KnowledgeAccessRepository
from app.repositories.creator_repo import CreatorRepository
from app.schemas.knowledge import KnowledgeAnswerOut, KnowledgeAskIn, KnowledgeCitationOut
from app.services.knowledge import default_encoder
from app.services.knowledge_answer import KnowledgeAnswerService
from app.services.knowledge_limits import LLMGate, RateLimited, UserRateLimiter

logger = logging.getLogger(__name__)

SNIPPET_CHARS = 200
PREFIX = re.compile(r"^[^\n:]{1,200}?: ")
TARGETS = {"SEARCH": "search", "OPPORTUNITIES": "opportunities"}


class KnowledgeNotFound(Exception):
    """The profile, campaign or product doesn't exist or isn't visible to the caller."""


class KnowledgeRateLimited(Exception):
    def __init__(self, window: str) -> None:
        super().__init__(window)
        self.window = window


_limiter: UserRateLimiter | None = None
_gate: LLMGate | None = None


def limiter() -> UserRateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = UserRateLimiter(settings.rag_user_per_minute, settings.rag_user_per_day)
    return _limiter


def llm_gate() -> LLMGate:
    global _gate
    if _gate is None:
        _gate = LLMGate(settings.rag_llm_concurrency, settings.rag_daily_llm_limit)
    return _gate


def reset_limits() -> None:
    """Forget the in-process counters (tests; a settings change)."""
    global _limiter, _gate
    _limiter, _gate = None, None


_chat_model_lock = threading.Lock()


def interactive_chat_model() -> Any:
    """One client for interactive answers (RAG_LLM_TIMEOUT_SECONDS, RAG_LLM_MAX_RETRIES).
    Building it imports langchain-openai / openai, which is slow on a cold start (tens of
    seconds on Windows), so ``warm_up`` builds it at startup; the lock makes a request that
    arrives meanwhile wait for that one instead of building a second."""
    with _chat_model_lock:
        return _build_chat_model()


@lru_cache(maxsize=1)
def _build_chat_model() -> Any:
    return get_chat_model(settings.model_copy(update={
        "llm_timeout_seconds": settings.rag_llm_timeout_seconds,
        "llm_max_retries": settings.rag_llm_max_retries,
        "llm_max_tokens": settings.max_tokens_for(RAG_PROMPT, settings.llm_max_tokens)}))


def warm_up() -> None:
    """Load the encoder and build the chat client once, in a background thread at startup
    when RAG is on, so the first question doesn't pay for either. Makes no model call."""
    t = time.perf_counter()
    encoder = default_encoder()
    if encoder is not None:
        try:
            encoder.query("warm up")
        except Exception as exc:  # keyword-only retrieval still works
            logger.warning("rag.warm_up encoder unavailable: %s", type(exc).__name__)
    encoder_s = time.perf_counter() - t
    t = time.perf_counter()
    if settings.rag_llm_enabled:
        try:
            interactive_chat_model()
        except Exception as exc:  # answers fall back to extractive
            logger.warning("rag.warm_up chat model unavailable: %s", type(exc).__name__)
    logger.info("rag.warm_up done encoder=%.1fs chat_model=%.1fs", encoder_s,
                time.perf_counter() - t)


def _snippet(text: str) -> str:
    body = " ".join(PREFIX.sub("", text, count=1).split())
    if len(body) <= SNIPPET_CHARS:
        return body
    return body[: SNIPPET_CHARS - 1].rsplit(" ", 1)[0] + "…"


class KnowledgeApiService:
    def __init__(self, db: Session, *, chat_model: Any = None, encoder: Any = None,
                 answer_service: KnowledgeAnswerService | None = None) -> None:
        self._db = db
        self._access = KnowledgeAccessRepository(db)
        self._chunks = ChunkSearchRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._chat_model = chat_model
        self._encoder = encoder
        self._answer_service = answer_service
        self.last_stages_ms: dict[str, float] = {}

    def ask(self, user: User, role: UserRole, body: KnowledgeAskIn) -> KnowledgeAnswerOut:
        started = time.perf_counter()
        try:
            with step("rag.rate_limit"):
                limiter().check(str(user.id))
        except RateLimited as limited:
            raise KnowledgeRateLimited(limited.window) from None
        with step("rag.scope"):
            scope = self._scope(user, role)
            product_id = self._visible_product(scope, body.campaign_id, body.product_id)
        scope_ms = round((time.perf_counter() - started) * 1000, 1)

        with step("rag.service_init"):  # encoder + chat client: cached after the first call
            service = self._answer_service or KnowledgeAnswerService(
                self._db, self._encoder if self._encoder is not None else default_encoder(),
                chat_model=self._chat_model if self._chat_model is not None
                else interactive_chat_model() if settings.rag_llm_enabled else None,
                llm_gate=llm_gate(), actor_user_id=user.id)
        t = time.perf_counter()
        with step("rag.answer"):
            result = service.answer(body.question, scope, product_id=product_id)
        answer_ms = round((time.perf_counter() - t) * 1000, 1)
        t = time.perf_counter()
        with step("rag.public"):  # citations with snippets (reads the chunks again)
            public = self._public(result)
        self.last_stages_ms = {"scope": scope_ms, **result.stages_ms, "answer": answer_ms,
                               "response": round((time.perf_counter() - t) * 1000, 1)}
        return public

    # ---- who may ask about what ------------------------------------------------------

    def _scope(self, user: User, role: UserRole) -> BrandScope | CreatorScope:
        if role == UserRole.BRAND:
            brand = self._brands.get_by_user(user.id)
            if brand is None:
                raise KnowledgeNotFound("brand profile")
            return BrandScope(brand.id)
        creator = self._creators.get_by_user(user.id)
        if creator is None:
            raise KnowledgeNotFound("creator profile")
        return CreatorScope(creator.id)

    def _visible_product(self, scope: BrandScope | CreatorScope, campaign_id: UUID | None,
                         product_id: UUID | None) -> UUID | None:
        """The product to narrow to, after checking the caller may name it."""
        narrowed = product_id
        if isinstance(scope, BrandScope):
            if campaign_id is not None:
                found = self._access.campaign_brand_and_product(campaign_id)
                if found is None or found[0] != scope.brand_profile_id:
                    raise KnowledgeNotFound("campaign")
                narrowed = narrowed or found[1]
            if product_id is not None and \
                    self._access.product_brand(product_id) != scope.brand_profile_id:
                raise KnowledgeNotFound("product")
            return narrowed
        linked = self._access.linked_campaign_ids(scope.creator_id)
        if campaign_id is not None:
            if campaign_id not in linked:
                raise KnowledgeNotFound("campaign")
            found = self._access.campaign_brand_and_product(campaign_id)
            narrowed = narrowed or (found[1] if found else None)
        if product_id is not None and product_id not in self._access.products_of_campaigns(linked):
            raise KnowledgeNotFound("product")
        return narrowed

    # ---- the public answer ---------------------------------------------------------

    def _public(self, result) -> KnowledgeAnswerOut:
        rows = self._chunks.chunks([UUID(c["chunk_id"]) for c in result.citations])
        citations = []
        for c in result.citations:
            row = rows.get(UUID(c["chunk_id"]))
            if row is None:
                continue
            citations.append(KnowledgeCitationOut(
                document_id=UUID(c["document_id"]), title=c["title"],
                section_title=c["section_title"], page_from=c["page_from"],
                page_to=c["page_to"], snippet=_snippet(row.text)))
        return KnowledgeAnswerOut(
            status=result.status, answer=result.answer, route=result.route,
            target=TARGETS.get(result.route or ""), fallback=result.fallback,
            language=result.language, citations=citations, cache_hit=result.cache_hit,
            prompt_version=result.prompt_version,
            latency_ms=int(result.latency_ms.get("total", 0)))
