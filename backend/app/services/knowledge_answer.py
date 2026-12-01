"""Answer a question from the caller's documents (docs/rag/README.md §3–§8, §15).

Flow: route (rules) → for SEARCH / OPPORTUNITIES / OUT_OF_SCOPE return at once, no
retrieval, no model → retrieve inside the scope (narrowed to a campaign's product when
``campaign_id`` is given) → no chunks: NOT_COVERED, no model → generation off
(RAG_LLM_ENABLED=false): ``search_only``, the top excerpts → answer cache → structured LLM
call (knowledge_answer_v1) → grounding check → on a violation or an LLM failure
(rate_limited, timeout, blocked, unavailable, invalid_output, error, auth, unconfigured):
``extractive`` fallback, quoting the best sentences with a citation.

Interactive use (the default, ``interactive=True``) gives the model call a total deadline of
RAG_LLM_TIMEOUT_SECONDS with no SDK retry (RAG_LLM_MAX_RETRIES=0); past it the answer is
extractive with error_category "timeout". Batch scripts pass ``interactive=False`` and their
own chat model (LLM_TIMEOUT_SECONDS / LLM_MAX_RETRIES). Time spent in ``before_llm_call``
(a script's rate-limit wait) is not counted in the answer's latency.

Every answer is logged to ai_execution_logs (workflow_type RAG_ASK): status, model,
prompt version, tokens, latency, cache hit, and whitelisted details (route, fallback,
question length, chunk ids and scores, violation codes, timings). The question is stored
only as a sha256 (correlation_id) and its length; chunk text is never logged.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field, replace
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.llm.provider import get_chat_model, model_info
from app.ai.llm.structured import ParseFailed, extract_with_stats
from app.ai.prompts.knowledge_answer_v1 import PROMPT_VERSION, AnswerOutput, build_messages
from app.ai.rag import grounding
from app.ai.rag.extractive import extract as extractive_answer
from app.ai.rag.retrieve import RetrievedChunk
from app.ai.rag.router import route as route_question
from app.ai.rag.scope import BrandScope, CreatorScope, GlobalScope
from app.core.config import settings
from app.models.ai_execution_log import AIExecutionLog
from app.observability.steps import current_trace_id, in_context, step
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.chunk_search_repo import ChunkSearchRepository
from app.services.retrieval import Retriever
from app.services.ttl_cache import CACHE_SIZE, TTLCache  # noqa: F401 - re-exported

logger = logging.getLogger(__name__)

WORKFLOW = "RAG_ASK"
NOT_COVERED_TEXT = "Your documents don't cover this."
# F6.1: the model failed and no excerpt matches the question well enough to quote.
FALLBACK_NOT_FOUND_TEXT = "I couldn't find this in the documents right now."
ROUTE_REPLIES = {
    "SEARCH": "I can only answer from your documents. To find creators, use Search.",
    "OPPORTUNITIES": "I can only answer from your documents. To find campaigns, use "
                     "Opportunities.",
    "OUT_OF_SCOPE": "I can only answer questions about your documents, so I can't help "
                    "with this.",
}
HINGLISH_MARKERS = re.compile(
    r"\b(hai|hain|kya|kaise|kaisa|kitna|kitni|karein|karen|karna|ka|ki|ke|ko|mein|liye|"
    r"kaunsa|batao|chahiye)\b", re.IGNORECASE)


class AnswerCache(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def set(self, key: str, value: dict[str, Any]) -> None: ...


_default_cache: TTLCache | None = None
# Runs interactive model calls so a total deadline can be enforced; a call that overruns is
# abandoned (its thread finishes in the background, its result is ignored).
_llm_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rag-llm")
# F6.2: one retry for a transient server error (500 / 502 / 503 / 504, overloaded), inside
# the same interactive deadline and only when at least this much of it is left. Timeouts,
# 4xx, blocked and invalid output are never retried.
SERVER_ERROR_RETRY_MIN_SECONDS = 1.5


def default_cache() -> TTLCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = TTLCache(settings.rag_cache_ttl_seconds)
    return _default_cache


@dataclass
class KnowledgeAnswer:
    status: str
    answer: str
    citations: list[dict[str, Any]]
    route: str | None
    fallback: str  # none | extractive | search_only
    language: str
    prompt_version: str = PROMPT_VERSION
    model: str | None = None
    cache_hit: bool = False
    latency_ms: dict[str, float] = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)
    error_category: str | None = None
    llm_attempts: int = 0  # model calls made for this answer (0 on a cache hit)
    input_tokens: int = 0
    output_tokens: int = 0
    # Per-stage timings for diagnosis (embed, vector, keyword, fuse, cache, llm, grounding,
    # log). Internal: not in the API response and not stored in ai_execution_logs.details.
    stages_ms: dict[str, float] = field(default_factory=dict)


def detect_language(question: str) -> str:
    letters = [c for c in question if c.isalpha()]
    if letters and sum("ऀ" <= c <= "ॿ" for c in letters) / len(letters) > 0.2:
        return "hi"
    return "hinglish" if len(HINGLISH_MARKERS.findall(question)) >= 1 else "en"


def _normalise_question(question: str) -> str:
    return " ".join(question.casefold().split())


def _scope_key(scope: object) -> tuple[str, str, str | None]:
    if isinstance(scope, BrandScope):
        return "BRAND", str(scope.brand_profile_id), _str(scope.product_id)
    if isinstance(scope, CreatorScope):
        return "CREATOR", str(scope.creator_id), _str(scope.product_id)
    return "GLOBAL", "", _str(getattr(scope, "product_id", None))


def _str(value: object) -> str | None:
    return None if value is None else str(value)


def _limit_words(text: str, limit: int) -> str:
    words = text.split()
    return text if len(words) <= limit else " ".join(words[:limit]) + " …"


def _citation(chunk: RetrievedChunk) -> dict[str, Any]:
    return {"chunk_id": str(chunk.chunk_id), "document_id": str(chunk.document_id),
            "title": chunk.title, "section_title": chunk.section_title,
            "page_from": chunk.page_from, "page_to": chunk.page_to}


def _llm_call_attrs(outcome: Any) -> dict[str, Any]:
    """Profiler attrs of the rag.llm_call step (only built while profiling)."""
    if outcome is None:
        return {"outcome": "deadline"}
    stats = outcome.stats
    return {"outcome": outcome.result.category if isinstance(outcome.result, ParseFailed)
            else "ok", "attempts": stats.attempts, "method": stats.method,
            "tokens_in": stats.input_tokens, "tokens_out": stats.output_tokens,
            "ttft_ms": getattr(stats, "ttft_ms", None),
            "decode_ms": getattr(stats, "decode_ms", None)}


class KnowledgeAnswerService:
    def __init__(
        self,
        db: Session,
        encoder: Any,
        *,
        chat_model: Any = None,
        model_label: str | None = None,
        cache: AnswerCache | None = None,
        before_llm_call: Callable[[], None] | None = None,
        retriever: Retriever | None = None,
        interactive: bool = True,
        llm_gate: Any = None,
        actor_user_id: UUID | None = None,
    ) -> None:
        self._db = db
        self._retriever = retriever or Retriever(db, encoder)
        self._interactive = interactive
        self._llm_gate = llm_gate  # app/services/knowledge_limits.LLMGate, or None
        self._actor_user_id = actor_user_id
        # Building a client is slow on a cold start; with RAG_LLM_ENABLED=false it's never used.
        if chat_model is None and interactive and settings.rag_llm_enabled:
            chat_model = get_chat_model(settings.model_copy(update={
                "llm_timeout_seconds": settings.rag_llm_timeout_seconds,
                "llm_max_retries": settings.rag_llm_max_retries,
        "llm_max_tokens": settings.max_tokens_for(PROMPT_VERSION, settings.llm_max_tokens)}))
        self._chat_model = chat_model
        self._excluded_ms = 0.0
        info = model_info()
        self._provider = info["provider"]
        self._model = model_label or (
            f"{info['model']}@{settings.llm_reasoning_effort}" if info["model"] else None)
        self._cache = cache if cache is not None else default_cache()
        self._before_llm_call = before_llm_call
        self._logs = AILogRepository(db)
        self._campaigns = CampaignRepository(db)

    # ---- public -------------------------------------------------------------------------

    def answer(self, question: str, scope: object, product_id: UUID | None = None,
               campaign_id: UUID | None = None) -> KnowledgeAnswer:
        started = time.perf_counter()
        self._excluded_ms = 0.0
        self._stages: dict[str, float] = {}
        timings: dict[str, float] = {}
        role = "CREATOR" if isinstance(scope, CreatorScope) else "BRAND"
        language = detect_language(question)
        with step("rag.route") as s:
            decision = route_question(question, role)
            if s.active:
                s.set(route=decision.route)
        if decision.route != "DOCUMENT":
            result = KnowledgeAnswer(
                status="OUT_OF_SCOPE", answer=ROUTE_REPLIES[decision.route], citations=[],
                route=None if decision.route == "OUT_OF_SCOPE" else decision.route,
                fallback="none", language=language)
            return self._finish(result, question, scope, decision.route, [], started, timings)

        scope = self._narrow(scope, product_id, campaign_id)
        t = time.perf_counter()
        with step("rag.retrieve") as s:
            found = self._retriever.search(question, scope)
            if s.active:
                s.set(chunks=len(found.chunks), mode=getattr(found, "mode", None))
        chunks = found.chunks
        timings["retrieve"] = round((time.perf_counter() - t) * 1000, 1)
        self._stages = {k: v for k, v in (getattr(found, "timings_ms", None) or {}).items()
                        if k in ("embed", "vector", "keyword", "fuse", "sql_fused",
                                 "retrieval_cache")}
        if not chunks:
            result = KnowledgeAnswer(status="NOT_COVERED", answer=NOT_COVERED_TEXT, citations=[],
                                     route=None, fallback="none", language=language)
            return self._finish(result, question, scope, "DOCUMENT", [], started, timings)

        if not settings.rag_llm_enabled:
            result = self._search_only(chunks, language)
            return self._finish(result, question, scope, "DOCUMENT", chunks, started, timings)

        result = self._generate(question, scope, chunks, language, timings)
        return self._finish(result, question, scope, "DOCUMENT", chunks, started, timings)

    def cache_key(self, question: str, scope: object, chunks: list[RetrievedChunk]) -> str:
        parts = [_normalise_question(question), *map(str, _scope_key(scope)), PROMPT_VERSION,
                 str(self._model)]
        for chunk in chunks:
            parts += [str(chunk.chunk_id), hashlib.sha256(chunk.text.encode()).hexdigest()]
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()

    # ---- steps -------------------------------------------------------------------------------

    def _narrow(self, scope: object, product_id: UUID | None, campaign_id: UUID | None):
        if campaign_id is not None:
            campaign = self._campaigns.get(campaign_id)
            product_id = product_id or (campaign.product_id if campaign else None)
        if product_id is not None and isinstance(scope, BrandScope | CreatorScope | GlobalScope):
            return replace(scope, product_id=product_id)
        return scope

    def _search_only(self, chunks: list[RetrievedChunk], language: str) -> KnowledgeAnswer:
        top = chunks[:3]
        lines = []
        for chunk in top:
            pages = f"p{chunk.page_from}" if chunk.page_from else ""
            lines.append(f"• {chunk.title} — {chunk.section_title or 'excerpt'} {pages}".strip())
        return KnowledgeAnswer(status="ANSWERED", answer="\n".join(lines),
                               citations=[_citation(c) for c in top], route=None,
                               fallback="search_only", language=language)

    def _generate(self, question: str, scope: object, chunks: list[RetrievedChunk],
                  language: str, timings: dict[str, float]) -> KnowledgeAnswer:
        cids = {f"c{i}": chunk for i, chunk in enumerate(chunks, start=1)}
        t = time.perf_counter()
        with step("rag.cache_lookup") as s:
            key = self.cache_key(question, scope, chunks)
            cached = self._cache.get(key)
            s.set(cache_hit=cached is not None)
        self._stages["cache"] = round((time.perf_counter() - t) * 1000, 1)
        if cached is not None:
            result = self._from_cache(cached, cids)
            result.cache_hit = True
            return result

        if self._llm_gate is not None:
            with step("rag.llm_gate") as s:
                refused = self._llm_gate.acquire()  # "busy" or "daily_limit"
                s.set(refused=refused)
            if refused:
                return self._extractive(question, cids, language, refused)
            try:
                return self._generate_call(question, key, cids, language, timings)
            finally:
                self._llm_gate.release()
        return self._generate_call(question, key, cids, language, timings)

    def _generate_call(self, question: str, key: str, cids: dict[str, RetrievedChunk],
                       language: str, timings: dict[str, float]) -> KnowledgeAnswer:
        with step("rag.build_prompt") as s:
            messages = build_messages(question, [
                (cid, c.title, c.section_title, c.page_from, c.page_to, c.text)
                for cid, c in cids.items()])
            if s.active:
                chars = sum(len(m.content) for m in messages
                            if isinstance(getattr(m, "content", None), str))
                s.set(prompt_chars=chars, tokens_in_est=chars // 4, excerpts=len(cids))
        if self._before_llm_call is not None:
            waited = time.perf_counter()
            self._before_llm_call()  # e.g. a script's rate limit: not part of the latency
            self._excluded_ms += (time.perf_counter() - waited) * 1000
        t = time.perf_counter()
        with step("rag.llm_call", provider=self._provider, model=self._model) as s:
            outcome = self._call_model(messages)
            if s.active:
                s.set(**_llm_call_attrs(outcome))
        timings["llm"] = round((time.perf_counter() - t) * 1000, 1)
        if outcome is None:  # the interactive deadline passed
            result = self._extractive(question, cids, language, "timeout")
            result.llm_attempts = 1
            return result
        attempts = outcome.stats.attempts
        tokens = (outcome.stats.input_tokens, outcome.stats.output_tokens)
        if isinstance(outcome.result, ParseFailed):
            result = self._extractive(question, cids, language, outcome.result.category)
            result.llm_attempts = attempts
            result.input_tokens, result.output_tokens = tokens
            return result  # transient failures are not cached

        out: AnswerOutput = outcome.result
        t = time.perf_counter()
        with step("rag.grounding_check") as s:
            violations = grounding.check(out.answer, out.citations,
                                         {cid: c.text for cid, c in cids.items()}, out.status)
            if s.active:
                s.set(violations=len(violations))
        self._stages["grounding"] = round((time.perf_counter() - t) * 1000, 1)
        if violations:
            result = self._extractive(question, cids, language, "grounding")
            result.violations = [v.code for v in violations]
        else:
            valid = [c.strip().lower() for c in out.citations if c.strip().lower() in cids]
            status = out.status
            result = KnowledgeAnswer(
                status=status,
                answer=_limit_words(out.answer.strip(), settings.rag_max_answer_words)
                if status == "ANSWERED" else (out.answer.strip() or NOT_COVERED_TEXT),
                citations=[_citation(cids[c]) for c in valid] if status == "ANSWERED" else [],
                route=None, fallback="none", language=out.language or language)
        result.model = self._model
        result.llm_attempts = attempts
        result.input_tokens, result.output_tokens = tokens
        self._cache.set(key, self._to_cache(result, cids))
        return result

    def _call_model(self, messages):
        """The structured call; interactive calls get a total deadline (None when it passes)."""
        if not self._interactive:
            return extract_with_stats(AnswerOutput, messages, model=self._chat_model)
        deadline = time.monotonic() + settings.rag_llm_timeout_seconds
        first = None
        for attempt in (1, 2):
            # in_context: the worker's llm.attempt steps join this request's trace (profiler
            # only; it is extract_with_stats itself when profiling is off)
            future = _llm_pool.submit(in_context(extract_with_stats), AnswerOutput, messages,
                                      model=self._chat_model)
            try:
                outcome = future.result(timeout=max(0.0, deadline - time.monotonic()))
            except FutureTimeout:
                future.cancel()
                logger.info("rag.answer model call passed the %.1f s deadline",
                            settings.rag_llm_timeout_seconds)
                return None
            if first is not None:  # count both requests and their tokens
                outcome.stats.attempts += first.stats.attempts
                outcome.stats.input_tokens += first.stats.input_tokens
                outcome.stats.output_tokens += first.stats.output_tokens
            left = deadline - time.monotonic()
            if (attempt == 1 and isinstance(outcome.result, ParseFailed)
                    and outcome.stats.server_error
                    and left >= SERVER_ERROR_RETRY_MIN_SECONDS):
                logger.info("rag.answer server error; one retry with %.1f s left", left)
                first = outcome
                continue
            return outcome
        return outcome

    def _extractive(self, question: str, cids: dict[str, RetrievedChunk], language: str,
                    category: str) -> KnowledgeAnswer:
        with step("rag.extractive", reason=category):
            quote = extractive_answer(question, [(cid, c.text) for cid, c in cids.items()],
                                      titles=[c.title for c in cids.values()],
                                      exclude=self._brand_names(cids))
        if quote is None:  # nothing matches well enough: no quote, the reason is kept
            return KnowledgeAnswer(status="NOT_COVERED", answer=FALLBACK_NOT_FOUND_TEXT,
                                   citations=[],
                                   route=None, fallback="extractive", language=language,
                                   error_category=category, model=self._model)
        return KnowledgeAnswer(status="ANSWERED", answer=quote.answer,
                               citations=[_citation(cids[c]) for c in quote.citations],
                               route=None, fallback="extractive", language=language,
                               error_category=category, model=self._model)

    def _brand_names(self, cids: dict[str, RetrievedChunk]) -> list[str]:
        try:
            return ChunkSearchRepository(self._db).brand_names(
                [c.document_id for c in cids.values()])
        except Exception:  # a fallback must not fail on a lookup; titles still apply
            logger.warning("rag.answer brand names unavailable for the extractive fallback")
            self._db.rollback()
            return []

    @staticmethod
    def _to_cache(result: KnowledgeAnswer, cids: dict[str, RetrievedChunk]) -> dict[str, Any]:
        by_chunk = {str(c.chunk_id): cid for cid, c in cids.items()}
        return {"status": result.status, "answer": result.answer,
                "citations": [by_chunk[c["chunk_id"]] for c in result.citations],
                "fallback": result.fallback, "language": result.language,
                "violations": result.violations, "error_category": result.error_category,
                "model": result.model}

    @staticmethod
    def _from_cache(cached: dict[str, Any], cids: dict[str, RetrievedChunk]) -> KnowledgeAnswer:
        return KnowledgeAnswer(
            status=cached["status"], answer=cached["answer"],
            citations=[_citation(cids[c]) for c in cached["citations"] if c in cids],
            route=None, fallback=cached["fallback"], language=cached["language"],
            violations=list(cached.get("violations") or []),
            error_category=cached.get("error_category"), model=cached.get("model"))

    def _finish(self, result: KnowledgeAnswer, question: str, scope: object, route: str,
                chunks: list[RetrievedChunk], started: float,
                timings: dict[str, float]) -> KnowledgeAnswer:
        timings["total"] = round(
            (time.perf_counter() - started) * 1000 - self._excluded_ms, 1)
        timings.setdefault("retrieve", 0.0)
        timings.setdefault("llm", 0.0)
        result.latency_ms = timings
        t = time.perf_counter()
        with step("rag.log_write"):
            self._log(result, question, scope, route, chunks)
        self._stages["llm"] = timings["llm"]
        self._stages["log"] = round((time.perf_counter() - t) * 1000, 1)
        result.stages_ms = dict(self._stages)
        return result

    def _log(self, result: KnowledgeAnswer, question: str, scope: object, route: str,
             chunks: list[RetrievedChunk]) -> None:
        kind, subject, _ = _scope_key(scope)
        try:
            self._logs.add(AIExecutionLog(
                workflow_type=WORKFLOW,
                subject_type=kind,
                subject_id=UUID(subject) if subject else None,
                actor_user_id=self._actor_user_id,
                provider=self._provider if result.llm_attempts or result.cache_hit else None,
                model=result.model,
                prompt_version=PROMPT_VERSION,
                latency_ms=int(result.latency_ms.get("total", 0)),
                input_tokens=result.input_tokens or None,
                output_tokens=result.output_tokens or None,
                status=result.status,
                error_category=result.error_category,
                correlation_id=hashlib.sha256(question.encode("utf-8")).hexdigest(),
                cache_hit=result.cache_hit if route == "DOCUMENT" and chunks else None,
                details={
                    "route": route,
                    "fallback": result.fallback,
                    "question_len": len(question),
                    "chunks": [{"id": str(c.chunk_id),
                                "score": c.vector_score if c.vector_score is not None
                                else c.fused_score} for c in chunks],
                    "violations": result.violations,
                    "timings_ms": result.latency_ms,
                    "trace_id": current_trace_id(),  # HPC profiler only; dropped when off
                },
            ))
            self._db.commit()
        except Exception as exc:  # logging must never break an answer
            self._db.rollback()
            logger.warning("rag.answer log failed: %s", type(exc).__name__)
