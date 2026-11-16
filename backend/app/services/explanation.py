"""Grounded explanations for a match (Build Manual F9, track 5b).

For one match_scores row the service builds an evidence packet from stored values only
(components, evidence rows, the creator and campaign), asks the configured provider for two
sentences, checks every number in the answer against the packet, and stores the result on
the score row (``components["explanation"]``) with one ai_execution_logs row:

    status GENERATED   the provider answered and every number was backed by the packet
    status FALLBACK    no provider, a provider error, or an unbacked number: the deterministic
                       text rendered from the same packet is stored instead
    status FAILED      the row could not be built at all (never the user's problem: the API
                       still returns a fallback text)

An explanation is generated once and read back afterwards; ``force`` regenerates.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.llm.grounding import (
    PROMPT_VERSION,
    EvidencePacket,
    Fact,
    fallback_text,
    packet_summary,
    render_prompt,
    unsupported_numbers,
)
from app.ai.llm.provider import LLMError, LLMProvider, get_provider
from app.models.ai_execution_log import AIExecutionLog
from app.models.match_score import MatchScore
from app.models.user import User
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository

logger = logging.getLogger(__name__)

WORKFLOW = "EXPLANATION"
SUBJECT = "MATCH_SCORE"
STATE_VERSION = "explain-state-v1"
MAX_TOKENS = 220


class ExplanationError(Exception):
    pass


class ExplanationForbiddenError(ExplanationError):
    pass


@dataclass(frozen=True)
class Explanation:
    match_score_id: UUID
    audience: str
    text: str
    status: str  # GENERATED | FALLBACK
    provider: str | None
    model: str | None
    prompt_version: str
    checked_numbers: int
    unsupported_numbers: list[float]
    created_at: datetime
    facts: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "status": self.status,
            "audience": self.audience,
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "checked_numbers": self.checked_numbers,
            "unsupported_numbers": self.unsupported_numbers,
            "created_at": self.created_at.isoformat(),
            "facts": self.facts,
        }


class ExplanationService:
    """Owns the transaction."""

    def __init__(
        self, db: Session, provider: LLMProvider | None = None, *, use_configured: bool = True
    ) -> None:
        self._db = db
        self._provider = (
            provider if provider is not None else (get_provider() if use_configured else None)
        )
        self._matches = MatchRepository(db)
        self._creators = CreatorRepository(db)
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._logs = AILogRepository(db)

    # ---- entry points ------------------------------------------------------------------

    def for_brand(
        self, user: User, campaign_id: UUID, creator_id: UUID, *, force: bool = False
    ) -> Explanation:
        campaign = self._campaigns.get(campaign_id)
        brand = self._brands.get_by_user(user.id)
        if campaign is None or brand is None or campaign.brand_profile_id != brand.id:
            raise ExplanationForbiddenError("This is not your campaign.")
        row = self._row(campaign_id, creator_id, "BRAND_TO_CREATOR")
        return self.explain(row, audience="BRAND", actor=user, force=force)

    def for_creator(self, user: User, campaign_id: UUID, *, force: bool = False) -> Explanation:
        profile = self._creators.get_by_user(user.id)
        if profile is None:
            raise ExplanationError("Create your creator profile first.")
        row = self._row(campaign_id, profile.id, "CREATOR_TO_BRAND")
        return self.explain(row, audience="CREATOR", actor=user, force=force)

    def _row(self, campaign_id: UUID, creator_id: UUID, direction: str) -> MatchScore:
        rows = [
            r
            for r in self._matches.pair_scores(campaign_id, creator_id)
            if r.direction == direction
        ]
        if not rows:
            raise ExplanationError("No stored score for this pair yet. Run discovery first.")
        return rows[0]

    # ---- the work ------------------------------------------------------------------------

    def explain(
        self, row: MatchScore, *, audience: str, actor: User | None = None, force: bool = False
    ) -> Explanation:
        stored = (row.components or {}).get("explanation")
        if stored and not force and stored.get("audience") == audience:
            return Explanation(
                match_score_id=row.id,
                audience=audience,
                text=stored["text"],
                status=stored["status"],
                provider=stored.get("provider"),
                model=stored.get("model"),
                prompt_version=stored.get("prompt_version", PROMPT_VERSION),
                checked_numbers=int(stored.get("checked_numbers", 0)),
                unsupported_numbers=list(stored.get("unsupported_numbers", [])),
                created_at=datetime.fromisoformat(stored["created_at"]),
                facts=stored.get("facts", {}),
            )
        packet = self._packet(row, audience)
        correlation = uuid.uuid4().hex
        text, status, provider_name, model, tokens, latency, cost, error, bad = (
            None,
            "FALLBACK",
            None,
            None,
            (None, None),
            None,
            None,
            None,
            [],
        )
        if self._provider is not None:
            system, user_prompt = render_prompt(packet)
            try:
                result = self._provider.complete(system, user_prompt, max_tokens=MAX_TOKENS)
                provider_name, model = result.provider, result.model
                tokens, latency, cost = (
                    (result.input_tokens, result.output_tokens),
                    result.latency_ms,
                    result.estimated_cost,
                )
                bad = unsupported_numbers(result.text, packet)
                if result.text and not bad:
                    text, status = result.text, "GENERATED"
                else:
                    error = "unsupported_number" if bad else "empty_answer"
            except LLMError as exc:
                error = exc.category
                logger.warning("explanation %s: provider failed (%s)", row.id, exc.category)
        else:
            error = "no_provider"
        if text is None:
            text = fallback_text(packet)
        checked = len(unsupported_numbers(text, packet)) == 0
        explanation = Explanation(
            match_score_id=row.id,
            audience=audience,
            text=text,
            status=status,
            provider=provider_name,
            model=model,
            prompt_version=PROMPT_VERSION,
            checked_numbers=len(packet.allowed_numbers()),
            unsupported_numbers=bad,
            created_at=datetime.now(UTC),
            facts=packet_summary(packet),
        )
        row.components = {**(row.components or {}), "explanation": explanation.as_dict()}
        self._logs.add(
            AIExecutionLog(
                workflow_type=WORKFLOW,
                subject_type=SUBJECT,
                subject_id=row.id,
                actor_user_id=actor.id if actor else None,
                provider=provider_name,
                model=model,
                prompt_version=PROMPT_VERSION,
                state_version=STATE_VERSION,
                latency_ms=latency,
                estimated_cost=Decimal(str(cost)) if cost is not None else None,
                input_tokens=tokens[0],
                output_tokens=tokens[1],
                status=status,
                error_category=error if status != "GENERATED" else None,
                correlation_id=correlation,
            )
        )
        self._db.commit()
        if not checked:  # the fallback itself can only contain packet numbers
            logger.error("explanation %s: fallback text failed its own check", row.id)
        return explanation

    def _packet(self, row: MatchScore, audience: str) -> EvidencePacket:
        campaign = self._campaigns.get(row.campaign_id)
        creator = self._creators.get(row.creator_id)
        requirements = self._campaigns.get_requirements(row.campaign_id)
        comps = row.components or {}
        evidence = self._matches.evidence_for([row.id]).get(row.id, [])
        facts: list[Fact] = []

        def add(label: str, value: Any, unit: str = "", note: str = "") -> None:
            if value is None:
                return
            facts.append(Fact(label, value, unit, note))

        add("reciprocal score", _f(row.reciprocal_score), "", "0 to 1")
        add("brand-side score", _f(row.brand_side_score), "", "0 to 1")
        add("creator-side score", _f(row.creator_side_score), "", "0 to 1")
        add("content similarity", _f(row.semantic_score), "", "cosine, 0 to 1")
        for key, label in (("category_overlap", "category overlap"), ("format_coverage", "deliverables covered"),
                           ("language_overlap", "language overlap")):  # fmt: skip
            if key in comps:
                add(label, float(comps[key]), "", "share, 0 to 1")
        for e in evidence:
            if e.kind == "METRIC" and e.label == "followers" and e.value_numeric is not None:
                add("followers", int(float(e.value_numeric)), "followers", e.value_text or "")
            if e.kind == "METRIC" and e.label == "engagement_rate" and e.value_numeric is not None:
                add("engagement rate", float(e.value_numeric), "fraction", "of followers")
        if requirements is not None and requirements.max_rate_inr is not None:
            add("campaign cap", float(requirements.max_rate_inr), "₹ per creator")
        if creator is not None:
            add("creator categories", ", ".join(creator.categories or []) or "none listed")
        warnings = [
            f"{e.label}: {e.value_text}" for e in evidence if e.kind == "WARNING" and e.value_text
        ]
        reasons = list(comps.get("why", [])) if audience == "CREATOR" else []
        return EvidencePacket(
            audience=audience,
            campaign_title=campaign.title if campaign else "the campaign",
            creator_name=creator.display_name if creator else "the creator",
            facts=facts,
            warnings=warnings,
            reasons=reasons,
        )


def _f(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)
