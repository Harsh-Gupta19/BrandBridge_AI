""""Why this match?" for one stored pair (Build Manual F9; E02 for the brand, B12 for the creator).

1. Load the pair through ``DiscoveryService.match_detail``: it decides who may see it and shapes
   it for the caller. Anyone else gets ``DiscoveryNotFound`` (404), exactly like
   ``GET /matches/{campaign}/{creator}``.
2. Cached text first, keyed as F9 says on (match_score_id, viewer, prompt version): a model text
   that passed the check is reused while the process runs (``AI_EXPLANATION_CACHE_SECONDS``).
   No table: the data dictionary stores the facts (match_evidence), not the narrative, which is
   "generated on demand from evidence and nothing else". Temperature 0 keeps a regenerated text
   close to the first.
3. Otherwise build the typed ``MatchEvidence`` payload in code (``match_evidence``) from what that
   viewer's page shows: scores, the signals of the viewer's side, rules passed, review flags,
   price, evidence values, what is missing, when the match was computed. No names, no ids.
4. Ask the chain (explain_match_v1). If the model is off, fails, or writes a number that is not in
   the payload, use the template (``template_explanation``) built from the same payload; the
   structured panels under it on the page stay the actual explanation.
5. Log one ai_execution_logs row (no text), cache a passing model text, commit.

Layer rule: the service owns the transaction; the chain never touches the database.
"""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.explain_match import explain_match
from app.ai.chains.grounding_numbers import ungrounded_numbers
from app.ai.prompts.explain_match_v1 import (
    PROMPT_VERSION,
    CampaignFacts,
    EvidenceFact,
    Flag,
    MatchEvidence,
    PriceFacts,
    Scores,
    Signal,
    facts_json,
)
from app.core.config import settings
from app.models.user import User
from app.schemas.ai import MatchExplanationOut
from app.schemas.discovery import MatchDetail
from app.services.ai_chain_support import label, log_chain, long_date, note_for, whole
from app.services.discovery import DiscoveryService
from app.services.knowledge_answer import TTLCache

WORKFLOW = "EXPLAIN"  # ai_execution_logs.workflow_type (data dictionary)
_default_cache: TTLCache | None = None


def default_cache() -> TTLCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = TTLCache(settings.ai_explanation_cache_seconds)
    return _default_cache


def cache_key(detail: MatchDetail) -> str | None:
    """F9: (match_score_id, prompt_version), plus the viewer (each side has its own text)."""
    if detail.match_score_id is None:
        return None
    return f"{detail.match_score_id}:{detail.view}:{PROMPT_VERSION}"
MAX_SIGNALS_PER_SIDE = 5
MAX_EVIDENCE = 8
STRONG, WEAK = 60, 40  # percent


def _percent(value: Any) -> int:
    return whole(float(value or 0) * 100) or 0


def _features(detail: MatchDetail) -> list[tuple[str, dict[str, Any]]]:
    """(side, feature) for the sides this viewer may see, highest contribution first."""
    sides = ("brand", "creator") if detail.view == "brand" else ("creator",)
    out: list[tuple[str, dict[str, Any]]] = []
    for side in sides:
        features = [f for f in detail.components.get(side) or [] if isinstance(f, dict)]
        features.sort(key=lambda f: -float(f.get("contribution") or 0))
        out.extend((side, f) for f in features[:MAX_SIGNALS_PER_SIDE])
    return out


def match_evidence(detail: MatchDetail) -> MatchEvidence:
    """The whole prompt payload, built from the role-shaped match detail."""
    signals, missing = [], []
    for side, feature in _features(detail):
        name = label(feature.get("name"))
        if float(feature.get("confidence", 1) or 0) == 0:
            missing.append(f"{name} ({feature['note']})" if feature.get("note") else name)
            continue
        signals.append(Signal(side=side, name=name, value_pct=_percent(feature.get("value")),
                              note=feature.get("note")))
    if detail.content == "not_used_yet":
        missing.append("Content fit (the creator's posts are not analysed yet)")
    terms = detail.terms
    price = detail.components.get("price") or {}
    evidence = []
    for item in [e for e in detail.evidence if e.kind != "INFO"][:MAX_EVIDENCE]:
        value = item.value_text or (str(whole(item.value_numeric))
                                    if item.value_numeric is not None else None)
        evidence.append(EvidenceFact(kind=item.kind, label=item.label, value=value))
    rules = detail.components.get("rules") or {}
    return MatchEvidence(
        reader=detail.view,
        status="eligible" if detail.status == "eligible" else "needs review",
        scores=Scores(overall_pct=_percent(detail.reciprocal_score),
                      brand_side_pct=None if detail.brand_side_score is None
                      else _percent(detail.brand_side_score),
                      creator_side_pct=_percent(detail.creator_side_score)),
        campaign=CampaignFacts(
            deal_type=label(terms.collaboration_model) if terms and terms.collaboration_model
            else None,
            deliverables=[f"{d.get('count', 1)} x {label(d.get('content_type'))}"
                          for d in (terms.deliverables if terms else []) if d.get("content_type")],
            content_types=[label(t) for t in (terms.content_types if terms else [])],
            starts_on=long_date(terms.starts_on) if terms else None,
            ends_on=long_date(terms.ends_on) if terms else None),
        signals=signals,
        passed_rules=[label(r) for r in rules.get("PASS", [])],
        review_flags=[Flag(rule=label(r.rule), detail=r.detail) for r in detail.review_reasons],
        price=PriceFacts(band=label(price.get("band")) if price.get("band") else None,
                         creator_ask_inr=whole(price.get("ask")),
                         budget_per_creator_inr=whole(terms.budget_per_creator) if terms else None),
        evidence=evidence,
        content_fit=detail.content.get("reason") if isinstance(detail.content, dict) else None,
        missing=missing,
        computed_on=long_date(detail.computed_at),
    )


