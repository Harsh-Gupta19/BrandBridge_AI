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
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.explain_match import explain_match
from app.ai.chains.grounding_numbers import numbers_in, ungrounded_numbers
from app.ai.parallel import Failed, ordered_map, unwrap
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
from app.observability.steps import step, timed_step
from app.schemas.ai import MatchExplanationOut
from app.schemas.discovery import MatchDetail
from app.services.ai_chain_support import (
    label,
    log_chain,
    long_date,
    match_route,
    note_for,
    whole,
)
from app.services.ai_data_router import DataRouter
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
STRONG = 60  # percent: a signal the template sentence names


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


def template_explanation(facts: MatchEvidence) -> str:
    """A plain sentence for API callers (the LangGraph flow) when the model's is not usable.
    E02 does not show it: the screen falls back to the evidence list only."""
    strong = [f"{s.name.lower()} {s.value_pct} %" for s in facts.signals if s.value_pct >= STRONG]
    reason = f", with {' and '.join(strong[:2])}" if strong else ""
    status = "" if facts.status == "eligible" else " It needs a quick review before going ahead."
    return f"Overall match {facts.scores.overall_pct} %{reason}.{status}"


@dataclass(frozen=True)
class _Pending:
    """What the model call needs, read on the request thread."""

    key: str | None
    facts: MatchEvidence
    route: Any = None  # the data route (app/ai/routing.py), read here: the router uses the DB
    names: Any = None  # placeholders for the brand's and the creator's names


class MatchExplanationService:
    def __init__(self, db: Session, *, discovery: Any = None, model: Any = DEFAULT_MODEL,
                 cache: TTLCache | None = None, router: Any = None) -> None:
        self._db = db
        self._discovery = discovery or DiscoveryService(db)
        self._cache = cache if cache is not None else default_cache()
        self._model = model
        self._router = router or DataRouter(db)

    @timed_step("chain.explain_match_v1")
    def explain(self, campaign_id: UUID, creator_id: UUID, actor: User, *,
                correlation_id: str | None = None) -> MatchExplanationOut:
        started = time.perf_counter()
        pending = self._prepare(campaign_id, creator_id, actor)
        if isinstance(pending, MatchExplanationOut):  # a cache hit
            return self._finish_cached(pending, actor, campaign_id, started, correlation_id)
        run, reason, violations = self._generate(pending)
        return self._finish(pending, run, reason, violations, actor, campaign_id, started,
                            correlation_id)

    def explain_many(self, campaign_id: UUID, creator_ids: list[UUID], actor: User, *,
                     workers: int, correlation_id: str | None = None,
                     step_name: str = "chain.explain_match_v1.item"
                     ) -> list[MatchExplanationOut]:
        """HPC P9 O2: ``[explain(…, c) for c in creator_ids]`` with the model calls overlapped.
        The reads (match detail, cache) and the writes (log row, cache, commit) stay on this
        thread, one creator after another in order, as in the loop; only the chain calls, which
        touch no session, run on up to ``workers`` threads. Same outputs and rows as the loop;
        the first error is raised in order (rows of the creators before it are written)."""
        started = [time.perf_counter()] * len(creator_ids)
        prepared: list[Any] = []
        for creator_id in creator_ids:
            try:
                prepared.append(self._prepare(campaign_id, creator_id, actor))
            except Exception as exc:  # raised in order below, like the loop
                prepared.append(Failed(exc))
        to_generate = [(i, p) for i, p in enumerate(prepared) if isinstance(p, _Pending)]

        def generate(pair: tuple[int, _Pending]):
            i, pending = pair
            with step(f"{step_name}[{i}]"):
                return self._generate(pending)

        generated = dict(zip([i for i, _ in to_generate],
                             ordered_map(generate, to_generate, workers=workers,
                                         thread_name="explain"), strict=True))
        outs = []
        for i, pending in enumerate(prepared):
            pending = unwrap(pending)
            if isinstance(pending, MatchExplanationOut):
                outs.append(self._finish_cached(pending, actor, campaign_id, started[i],
                                                correlation_id))
                continue
            run, reason, violations = unwrap(generated[i])
            outs.append(self._finish(pending, run, reason, violations, actor, campaign_id,
                                     started[i], correlation_id))
        return outs

    # ---- the three parts of one explanation: reads, model call (no DB), writes -----------

    def _prepare(self, campaign_id: UUID, creator_id: UUID,
                 actor: User) -> _Pending | MatchExplanationOut:
        with step("chain.build_facts"):
            detail: MatchDetail = self._discovery.match_detail(campaign_id, creator_id, actor)
        with step("chain.cache_lookup") as s:
            key = cache_key(detail)
            cached = self._cache.get(key) if key else None
            s.set(cache_hit=cached is not None)
        if cached is not None:
            return MatchExplanationOut(**{**cached, "cache_hit": True})
        with step("chain.facts_payload"):
            facts = match_evidence(detail)
        with step("chain.data_route"):
            route, names = match_route(self._router, detail)
        return _Pending(key, facts, route, names)

    def _generate(self, pending: _Pending) -> tuple[Any, str | None, list[str]]:
        """The chain call and the number check: no database, safe on another thread."""
        run = explain_match(pending.facts, route=pending.route, placeholders=pending.names,
                            model=self._model)
        reason, violations = run.failure, []
        with step("chain.parse_validate"):
            if run.output is not None and ungrounded_numbers(run.output.summary,
                                                             facts_json(pending.facts)):
                reason, violations = "numeric_validator_rejected", ["NUMBER_NOT_IN_FACTS"]
        return run, reason, violations

    def _finish_cached(self, cached: MatchExplanationOut, actor: User, campaign_id: UUID,
                       started: float, correlation_id: str | None) -> MatchExplanationOut:
        with step("chain.log_write"):
            run_id = self._log(actor, campaign_id, None, None, [], started, correlation_id,
                               cache_hit=True)
            self._db.commit()
        return cached.model_copy(update={"run_id": run_id})

    def _finish(self, pending: _Pending, run, reason: str | None, violations: list[str],
                actor: User, campaign_id: UUID, started: float,
                correlation_id: str | None) -> MatchExplanationOut:
        facts, key = pending.facts, pending.key
        with step("chain.log_write"):
            run_id = self._log(actor, campaign_id, run, reason, violations, started,
                               correlation_id, route=pending.route)
        if reason is None and run.output is not None:
            out = MatchExplanationOut(summary=run.output.summary,
                                      numbers_checked=len(numbers_in(run.output.summary)),
                                      source="ai", prompt_version=PROMPT_VERSION, run_id=run_id)
            if key:  # only model text that passed the check; a failure is tried again next time
                self._cache.set(key, out.model_dump(mode="json", exclude={"run_id"}))
        else:
            with step("chain.fallback_template", reason=reason):
                out = MatchExplanationOut(summary=template_explanation(facts),
                                          source="template", note=note_for(reason),
                                          prompt_version=PROMPT_VERSION, run_id=run_id)
        with step("chain.commit"):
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
