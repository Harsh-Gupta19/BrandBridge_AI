"""B12 "The brief in short": a few plain points about one campaign's brief, for its matched
creator (or its brand). The brief itself stays on the page word for word under it.

1. Load the pair through ``DiscoveryService.match_detail``: it decides who may see it (the
   campaign's brand or the matched creator; anyone else gets ``DiscoveryNotFound``, 404).
2. Cached text first, keyed on the campaign, the prompt version and a hash of the facts: the
   points depend only on the campaign, so every creator shown it reads the same text.
3. Otherwise build the typed ``BriefFacts`` in code from the brief and the confirmed terms.
4. Ask the chain on the data route the router allows (the brief is text a brand typed, so it is
   real data). If the model is off, fails, or writes a number that is not in the facts, answer
   ``source="template"`` with no points: the screen then shows the brief alone.
5. Log one ai_execution_logs row (no text), cache a passing model text, commit.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.brief_summary import summarise_brief
from app.ai.chains.grounding_numbers import numbers_in, ungrounded_numbers
from app.ai.prompts.brief_summary_v1 import (
    MAX_BRIEF_CHARS,
    PROMPT_VERSION,
    BriefFacts,
    facts_json,
)
from app.core.config import settings
from app.models.user import User
from app.schemas.ai import BriefSummaryOut
from app.schemas.discovery import MatchDetail
from app.services.ai_chain_support import label, log_chain, long_date, match_route, note_for, whole
from app.services.ai_data_router import DataRouter
from app.services.discovery import DiscoveryService
from app.services.knowledge_answer import TTLCache

WORKFLOW = "BRIEF_SUMMARY"  # ai_execution_logs.workflow_type
_default_cache: TTLCache | None = None


def default_cache() -> TTLCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = TTLCache(settings.ai_explanation_cache_seconds)
    return _default_cache


def brief_facts(detail: MatchDetail) -> BriefFacts | None:
    """The prompt payload, or None when the campaign has no brief to summarise."""
    terms = detail.terms
    brief = (terms.brief or "").strip() if terms else ""
    if not terms or not brief:
        return None
    return BriefFacts(
        brief=brief[:MAX_BRIEF_CHARS],
        deal_type=label(terms.collaboration_model) if terms.collaboration_model else None,
        deliverables=[f"{d.get('count', 1)} x {label(d.get('content_type'))}"
                      for d in terms.deliverables if d.get("content_type")],
        content_types=[label(t) for t in terms.content_types],
        starts_on=long_date(terms.starts_on), ends_on=long_date(terms.ends_on),
        budget_per_creator_inr=whole(terms.budget_per_creator),
        payment_terms_days=terms.payment_terms_days,
        languages=list(terms.languages), rules=list(terms.rules))


def cache_key(campaign_id: UUID, facts: BriefFacts) -> str:
    digest = hashlib.sha256(facts_json(facts).encode()).hexdigest()[:16]
    return f"{campaign_id}:{PROMPT_VERSION}:{digest}"


class BriefSummaryService:
    def __init__(self, db: Session, *, discovery: Any = None, model: Any = DEFAULT_MODEL,
                 cache: TTLCache | None = None, router: Any = None) -> None:
        self._db = db
        self._discovery = discovery or DiscoveryService(db)
        self._cache = cache if cache is not None else default_cache()
        self._model = model
        self._router = router or DataRouter(db)

    def summarise(self, campaign_id: UUID, creator_id: UUID, actor: User, *,
                  correlation_id: str | None = None) -> BriefSummaryOut:
        started = time.perf_counter()
        detail: MatchDetail = self._discovery.match_detail(campaign_id, creator_id, actor)
        facts = brief_facts(detail)
        if facts is None:  # nothing to summarise; no model call, nothing logged
            return BriefSummaryOut(source="template", note="This campaign has no brief yet.",
                                   prompt_version=PROMPT_VERSION)
        key = cache_key(campaign_id, facts)
        cached = self._cache.get(key)
        if cached is not None:
            run_id = self._log(actor, campaign_id, None, None, [], started, correlation_id,
                               cache_hit=True)
            self._db.commit()
            return BriefSummaryOut(**{**cached, "cache_hit": True, "run_id": run_id})

        route, names = match_route(self._router, detail, user_text=True)
        run = summarise_brief(facts, route=route, placeholders=names, model=self._model)
        reason, violations = run.failure, []
        if run.output is not None and ungrounded_numbers(" ".join(run.output.points),
                                                         facts_json(facts)):
            reason, violations = "numeric_validator_rejected", ["NUMBER_NOT_IN_FACTS"]
        run_id = self._log(actor, campaign_id, run, reason, violations, started, correlation_id,
                           route=route)
        if reason is None and run.output is not None:
            points = [p.strip() for p in run.output.points if p.strip()]
            out = BriefSummaryOut(points=points,
                                  numbers_checked=len(numbers_in(" ".join(points))),
                                  source="ai", prompt_version=PROMPT_VERSION, run_id=run_id)
            self._cache.set(key, out.model_dump(mode="json", exclude={"run_id"}))
        else:
            out = BriefSummaryOut(source="template", note=note_for(reason, "the brief"),
                                  prompt_version=PROMPT_VERSION, run_id=run_id)
        self._db.commit()
        return out

    def _log(self, actor: User, campaign_id: UUID, run, reason: str | None,
             violations: list[str], started: float, correlation_id: str | None, *,
             cache_hit: bool = False, route: Any = None) -> UUID | None:
        return log_chain(self._db, workflow=WORKFLOW, actor_user_id=actor.id,
                         subject_type="campaign", subject_id=campaign_id,
                         prompt_version=PROMPT_VERSION, run=run, fallback_reason=reason,
                         violations=violations,
                         latency_ms=round((time.perf_counter() - started) * 1000),
                         correlation_id=correlation_id, cache_hit=cache_hit, route=route)
