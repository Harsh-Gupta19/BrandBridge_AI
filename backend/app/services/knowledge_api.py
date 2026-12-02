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
- Data routing (app/ai/routing.py): the question is user-typed text, so every answer counts as
  real data. The model is LLM_FALLBACK_* (Groq) only when GROQ_ZDR_CONFIRMED=true; otherwise
  the answer quotes the passages. Never Gemini. The caller's brand / contact / creator names
  become placeholders before the call. Uploaded guidelines, product sheets and AI_SAMPLE chunks
  don't change the route: the question already makes it real.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import replace
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.llm.provider import fallback_info, get_fallback_chat_model
from app.ai.rag import samples
from app.ai.rag.scope import BrandScope, CreatorScope
from app.ai.routing import DataKind, Placeholders, Route, decide
from app.core.config import settings
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.chunk_search_repo import ChunkSearchRepository, KnowledgeAccessRepository
from app.repositories.creator_repo import CreatorRepository
from app.schemas.knowledge import KnowledgeAnswerOut, KnowledgeAskIn, KnowledgeCitationOut
from app.services.knowledge import default_encoder
from app.services.knowledge_answer import KnowledgeAnswerService
from app.services.knowledge_conversations import (
    ConversationNotFound,
    KnowledgeConversationsService,
    follow_up_question,
)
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


def ask_route() -> Route:
    """The data route of an Ask call: the question is user-typed, so it is always real data
    (app/ai/routing.py): "fallback" (Groq) with GROQ_ZDR_CONFIRMED=true, else "none"."""
    return decide([DataKind.REAL])


def interactive_chat_model() -> Any:
    """The client for interactive answers on the route ``ask_route`` allows (LLM_FALLBACK_*,
    with RAG_LLM_TIMEOUT_SECONDS and RAG_LLM_MAX_RETRIES), or None: never Gemini.
    Building it imports langchain-openai / openai, which is slow on a cold start (tens of
    seconds on Windows), so ``warm_up`` builds it at startup; the lock makes a request that
    arrives meanwhile wait for that one instead of building a second."""
    with _chat_model_lock:
        return _build_chat_model()


@lru_cache(maxsize=1)
def _build_chat_model() -> Any:
    if ask_route().name != "fallback":
        return None
    return get_fallback_chat_model(settings.model_copy(update={
        "llm_timeout_seconds": settings.rag_llm_timeout_seconds,
        "llm_max_retries": settings.rag_llm_max_retries}))


# Readiness for GET /health/ready (run 3, FIX 3): "off" (RAG disabled), "warming" (the
# warm-up thread is loading E5 and the chat client), "ready", or "keyword_only" (no encoder:
# answers still work, keyword retrieval only). One value per process.
RAG_STATE = {"rag": "off"}


