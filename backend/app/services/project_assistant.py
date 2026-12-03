"""Public project assistant: answer a visitor's question about the BrandBridge AI capstone
project from the project documents (the final report and the project FAQ).

Flow: route (rules: greeting / refuse / project) → retrieve inside ``ProjectScope`` (only the
document ids in PROJECT_DOC_IDS; hybrid where the encoder is available, keyword-only on
Azure) with query expansion (app/ai/rag/project_terms.py) → answer cache → structured LLM
call (project_answer_v1) → grounding check → on a violation or an LLM failure, the
extractive fallback quotes the best sentences with a citation. If the model says
NOT_COVERED, one wider retrieval (more chunks) is tried when the deadline allows.

The visitor is anonymous: nothing about them is stored. Every answer is logged to
ai_execution_logs (workflow_type PROJECT_ASK) with the question only as a sha256 and its
length; chunk text is never logged.

Reuses: Retriever.embed / Retriever.fuse, ChunkSearchRepository, grounding.check, the
extractive fallback, TTLCache and LLMGate of the brand / creator knowledge assistant.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.ai.llm.provider import get_chat_model, model_info
from app.ai.llm.structured import ParseFailed, extract_with_stats
from app.ai.prompts.project_answer_v1 import (
    PROMPT_VERSION,
    ProjectAnswerOutput,
    build_messages,
)
from app.ai.rag import grounding
from app.ai.rag.extractive import extract as extractive_answer
from app.ai.rag.project_router import GREETING_REPLY, REFUSE_REPLY
from app.ai.rag.project_router import route as route_question
from app.ai.rag.project_terms import OVERVIEW_TERMS, expand
from app.ai.rag.retrieve import RetrievedChunk, keyword_query
from app.ai.rag.scope import ProjectScope
from app.core.config import settings
from app.models.ai_execution_log import AIExecutionLog
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.chunk_search_repo import ChunkSearchRepository
from app.services.knowledge_answer import TTLCache, detect_language
from app.services.retrieval import Retriever

logger = logging.getLogger(__name__)

WORKFLOW = "PROJECT_ASK"
NOT_COVERED_TEXT = ("The report doesn't describe that. Try asking about the data, the "
                    "matching model, the content models, RAG, LangGraph, Docker or Azure.")
FALLBACK_NOT_FOUND_TEXT = ("I couldn't find this in the project report right now. Try "
                           "rephrasing, or ask about a specific chapter or result.")
OUT_OF_SCOPE_TEXT = ("I can only answer questions about the BrandBridge AI project: what "
                     "was built, the data, the models, the results and the deployment.")
SERVER_ERROR_RETRY_MIN_SECONDS = 2.0
WIDER_RETRY_MIN_SECONDS = 3.0

# The FAQ lists alternative phrasings ("Also asked as: …") to help keyword search; they are
# not an answer, so the extractive fallback never quotes them.
CITATION_MARKS = re.compile(
    r"\s*(?:【[^】]*】|\[c\d+(?:\s*,\s*c\d+)*\]|\(c\d+(?:\s*,\s*c\d+)*\))")
ALSO_ASKED = re.compile(r"Also asked as:[^\n]*(\n|$)", re.IGNORECASE)

_llm_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="project-llm")
_cache = TTLCache(ttl_seconds=settings.project_cache_ttl_seconds, size=2000)


@dataclass
class ProjectAnswer:
    status: str  # ANSWERED | NOT_COVERED | OUT_OF_SCOPE
    answer: str
    citations: list[dict[str, Any]]
    fallback: str  # none | extractive | canned
    language: str
    cache_hit: bool = False
    widened: bool = False
    model: str | None = None
    error_category: str | None = None
    violations: list[str] = field(default_factory=list)
    llm_attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: dict[str, float] = field(default_factory=dict)


def _citation(chunk: RetrievedChunk) -> dict[str, Any]:
    return {"chunk_id": str(chunk.chunk_id), "document_id": str(chunk.document_id),
            "title": chunk.title, "section_title": chunk.section_title,
            "page_from": chunk.page_from, "page_to": chunk.page_to,
            "snippet": " ".join(chunk.text.split())[:200]}


def _limit_words(text: str, limit: int) -> str:
    words = text.split(" ")
    return text if len(words) <= limit else " ".join(words[:limit]).rstrip(",;:") + "…"


def _chat_model():
    """The chat model for the project assistant: PROJECT_LLM_* when set (e.g. Groq through
    its OpenAI-compatible endpoint), otherwise the app's LLM_* settings."""
    update: dict[str, Any] = {
        "llm_timeout_seconds": settings.project_llm_timeout_seconds,
        "llm_max_retries": 0,
        "llm_max_tokens": settings.project_llm_max_tokens,
    }
    if settings.project_llm_model:
        update.update({
            "llm_provider": settings.project_llm_provider,
            "llm_base_url": settings.project_llm_base_url,
            "llm_model": settings.project_llm_model,
            "llm_api_key": settings.project_llm_api_key,
            "llm_reasoning_effort": settings.project_llm_reasoning_effort,
        })
    config = settings.model_copy(update=update)
    return get_chat_model(config), config


