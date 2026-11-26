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

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

import math
import re
from typing import Any
from uuid import UUID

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
MAX_CHUNKS = 20
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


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
