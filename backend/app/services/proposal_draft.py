"""An editable first draft of a collaboration message for one stored match (Build Manual F10).

Either side drafts: the campaign's brand writes to the creator (an invitation, E02) and the
matched creator writes to the brand (a proposal, B12). Who may draft, and what they see, comes
from ``DiscoveryService.match_detail`` (anyone else gets ``DiscoveryNotFound``, 404).

The facts are typed (``ProposalFacts``): the campaign's confirmed terms, the creator's own active
rates and priced deliverables, why they were matched, the brand's content rules. Up to
``AI_GUIDELINE_CHUNKS`` excerpts of brand documents come from the RAG retriever in the sender's
own access scope (the brand: its documents; the creator: documents shared with creators on
campaigns they are linked to) and are sent as delimited reference data.

The chain (proposal_draft_v1) writes a subject and message; if it is off, fails, or writes a
number that is not in the facts or the excerpts, the template is used. Nothing is saved to
``proposals`` and nothing is sent: the sender edits and sends it (human approval, principle 5).
One ai_execution_logs row (no text).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.grounding_numbers import ungrounded_numbers
from app.ai.chains.proposal_draft import draft_proposal
from app.ai.prompts.proposal_draft_v1 import (
    PROMPT_VERSION,
    Guideline,
    ProposalFacts,
    facts_json,
    guidelines_text,
)
from app.ai.rag.scope import BrandScope, CreatorScope
from app.ai.routing import Placeholders
from app.core.config import settings
from app.models.user import User
from app.observability.steps import step, timed_step
from app.repositories.creator_repo import CreatorRepository
from app.schemas.ai import ProposalDraftOut
from app.schemas.discovery import MatchDetail
from app.services.ai_chain_support import (
    inr,
    label,
    log_chain,
    long_date,
    match_route,
    note_for,
    whole,
)
from app.services.ai_data_router import DataRouter
from app.services.discovery import DiscoveryService

logger = logging.getLogger(__name__)

WORKFLOW = "PROPOSAL_DRAFT"
MAX_RATES = 6
GUIDELINE_QUERY = "content guidelines, disclosure, do's and don'ts, tone and claims for {title}"

GuidelineLoader = Callable[[object, str, int], list[Guideline]]


def retrieve_guidelines(db: Session) -> GuidelineLoader:
    """Excerpts from the RAG retriever, or none when documents are off or unavailable."""

    def load(scope: object, query: str, k: int) -> list[Guideline]:
        if not settings.rag_enabled or k <= 0:
            return []
        try:
            from app.services.knowledge import default_encoder
            from app.services.retrieval import Retriever

            result = Retriever(db, default_encoder()).search(query, scope, k=k)
        except Exception as exc:  # retrieval degrades the draft, never fails it
            logger.warning("ai.proposal guidelines unavailable (%s)", type(exc).__name__)
            return []
        out = []
        for chunk in result.chunks[:k]:
            page = f", p. {chunk.page_from}" if chunk.page_from else ""
            out.append(Guideline(source=f"{chunk.title}{page}", text=chunk.text[:1200]))
        return out

    return load


def _deliverables(detail: MatchDetail) -> list[str]:
    terms = detail.terms
    return [f"{d.get('count', 1)} x {label(d.get('content_type'))}"
            for d in (terms.deliverables if terms else []) or [] if d.get("content_type")]


def proposal_facts(detail: MatchDetail, rates: list[Any]) -> ProposalFacts:
    """The draft's facts. The brand's invitation carries no prices: the brand sets the amount in
    its own field (E05 "You offer"), which may differ from the creator's card, so the message
    must not quote one. The creator's proposal (C01) offers their own priced deliverables."""
    terms = detail.terms
    sender = "brand" if detail.view == "brand" else "creator"
    price = detail.components.get("price") or {}
    priced = []
    for line in (terms.price_lines if terms else []):
        name = f"{line.count} x {label(line.content_type)}"
        if line.rate is not None and line.total is not None:
            priced.append(f"{name} at {inr(line.rate)} = {inr(line.total)}")
    if sender == "brand":
        priced, rates, price = [], [], {}
    why = []
    if sender == "brand":
        strongest = sorted((f for f in detail.components.get("brand") or []
                            if isinstance(f, dict)),
                           key=lambda f: -float(f.get("contribution") or 0))[:2]
        why = [label(f.get("name")) for f in strongest]
    return ProposalFacts(
        sender=sender,
        brand_name=(terms.brand_name if terms else None) or "our brand",
        creator_name=detail.creator_name or "there",
        campaign_title=terms.campaign_title if terms else "our campaign",
        deal_type=label(terms.collaboration_model) if terms and terms.collaboration_model
        else None,
        deliverables=_deliverables(detail),
        starts_on=long_date(terms.starts_on) if terms else None,
        ends_on=long_date(terms.ends_on) if terms else None,
        payment_within_days=terms.payment_terms_days if terms else None,
        creator_rates=[f"{label(getattr(r.platform, 'value', r.platform))} "
                       f"{label(getattr(r.content_type, 'value', r.content_type))}: "
                       f"{inr(r.rate_amount)}" for r in rates[:MAX_RATES]],
        priced_deliverables=priced,
        creator_ask_inr=whole(price.get("ask")),
        why_this_creator=why,
        brand_rules=list(terms.rules if terms else [])[:5],
    )