class ProjectAssistantService:
    def __init__(self, db: Session, encoder: Any, *, chat_model: Any = None,
                 cache: TTLCache | None = None, llm_gate: Any = None) -> None:
        self._db = db
        self._retriever = Retriever(db, encoder)
        self._repo = ChunkSearchRepository(db)
        config = settings
        if chat_model is None and settings.rag_llm_enabled:
            chat_model, config = _chat_model()
        self._chat_model = chat_model
        info = model_info(config)
        self._provider = info["provider"]
        self._model = info["model"]
        self._cache = cache if cache is not None else _cache
        self._llm_gate = llm_gate
        self._logs = AILogRepository(db)
        self._scope = ProjectScope(document_ids=tuple(settings.project_doc_id_list))

    # ---- public -------------------------------------------------------------------------

    def answer(self, question: str) -> ProjectAnswer:
        started = time.perf_counter()
        deadline = time.monotonic() + settings.project_total_timeout_seconds
        timings: dict[str, float] = {}
        language = detect_language(question)
        decision = route_question(question)
        if decision.route == "GREETING":
            result = ProjectAnswer("ANSWERED", GREETING_REPLY, [], "canned", language)
            return self._finish(result, question, decision.route, [], started, timings)
        if decision.route == "REFUSE":
            result = ProjectAnswer("OUT_OF_SCOPE", REFUSE_REPLY, [], "canned", language)
            return self._finish(result, question, decision.route, [], started, timings)

        t = time.perf_counter()
        chunks = self._search(question, settings.project_top_k)
        timings["retrieve"] = round((time.perf_counter() - t) * 1000, 1)
        if not chunks:
            result = ProjectAnswer("NOT_COVERED", NOT_COVERED_TEXT, [], "none", language)
            return self._finish(result, question, "PROJECT", [], started, timings)

        result = self._generate(question, chunks, language, timings, deadline)
        if (result.status == "NOT_COVERED"
                and deadline - time.monotonic() >= WIDER_RETRY_MIN_SECONDS):
            t = time.perf_counter()
            wider = self._search(question, settings.project_wide_top_k, wide=True)
            timings["retrieve_wide"] = round((time.perf_counter() - t) * 1000, 1)
            if wider and {c.chunk_id for c in wider} != {c.chunk_id for c in chunks}:
                second = self._generate(question, wider, language, timings, deadline)
                second.widened = True
                if second.status == "ANSWERED":
                    result, chunks = second, wider
        return self._finish(result, question, "PROJECT", chunks, started, timings)

    # ---- retrieval ----------------------------------------------------------------------

    def _search(self, question: str, k: int, *, wide: bool = False) -> list[RetrievedChunk]:
        """Hybrid when the encoder is available, keyword-only otherwise. The keyword query is
        the question's content words plus the expansion terms (project_terms.expand)."""
        extra = expand(question, limit=24 if wide else 16)
        kw = keyword_query(" ".join([question, *extra]), max_terms=32 if wide else 24)
        n = settings.rag_candidates * (2 if wide else 1)
        qvec = self._retriever.embed(question)
        vector = (self._repo.vector_candidates(qvec, self._scope, n)
                  if qvec is not None else [])
        keyword = self._repo.keyword_candidates(kw, self._scope, n) if kw else []
        if not vector and not keyword:  # nothing matched the question's words: overview
            keyword = self._repo.keyword_candidates(" or ".join(OVERVIEW_TERMS),
                                                    self._scope, n)
        return self._retriever.fuse(vector, keyword, k, candidates=n)

    # ---- generation ---------------------------------------------------------------------

    def _cache_key(self, question: str, chunks: list[RetrievedChunk]) -> str:
        parts = [" ".join(question.lower().split()), PROMPT_VERSION, str(self._model)]
        for chunk in chunks:
            parts += [str(chunk.chunk_id), hashlib.sha256(chunk.text.encode()).hexdigest()]
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()

    def _generate(self, question: str, chunks: list[RetrievedChunk], language: str,
                  timings: dict[str, float], deadline: float) -> ProjectAnswer:
        cids = {f"c{i}": chunk for i, chunk in enumerate(chunks, start=1)}
        if not settings.rag_llm_enabled or self._chat_model is None:
            return self._extractive(question, cids, language, "llm_disabled")
        key = self._cache_key(question, chunks)
        cached = self._cache.get(key)
        if cached is not None:
            result = ProjectAnswer(**cached)
            result.citations = [_citation(cids[c]) for c in cached["citations"] if c in cids]
            result.cache_hit = True
            return result
        if self._llm_gate is not None:
            refused = self._llm_gate.acquire()  # "busy" | "daily_limit"
            if refused:
                return self._extractive(question, cids, language, refused)
            try:
                return self._call(question, key, cids, language, timings, deadline)
            finally:
                self._llm_gate.release()
        return self._call(question, key, cids, language, timings, deadline)

    def _call(self, question: str, key: str, cids: dict[str, RetrievedChunk], language: str,
              timings: dict[str, float], deadline: float) -> ProjectAnswer:
        messages = build_messages(question, [
            (cid, c.title, c.section_title, c.page_from, c.page_to, c.text)
            for cid, c in cids.items()])
        t = time.perf_counter()
        outcome = self._call_model(messages, deadline)
        timings["llm"] = round(timings.get("llm", 0) + (time.perf_counter() - t) * 1000, 1)
        if outcome is None:
            return self._extractive(question, cids, language, "timeout")
        if isinstance(outcome.result, ParseFailed):
            result = self._extractive(question, cids, language, outcome.result.category)
            result.llm_attempts = outcome.stats.attempts
            return result

        out: ProjectAnswerOutput = outcome.result
        texts = {cid: c.text for cid, c in cids.items()}
        violations = grounding.check(out.answer, out.citations, texts, out.status)
        extra_cited: list[str] = []
        if violations and all(v.code == "NUMBER_NOT_IN_CITED" for v in violations):
            # A long answer draws on several excerpts and may not list every one. A number is
            # still grounded when it is in ANY excerpt sent to the model (all are report
            # text); those excerpts are then cited too. A number in none stays a violation.
            if not grounding.check(out.answer, list(cids), texts, out.status):
                cited_numbers: set[str] = set()
                for cid in out.citations:
                    cited_numbers |= grounding.numbers(texts.get(cid.strip().lower(), ""))
                missing = grounding.numbers(out.answer) - cited_numbers
                extra_cited = [cid for cid, text in texts.items()
                               if missing & grounding.numbers(text)]
                violations = []
        if violations:
            result = self._extractive(question, cids, language, "grounding")
            result.violations = [v.code for v in violations]
        else:
            valid = [c.strip().lower() for c in out.citations if c.strip().lower() in cids]
            valid += [c for c in extra_cited if c not in valid]
            if out.status == "ANSWERED":
                text = _limit_words(CITATION_MARKS.sub("", out.answer).strip(),
                                   settings.project_max_answer_words)
                citations = [_citation(cids[c]) for c in valid]
            elif out.status == "OUT_OF_SCOPE":
                text, citations = out.answer.strip() or OUT_OF_SCOPE_TEXT, []
            else:
                text, citations = out.answer.strip() or NOT_COVERED_TEXT, []
            result = ProjectAnswer(out.status, text, citations, "none",
                                   out.language or language)
            self._cache.set(key, {
                "status": result.status, "answer": result.answer, "fallback": "none",
                "language": result.language,
                "citations": valid if out.status == "ANSWERED" else [],
                "model": self._model})
        result.model = self._model
        result.llm_attempts = outcome.stats.attempts
        result.input_tokens = outcome.stats.input_tokens
        result.output_tokens = outcome.stats.output_tokens
        return result

    def _call_model(self, messages, deadline: float):
        """Structured call within the request deadline; one retry on a server error."""
        first = None
        for attempt in (1, 2):
            left = deadline - time.monotonic()
            if left <= 0.5:
                return first
            future = _llm_pool.submit(extract_with_stats, ProjectAnswerOutput, messages,
                                      model=self._chat_model)
            try:
                outcome = future.result(timeout=min(left, settings.project_llm_timeout_seconds))
            except FutureTimeout:
                future.cancel()
                logger.info("project.answer model call passed its deadline")
                return None
            if (attempt == 1 and isinstance(outcome.result, ParseFailed)
                    and getattr(outcome.stats, "server_error", False)
                    and deadline - time.monotonic() >= SERVER_ERROR_RETRY_MIN_SECONDS):
                first = outcome
                continue
            return outcome
        return first

    def _extractive(self, question: str, cids: dict[str, RetrievedChunk], language: str,
                    category: str) -> ProjectAnswer:
        quote = extractive_answer(question,
                                  [(cid, ALSO_ASKED.sub("", c.text)) for cid, c in cids.items()],
                                  titles=[c.title for c in cids.values()])
        if quote is None:
            return ProjectAnswer("NOT_COVERED", FALLBACK_NOT_FOUND_TEXT, [], "extractive",
                                 language, model=self._model, error_category=category)
        return ProjectAnswer("ANSWERED", quote.answer,
                             [_citation(cids[c]) for c in quote.citations], "extractive",
                             language, model=self._model, error_category=category)

    # ---- logging ------------------------------------------------------------------------

    def _finish(self, result: ProjectAnswer, question: str, route: str,
                chunks: list[RetrievedChunk], started: float,
                timings: dict[str, float]) -> ProjectAnswer:
        timings["total"] = round((time.perf_counter() - started) * 1000, 1)
        result.latency_ms = timings
        try:
            self._logs.add(AIExecutionLog(
                workflow_type=WORKFLOW,
                subject_type="PROJECT",
                subject_id=None,
                actor_user_id=None,
                provider=self._provider if result.llm_attempts or result.cache_hit else None,
                model=result.model,
                prompt_version=PROMPT_VERSION,
                latency_ms=int(timings["total"]),
                input_tokens=result.input_tokens or None,
                output_tokens=result.output_tokens or None,
                status=result.status,
                error_category=result.error_category,
                correlation_id=hashlib.sha256(question.encode("utf-8")).hexdigest(),
                cache_hit=result.cache_hit if chunks else None,
                details={
                    "route": route,
                    "fallback": result.fallback,
                    "widened": result.widened,
                    "question_len": len(question),
                    "chunks": [{"id": str(c.chunk_id), "page": c.page_from,
                                "score": c.vector_score if c.vector_score is not None
                                else c.fused_score} for c in chunks],
                    "violations": result.violations,
                    "timings_ms": timings,
                },
            ))
            self._db.commit()
        except Exception as exc:  # logging must never break an answer
            self._db.rollback()
            logger.warning("project.answer log failed: %s", type(exc).__name__)
        return result
