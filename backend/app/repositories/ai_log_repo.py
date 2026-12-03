"""Repository for ai_execution_logs.

``details`` (0017_rag_documents) accepts only whitelisted keys with checked types; anything else is
dropped, so no question text, chunk text or answer text can be stored:

    route        one of ROUTES
    fallback     one of FALLBACKS
    question_len int (characters)
    chunks       [{"id": <uuid string>, "score": <number>}], at most MAX_CHUNKS
    violations   [<code>], codes from VIOLATION_CODES only
    timings_ms   {"retrieve" | "llm" | "total": <number>}
    provider_fallback  one of PROVIDER_FAILURES: why the first LLM provider was skipped and the
                 fallback provider answered (the row's model is the fallback's)
    llm_route    one of LLM_ROUTES: the chains' data route (main / fallback / none)
    llm_route_reason  one of LLM_ROUTE_REASONS: why that route
    llm_order    one of LLM_ORDERS (AI_PROVIDER_ORDER); llm_slot  one of LLM_SLOTS: who answered
    llm_provider · llm_model  names only (NAME_RE)
    provider_attempts  [{"slot": LLM_SLOTS, "outcome": ATTEMPT_OUTCOMES}], at most MAX_ATTEMPTS

The LangGraph campaign-match flow (workflow_type MATCH_GRAPH) adds ids only:

    run_id       <uuid string>: the run every row of one flow belongs to
    node         one of GRAPH_NODES
    state        one of RUN_STATES (where the run stands after this node)
    candidates · selected · proposals   [<uuid string>], at most MAX_IDS

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

import math
import re
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_execution_log import AIExecutionLog

ROUTES = frozenset({"DOCUMENT", "SEARCH", "OPPORTUNITIES", "OUT_OF_SCOPE",
                    "PROJECT", "GREETING", "REFUSE"})
# "template": a LangChain chain's plain-code text was used (docs/ai/langchain-chains.md).
FALLBACKS = frozenset({"none", "extractive", "search_only", "template", "canned"})
VIOLATION_CODES = frozenset({"UNKNOWN_CITATION", "NO_CITATION", "NUMBER_NOT_IN_CITED",
                             "NUMBER_NOT_IN_FACTS"})
TIMING_KEYS = frozenset({"retrieve", "llm", "total"})
PROVIDER_FAILURES = frozenset({"unconfigured", "timeout", "rate_limited", "auth", "unavailable",
                               "invalid_output", "error"})
# The chains' data route (app/ai/routing.py ROUTE_NAMES / ROUTE_REASONS); not RAG's "route".
LLM_ROUTES = frozenset({"main", "fallback", "none"})
LLM_ROUTE_REASONS = frozenset({"all_synthetic", "real_data_zdr", "real_data_no_zdr",
                               "real_data_no_fallback", "no_subjects"})
# Task C (groq_first): the provider order, the slot that answered and each attempt's outcome.
LLM_ORDERS = frozenset({"groq_first", "gemini_first"})
LLM_SLOTS = frozenset({"groq_primary", "groq_secondary", "gemini"})
ATTEMPT_OUTCOMES = PROVIDER_FAILURES | {"ok", "blocked", "cooldown", "token_budget",
                                        "time_budget"}
MAX_ATTEMPTS = 4
# RAG_ASK: model requests for one answer, the structured-output method that answered, and the
# provider codes of requests whose generation was refused (identifiers only, never the text).
STRUCTURED_MODES = frozenset({"json_schema", "function_calling"})
GENERATION_ERROR_CODES = frozenset({"json_validate_failed", "tool_use_failed"})
MAX_REQUEST_ATTEMPTS = 10
NAME_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,80}$")  # a provider or model name, nothing else
MAX_CHUNKS = 20
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Build Manual F12 node names, in order.
GRAPH_NODES = frozenset({
    "parse_campaign", "validate_requirements", "search_creators", "load_cached_metrics",
    "calculate_ml_match", "calculate_semantic_similarity", "combine_reciprocal",
    "generate_explanation", "retrieve_brand_guidelines", "human_approval",
    "generate_proposal_draft",
})
RUN_STATES = frozenset({"running", "needs_confirmation", "waiting_for_approval", "approved",
                        "rejected", "completed", "failed"})
ID_LISTS = ("candidates", "selected", "proposals")
MAX_IDS = 20


def _uuid(value: Any) -> str | None:
    text = str(value or "").lower()
    return text if UUID_RE.match(text) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def sanitize_details(details: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only whitelisted keys and well-typed values; drop everything else."""
    if not isinstance(details, dict):
        return {}
    out: dict[str, Any] = {}
    if details.get("route") in ROUTES:
        out["route"] = details["route"]
    if details.get("fallback") in FALLBACKS:
        out["fallback"] = details["fallback"]
    length = details.get("question_len")
    if isinstance(length, int) and not isinstance(length, bool) and length >= 0:
        out["question_len"] = length
    chunks = details.get("chunks")
    if isinstance(chunks, list):
        kept = []
        for item in chunks[:MAX_CHUNKS]:
            if not isinstance(item, dict):
                continue
            chunk_id, score = str(item.get("id", "")).lower(), _number(item.get("score"))
            if UUID_RE.match(chunk_id) and score is not None:
                kept.append({"id": chunk_id, "score": round(score, 6)})
        out["chunks"] = kept
    violations = details.get("violations")
    if isinstance(violations, list):
        out["violations"] = [v for v in violations if v in VIOLATION_CODES]
    timings = details.get("timings_ms")
    if isinstance(timings, dict):
        out["timings_ms"] = {k: round(n, 1) for k, v in timings.items()
                             if k in TIMING_KEYS and (n := _number(v)) is not None}
    attempts_made = details.get("attempts")
    if (isinstance(attempts_made, int) and not isinstance(attempts_made, bool)
            and 0 <= attempts_made <= MAX_REQUEST_ATTEMPTS):
        out["attempts"] = attempts_made
    if details.get("mode_used") in STRUCTURED_MODES:
        out["mode_used"] = details["mode_used"]
    codes = details.get("error_codes")
    if isinstance(codes, list):
        kept_codes = [c for c in codes if c in GENERATION_ERROR_CODES][:3]
        if kept_codes:
            out["error_codes"] = kept_codes
    if details.get("provider_fallback") in PROVIDER_FAILURES:
        out["provider_fallback"] = details["provider_fallback"]
    if details.get("llm_route") in LLM_ROUTES:
        out["llm_route"] = details["llm_route"]
    if details.get("llm_route_reason") in LLM_ROUTE_REASONS:
        out["llm_route_reason"] = details["llm_route_reason"]
    if details.get("llm_order") in LLM_ORDERS:
        out["llm_order"] = details["llm_order"]
    if details.get("llm_slot") in LLM_SLOTS:
        out["llm_slot"] = details["llm_slot"]
    for key in ("llm_provider", "llm_model"):
        if isinstance(details.get(key), str) and NAME_RE.match(details[key]):
            out[key] = details[key]
    attempts = details.get("provider_attempts")
    if isinstance(attempts, list):
        out["provider_attempts"] = [
            {"slot": a["slot"], "outcome": a["outcome"]} for a in attempts[:MAX_ATTEMPTS]
            if isinstance(a, dict) and a.get("slot") in LLM_SLOTS
            and a.get("outcome") in ATTEMPT_OUTCOMES]
    if (run_id := _uuid(details.get("run_id"))) is not None:
        out["run_id"] = run_id
    if details.get("node") in GRAPH_NODES:
        out["node"] = details["node"]
    if details.get("state") in RUN_STATES:
        out["state"] = details["state"]
    for key in ID_LISTS:
        items = details.get(key)
        if isinstance(items, list):
            out[key] = [i for i in (_uuid(x) for x in items[:MAX_IDS]) if i]
    return out


class AILogRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def add(self, log: AIExecutionLog) -> AIExecutionLog:
        log.details = sanitize_details(log.details)
        self._db.add(log)
        self._db.flush()
        return log

    def get(self, log_id: UUID) -> AIExecutionLog | None:
        return self._db.get(AIExecutionLog, log_id)

    def run_rows(self, run_id: UUID, workflow_type: str) -> list[AIExecutionLog]:
        """Every row of one graph run, oldest first (details.run_id)."""
        return list(self._db.scalars(
            select(AIExecutionLog)
            .where(AIExecutionLog.workflow_type == workflow_type,
                   AIExecutionLog.details["run_id"].as_string() == str(run_id))
            .order_by(AIExecutionLog.created_at, AIExecutionLog.id)
        ))

    def usage_by_day(self, since) -> list[tuple]:
        """(day, workflow_type, model, calls, model_calls, input_tokens, output_tokens,
        template_answers) per day / workflow / model since ``since`` (Task C usage report).
        ``model_calls``: rows where a model was called (a model is recorded)."""
        day = func.date(AIExecutionLog.created_at)  # a date on Postgres, 'YYYY-MM-DD' on SQLite
        return [tuple(r) for r in self._db.execute(
            select(day, AIExecutionLog.workflow_type, AIExecutionLog.model,
                   func.count(),
                   func.count(AIExecutionLog.model),
                   func.coalesce(func.sum(AIExecutionLog.input_tokens), 0),
                   func.coalesce(func.sum(AIExecutionLog.output_tokens), 0),
                   func.count().filter(AIExecutionLog.status == "FALLBACK"))
            .where(AIExecutionLog.created_at >= since)
            .group_by(day, AIExecutionLog.workflow_type, AIExecutionLog.model)
            .order_by(day, AIExecutionLog.workflow_type, AIExecutionLog.model)).all()]