def template_proposal(facts: ProposalFacts) -> tuple[str, str]:
    dates = (f"The campaign runs from {facts.starts_on} to {facts.ends_on}."
             if facts.starts_on and facts.ends_on else None)
    asks = ("We are looking for: " + ", ".join(facts.deliverables) + "."
            if facts.deliverables else None)
    if facts.sender == "brand":
        subject = f"Collaboration invite: {facts.campaign_title}"
        body = [f"Hi {facts.creator_name},",
                f"We are {facts.brand_name} and we would like to invite you to our campaign "
                f"\"{facts.campaign_title}\".", asks, dates,
                "If this sounds interesting, reply here and we can agree the details together.",
                f"Thanks,\n{facts.brand_name}"]
    else:
        offer = ("For this campaign I can offer: " + "; ".join(facts.priced_deliverables) + "."
                 if facts.priced_deliverables else asks)
        subject = f"Proposal for {facts.campaign_title}"
        body = [f"Hi {facts.brand_name} team,",
                f"I'm {facts.creator_name} and I'd like to take part in your campaign "
                f"\"{facts.campaign_title}\".", offer, dates,
                "Happy to talk about the details and adjust the plan to what works for you.",
                f"Thanks,\n{facts.creator_name}"]
    return subject, "\n\n".join(part for part in body if part)


class ProposalDraftService:
    def __init__(self, db: Session, *, discovery: Any = None, creators: Any = None,
                 guidelines: GuidelineLoader | None = None, model: Any = DEFAULT_MODEL,
                 router: Any = None) -> None:
        self._db = db
        self._discovery = discovery or DiscoveryService(db)
        self._creators = creators or CreatorRepository(db)
        self._guidelines = guidelines or retrieve_guidelines(db)
        self._model = model
        self._router = router or DataRouter(db)

    @timed_step("chain.proposal_draft_v1")
    def draft(self, actor: User, campaign_id: UUID, creator_id: UUID, *,
              correlation_id: str | None = None) -> ProposalDraftOut:
        started = time.perf_counter()
        with step("chain.build_facts"):
            detail: MatchDetail = self._discovery.match_detail(campaign_id, creator_id, actor)
            facts = proposal_facts(detail, self._creators.list_active_rates(creator_id))
        scope = (BrandScope(detail.terms.brand_id) if facts.sender == "brand" and detail.terms
                 else CreatorScope(creator_id))
        with step("chain.guidelines"):  # RAG retrieval of brand / creator guidance
            guidelines = self._guidelines(
                scope, GUIDELINE_QUERY.format(title=facts.campaign_title),
                settings.ai_guideline_chunks)
        route, _ = match_route(self._router, detail)
        names = Placeholders.build(
            brands=[facts.brand_name, detail.terms.brand_name if detail.terms else None],
            people=[facts.creator_name, detail.creator_name])
        run = draft_proposal(facts, guidelines, route=route, placeholders=names, model=self._model)
        reason, violations = run.failure, []
        with step("chain.parse_validate"):
            allowed = f"{facts_json(facts)}\n{guidelines_text(guidelines)}"
            if run.output is not None and ungrounded_numbers(
                    f"{run.output.subject} {run.output.message}", allowed):
                reason, violations = "numeric_validator_rejected", ["NUMBER_NOT_IN_FACTS"]
        with step("chain.log_write"):
            run_id = log_chain(self._db, workflow=WORKFLOW, actor_user_id=actor.id,
                               subject_type="campaign", subject_id=campaign_id,
                               prompt_version=PROMPT_VERSION, run=run, fallback_reason=reason,
                               violations=violations,
                               latency_ms=round((time.perf_counter() - started) * 1000),
                               correlation_id=correlation_id, route=route)
            self._db.commit()
        if reason is None and run.output is not None:
            return ProposalDraftOut(sender=facts.sender, subject=run.output.subject,
                                    message=run.output.message, source="ai",
                                    prompt_version=PROMPT_VERSION,
                                    guideline_sources=[g.source for g in guidelines],
                                    run_id=run_id)
        with step("chain.fallback_template", reason=reason):
            subject, message = template_proposal(facts)
        return ProposalDraftOut(sender=facts.sender, subject=subject, message=message,
                                source="template", note=note_for(reason, "the campaign terms"),
                                prompt_version=PROMPT_VERSION, run_id=run_id)