def template_explanation(facts: MatchEvidence) -> tuple[str, list[str], list[str]]:
    status = ("It meets the campaign's rules." if facts.status == "eligible"
              else "It needs a quick review before going ahead.")
    summary = f"Overall match: {facts.scores.overall_pct} %. {status}"
    strengths = [f"{s.name}: {s.value_pct} %" for s in facts.signals if s.value_pct >= STRONG][:3]
    watch_outs = [f.detail or f.rule for f in facts.review_flags][:3]
    if not watch_outs:
        watch_outs = [f"{s.name} is low ({s.value_pct} %)" for s in facts.signals
                      if s.value_pct < WEAK][:3]
    if not watch_outs:
        watch_outs = [f"Not known yet: {m}" for m in facts.missing][:2]
    return summary, strengths, watch_outs


class MatchExplanationService:
    def __init__(self, db: Session, *, discovery: Any = None, model: Any = DEFAULT_MODEL,
                 cache: TTLCache | None = None) -> None:
        self._db = db
        self._discovery = discovery or DiscoveryService(db)
        self._cache = cache if cache is not None else default_cache()
        self._model = model

    def explain(self, campaign_id: UUID, creator_id: UUID, actor: User, *,
                correlation_id: str | None = None) -> MatchExplanationOut:
        started = time.perf_counter()
        detail: MatchDetail = self._discovery.match_detail(campaign_id, creator_id, actor)
        key = cache_key(detail)
        cached = self._cache.get(key) if key else None
        if cached is not None:
            run_id = self._log(actor, campaign_id, None, None, [], started, correlation_id,
                               cache_hit=True)
            self._db.commit()
            return MatchExplanationOut(**{**cached, "cache_hit": True, "run_id": run_id})

        facts = match_evidence(detail)
        run = explain_match(facts, model=self._model)
        reason, violations = run.failure, []
        if run.output is not None:
            text = " ".join([run.output.summary, *run.output.strengths, *run.output.watch_outs])
            if ungrounded_numbers(text, facts_json(facts)):
                reason, violations = "numeric_validator_rejected", ["NUMBER_NOT_IN_FACTS"]
        run_id = self._log(actor, campaign_id, run, reason, violations, started, correlation_id)
        if reason is None and run.output is not None:
            out = MatchExplanationOut(summary=run.output.summary, strengths=run.output.strengths,
                                      watch_outs=run.output.watch_outs, source="ai",
                                      prompt_version=PROMPT_VERSION, run_id=run_id)
            if key:  # only model text that passed the check; a failure is tried again next time
                self._cache.set(key, out.model_dump(mode="json", exclude={"run_id"}))
        else:
            summary, strengths, watch_outs = template_explanation(facts)
            out = MatchExplanationOut(summary=summary, strengths=strengths,
                                      watch_outs=watch_outs, source="template",
                                      note=note_for(reason), prompt_version=PROMPT_VERSION,
                                      run_id=run_id)
        self._db.commit()
        return out

    def _log(self, actor: User, campaign_id: UUID, run, reason: str | None,
             violations: list[str], started: float, correlation_id: str | None, *,
             cache_hit: bool = False) -> UUID | None:
        return log_chain(self._db, workflow=WORKFLOW, actor_user_id=actor.id,
                         subject_type="campaign", subject_id=campaign_id,
                         prompt_version=PROMPT_VERSION, run=run, fallback_reason=reason,
                         violations=violations,
                         latency_ms=round((time.perf_counter() - started) * 1000),
                         correlation_id=correlation_id, cache_hit=cache_hit)