def warm_up() -> None:
    """Load the encoder and build the chat client once, in a background thread at startup
    when RAG is on, so the first question doesn't pay for either. Makes no model call."""
    RAG_STATE["rag"] = "warming"
    t = time.perf_counter()
    encoder = default_encoder()
    ready = encoder is not None
    if encoder is not None:
        try:
            encoder.query("warm up")
        except Exception as exc:  # keyword-only retrieval still works
            ready = False
            logger.warning("rag.warm_up encoder unavailable: %s", type(exc).__name__)
    encoder_s = time.perf_counter() - t
    t = time.perf_counter()
    if settings.rag_llm_enabled:
        try:
            interactive_chat_model()
        except Exception as exc:  # answers fall back to extractive
            logger.warning("rag.warm_up chat model unavailable: %s", type(exc).__name__)
    RAG_STATE["rag"] = "ready" if ready else "keyword_only"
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
            limiter().check(str(user.id))
        except RateLimited as limited:
            raise KnowledgeRateLimited(limited.window) from None
        conversations = thread = None
        question = body.question
        if settings.rag_conversations_enabled:  # B4: a saved thread; off, nothing changes
            conversations = KnowledgeConversationsService(self._db)
            try:
                thread = conversations.open(user, role, body.conversation_id)
            except ConversationNotFound:
                raise KnowledgeNotFound("conversation") from None
            # A follow-up keeps the thread's campaign / product unless it names its own (both
            # are checked below like any other request).
            body = body.model_copy(update={
                "campaign_id": body.campaign_id or thread.campaign_id,
                "product_id": body.product_id or thread.product_id})
            question = follow_up_question(body.question, thread.previous_questions)
        scope = self._scope(user, role)
        open_campaign = self._open_campaign(scope, body.campaign_id)
        product_id = self._visible_product(scope, body.campaign_id, body.product_id, open_campaign)
        if open_campaign is not None:
            scope = replace(scope, open_campaign_id=open_campaign)
        scope = self._pin_samples(scope, body.campaign_id)
        scope_ms = round((time.perf_counter() - started) * 1000, 1)

        route = ask_route()
        service = self._answer_service or KnowledgeAnswerService(
            self._db, self._encoder if self._encoder is not None else default_encoder(),
            chat_model=self._chat_model if self._chat_model is not None
            else interactive_chat_model() if settings.rag_llm_enabled else None,
            llm_gate=llm_gate(), actor_user_id=user.id, llm_route=route,
            llm_info=fallback_info(), names=self._names(scope))
        t = time.perf_counter()
        result = service.answer(question, scope, product_id=product_id)
        answer_ms = round((time.perf_counter() - t) * 1000, 1)
        t = time.perf_counter()
        public = self._public(result)
        if conversations is not None:
            public.conversation_id = conversations.save(user, role, thread, body, public)
        self.last_stages_ms = {"scope": scope_ms, **result.stages_ms, "answer": answer_ms,
                               "response": round((time.perf_counter() - t) * 1000, 1)}
        return public

    def _names(self, scope: BrandScope | CreatorScope) -> Placeholders:
        """The asker's own names (brand and contact, or creator) for the placeholders."""
        if isinstance(scope, BrandScope):
            brand = self._brands.get(scope.brand_profile_id)
            return Placeholders.build(brands=[getattr(brand, "brand_name", None)],
                                      people=[getattr(brand, "contact_name", None)])
        creator = self._creators.get(scope.creator_id)
        return Placeholders.build(people=[getattr(creator, "display_name", None)])

    # ---- who may ask about what ------------------------------------------------------

    def _scope(self, user: User, role: UserRole) -> BrandScope | CreatorScope:
        samples = settings.rag_sample_guidelines_enabled  # off: AI_SAMPLE chunks never retrieved
        if role == UserRole.BRAND:
            brand = self._brands.get_by_user(user.id)
            if brand is None:
                raise KnowledgeNotFound("brand profile")
            return BrandScope(brand.id, include_ai_samples=samples)
        creator = self._creators.get_by_user(user.id)
        if creator is None:
            raise KnowledgeNotFound("creator profile")
        return CreatorScope(creator.id, include_ai_samples=samples)

    def _open_campaign(self, scope: BrandScope | CreatorScope,
                       campaign_id: UUID | None) -> UUID | None:
        """A creator may ask about the product of any published, discoverable campaign before
        applying (its shared product sheet only: guidelines, campaign documents and AI sample
        guidelines still need a link). Returns that campaign when it is one, else None."""
        if not isinstance(scope, CreatorScope) or campaign_id is None:
            return None
        if campaign_id in self._access.linked_campaign_ids(scope.creator_id):
            return None
        return campaign_id if self._access.is_open_campaign(campaign_id) else None

    def _visible_product(self, scope: BrandScope | CreatorScope, campaign_id: UUID | None,
                         product_id: UUID | None, open_campaign: UUID | None = None) -> UUID | None:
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
        found = None
        if campaign_id is not None:
            if campaign_id not in linked and campaign_id != open_campaign:
                raise KnowledgeNotFound("campaign")
            found = self._access.campaign_brand_and_product(campaign_id)
            narrowed = narrowed or (found[1] if found else None)
        if product_id is not None and product_id not in self._access.products_of_campaigns(linked):
            # Not a linked product: only the open campaign's own product may be named.
            if not (open_campaign is not None and found is not None and product_id == found[1]):
                raise KnowledgeNotFound("product")
        return narrowed

    def _pin_samples(self, scope: BrandScope | CreatorScope,
                     campaign_id: UUID | None) -> BrandScope | CreatorScope:
        """With sample guidelines on, a question about one campaign may cite only that
        campaign's brand's sample (even when the campaign has no product). Runs after
        ``_visible_product``, which has already refused a campaign the caller can't see.
        Product sheets are not affected."""
        if not scope.include_ai_samples or campaign_id is None:
            return scope
        found = self._access.campaign_brand_and_product(campaign_id)
        return replace(scope, sample_brand_id=found[0]) if found else scope

    # ---- the public answer ---------------------------------------------------------

    def _public(self, result) -> KnowledgeAnswerOut:
        """Every answer path (model, extractive fallback, search-only, cache hit) ends here,
        so this is where a cited AI sample guideline gets its ``source_kind`` and the answer
        its ``disclaimer``. An answer with no citation (NOT_COVERED, OUT_OF_SCOPE) has none."""
        rows = self._chunks.chunks([UUID(c["chunk_id"]) for c in result.citations])
        citations = []
        sample_brands: list[str] = []
        for c in result.citations:
            row = rows.get(UUID(c["chunk_id"]))
            if row is None:
                continue
            sample = row.provenance == samples.PROVENANCE
            if sample:
                sample_brands.append(row.brand_name or "the brand")
            citations.append(KnowledgeCitationOut(
                document_id=UUID(c["document_id"]), title=c["title"],
                section_title=c["section_title"], page_from=c["page_from"],
                page_to=c["page_to"], snippet=_snippet(row.text),
                source_kind=samples.SOURCE_SAMPLE if sample else samples.SOURCE_DOCUMENT))
        label = samples.disclaimer(sample_brands)
        return KnowledgeAnswerOut(
            status=result.status, answer=result.answer, route=result.route,
            target=TARGETS.get(result.route or ""), fallback=result.fallback,
            language=result.language, citations=citations, disclaimer=label,
            cache_hit=result.cache_hit, prompt_version=result.prompt_version,
            latency_ms=int(result.latency_ms.get("total", 0)))
