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

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ai_execution_log import AIExecutionLog

ROUTES = frozenset({"DOCUMENT", "SEARCH", "OPPORTUNITIES", "OUT_OF_SCOPE"})
# "template": a LangChain chain's plain-code text was used (docs/ai/langchain-chains.md).
FALLBACKS = frozenset({"none", "extractive", "search_only", "template"})
VIOLATION_CODES = frozenset({"UNKNOWN_CITATION", "NO_CITATION", "NUMBER_NOT_IN_CITED",
                             "NUMBER_NOT_IN_FACTS"})
TIMING_KEYS = frozenset({"retrieve", "llm", "total"})
PROVIDER_FAILURES = frozenset({"unconfigured", "timeout", "rate_limited", "auth", "unavailable",
                               "invalid_output", "error"})
# The chains' data route (app/ai/routing.py ROUTE_NAMES / ROUTE_REASONS); not RAG's "route".
LLM_ROUTES = frozenset({"main", "fallback", "none"})
LLM_ROUTE_REASONS = frozenset({"all_synthetic", "real_data_zdr", "real_data_no_zdr",
                               "real_data_no_fallback", "no_subjects"})
MAX_CHUNKS = 20
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# The HPC step profiler's request id (32 hex characters), only present while profiling, so a
# log row can be joined to its step trace (hpc/t2/traces).
TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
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
    if details.get("provider_fallback") in PROVIDER_FAILURES:
        out["provider_fallback"] = details["provider_fallback"]
    if details.get("llm_route") in LLM_ROUTES:
        out["llm_route"] = details["llm_route"]
    if details.get("llm_route_reason") in LLM_ROUTE_REASONS:
        out["llm_route_reason"] = details["llm_route_reason"]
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
    trace_id = details.get("trace_id")
    if isinstance(trace_id, str) and TRACE_ID_RE.match(trace_id):
        out["trace_id"] = trace_id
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
