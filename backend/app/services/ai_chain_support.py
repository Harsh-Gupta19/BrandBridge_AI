"""Shared by the LangChain chain services: how numbers are written in facts and templates, the
plain-language notes shown when a template is used, and the ai_execution_logs row.

A log row (Build Manual §11.2) holds the workflow, subject, actor, provider, model, prompt
version, latency, tokens, estimated cost, status (OK / FALLBACK), the reason, the request's
correlation_id and the whitelisted details (fallback, violations, timings). Never the facts, the
brief or the answer.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import ChainRun
from app.ai.routing import Placeholders, Route, Subjects
from app.core.config import settings
from app.models.ai_execution_log import AIExecutionLog
from app.observability.steps import current_trace_id
from app.repositories.ai_log_repo import AILogRepository

logger = logging.getLogger(__name__)

# Why the template was used, in plain words (shown under the card). {what}: "the match data".
NOTES = {
    "unconfigured": "Written from {what}. The AI assistant isn't set up.",
    "numeric_validator_rejected": "Written from {what}, because the AI text didn't match the numbers.",
    "not_routed": "Written from {what}. The AI assistant isn't used for this data.",
}
DEFAULT_NOTE = "Written from {what}. The AI assistant is unavailable right now."


def note_for(reason: str | None, what: str = "the match data") -> str | None:
    if reason is None:
        return None
    return NOTES.get(reason, DEFAULT_NOTE).format(what=what)


def whole(value: Any) -> int | None:
    try:
        return None if value is None else round(float(value))
    except (TypeError, ValueError):
        return None


def pct(value: Any) -> str:
    """0.734 -> "73 %"."""
    number = whole(float(value) * 100) if value is not None else None
    return "–" if number is None else f"{number} %"


def inr(value: Any) -> str:
    """150000 -> "₹1,50,000" (Indian grouping), whole rupees."""
    amount = whole(value)
    if amount is None:
        return "–"
    digits = str(abs(amount))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join([*groups, tail])
    return f"{'-' if amount < 0 else ''}₹{digits}"


def long_date(value: date | datetime | None) -> str | None:
    """2026-11-15 -> "15 November 2026". Facts carry dates written out, never as 2026-11-15:
    otherwise the month (11) would count as a known number and a wrong day ("11 Nov") would pass
    the number check."""
    if value is None:
        return None
    day = value.date() if isinstance(value, datetime) else value
    return f"{day.day} {day:%B %Y}"


def label(name: str | None) -> str:
    """budget_fit -> "Budget fit"."""
    text = (name or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:].lower() if text else ""


def estimated_cost(run: ChainRun | None) -> Decimal | None:
    rate_in, rate_out = settings.ai_cost_per_1k_input_tokens, settings.ai_cost_per_1k_output_tokens
    if run is None or not run.stats.attempts or (rate_in <= 0 and rate_out <= 0):
        return None
    cost = (run.stats.input_tokens * rate_in + run.stats.output_tokens * rate_out) / 1000
    return Decimal(str(round(cost, 5)))


def match_route(router: Any, detail: Any, *, user_text: bool = False) -> tuple[Route, Placeholders]:
    """The data route for a call about one match (campaign, its brand, the creator) and the
    placeholders for the brand's and the creator's names. ``user_text``: the call also carries
    text a user typed (e.g. the brief)."""
    terms = getattr(detail, "terms", None)
    subjects = Subjects.of(creators=[detail.creator_id],
                           brands=[terms.brand_id if terms else None],
                           campaigns=[detail.campaign_id], user_text=user_text)
    names = Placeholders.build(brands=[terms.brand_name if terms else None],
                               people=[getattr(detail, "creator_name", None)])
    return router.route(subjects), names


def log_chain(db: Session, *, workflow: str, actor_user_id: UUID | None, subject_type: str | None,
              subject_id: UUID | None, prompt_version: str, run: ChainRun | None,
              fallback_reason: str | None, violations: list[str], latency_ms: int,
              correlation_id: str | None = None, cache_hit: bool = False,
              route: Route | None = None) -> UUID | None:
    """Add the log row (the caller commits) and return its id, the run id. A logging failure
    never fails the request (it returns None). When the fallback provider answered, provider
    and model are the fallback's and details.provider_fallback says why. details.llm_route and
    llm_route_reason name the data route (app/ai/routing.py); never ids or text."""
    stats = run.stats if run is not None else None
    called = bool(stats and stats.attempts)
    try:
        row = AILogRepository(db).add(AIExecutionLog(
            workflow_type=workflow,
            subject_type=subject_type,
            subject_id=subject_id,
            actor_user_id=actor_user_id,
            provider=stats.provider if called else None,
            model=stats.model if called else None,
            prompt_version=prompt_version,
            latency_ms=latency_ms,
            input_tokens=(stats.input_tokens or None) if called else None,
            output_tokens=(stats.output_tokens or None) if called else None,
            estimated_cost=estimated_cost(run),
            status="FALLBACK" if fallback_reason else "OK",
            error_category=fallback_reason,
            correlation_id=(correlation_id or None) and correlation_id[:64],
            cache_hit=cache_hit,
            details={
                "fallback": "template" if fallback_reason else "none",
                "violations": violations,
                "timings_ms": {"llm": stats.latency_ms if stats else 0, "total": latency_ms},
                # the first provider failed and the fallback provider answered (or tried)
                "provider_fallback": run.fell_back_from if run is not None else None,
                "trace_id": current_trace_id(),  # HPC profiler only; None (dropped) when off
                "llm_route": route.name if route else None,
                "llm_route_reason": route.reason if route else None,
                # Task C: who was tried and who answered (names and outcomes only)
                "llm_order": settings.ai_provider_order if run is not None and run.trail
                else None,
                "llm_slot": run.slot if run is not None else None,
                "llm_provider": stats.provider if called else None,
                "llm_model": stats.model if called else None,
                "provider_attempts": [{"slot": s, "outcome": o} for s, o in run.trail]
                if run is not None else [],
            },
        ))
        return row.id
    except Exception:  # never let the audit row break the answer
        logger.exception("ai.chain log failed workflow=%s", workflow)
        db.rollback()
        return None
