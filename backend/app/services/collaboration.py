"""Collaborations: the agreement (C06) and the collaboration's messages.

A collaboration exists only because a proposal was accepted (``ProposalService.accept``), which
also drafts agreement v1 here (C05: one transaction). The workspace, status moves and results
(C07, C08, E07, E08) come with Flow 08.

The agreement is readable terms drafted from the accepted proposal version and the brand's
guideline passages (``evidence_refs`` say which): numbered template clauses from stored facts,
rewritten in plain language by the LangChain chain ``agreement_draft_v1`` when it passes the
checks (same clause count, every number from the clauses or guidelines, both names kept), else
the template. Where each clause came from is decided by its number (``agreement_clauses``), and
clauses from the platform template are flagged. It stays DRAFT until both
``brand_approved_at`` and ``creator_approved_at`` are set.

Services own the transaction: every public method commits.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.chains.agreement_draft import draft_agreement as run_agreement_chain
from app.ai.chains.base import DEFAULT_MODEL
from app.ai.chains.grounding_numbers import ungrounded_numbers
from app.ai.prompts.agreement_draft_v1 import PROMPT_VERSION as AGREEMENT_PROMPT_VERSION
from app.ai.rag.scope import BrandScope
from app.core.config import settings
from app.models.agreement import Agreement
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.collaboration import Collaboration
from app.models.creator_profile import CreatorProfile
from app.models.enums import InitiatedBy
from app.models.message import Message
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.collaboration_repo import CollaborationRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.proposal_repo import ProposalRepository
from app.schemas.proposal import (
    AgreementOut,
    CampaignRefOut,
    ClauseOut,
    ClauseSourceOut,
    CollaborationDetailOut,
    CollaborationPermissionsOut,
    CollaborationSummaryOut,
    MessageOut,
    PartyOut,
)
from app.services.ai_chain_support import log_chain
from app.services.proposal import ProposalService, quantity_of
from app.services.proposal_draft import WORKFLOW as DRAFT_WORKFLOW
from app.services.proposal_draft import GuidelineLoader, retrieve_guidelines

BRAND = InitiatedBy.BRAND.value
CREATOR = InitiatedBy.CREATOR.value
# (from, to) -> the side allowed to make that move (used by the permissions; moves are Flow 08)
TRANSITIONS: dict[tuple[str, str], str] = {
    ("ACTIVE", "IN_PRODUCTION"): CREATOR,
    ("IN_PRODUCTION", "IN_REVIEW"): CREATOR,
    ("IN_REVIEW", "COMPLETED"): BRAND,
}
TERMINAL = {"COMPLETED", "CANCELLED"}
GUIDELINE_QUERY = "deliverables, disclosure and usage rules for {title}"


class CollaborationError(Exception):
    pass


class CollaborationForbiddenError(CollaborationError):
    pass


class CollaborationConflictError(CollaborationError):
    pass


@dataclass(frozen=True)
class Parties:
    campaign: Campaign
    brand: BrandProfile
    creator: CreatorProfile
    my_side: str


def _status(value: object) -> str:
    return str(getattr(value, "value", value))


def next_status_for(status: str, side: str) -> str | None:
    for (start, end), who in TRANSITIONS.items():
        if start == status and who == side:
            return end
    return None


def template_agreement(
    campaign: Campaign,
    brand: BrandProfile,
    creator: CreatorProfile,
    collaboration: Collaboration,
    deliverables: list[dict],
    guidelines: list[dict],
) -> str:
    """Six plain clauses from stored facts only."""
    items = (
        "; ".join(
            f"{quantity_of(d)} x {d.get('content_type', 'content')}"
            + (f" on {d['platform']}" if d.get("platform") else "")
            for d in deliverables
        )
        or "the deliverables in the campaign brief"
    )
    amount = (
        f"{collaboration.currency} {float(collaboration.agreed_amount):,.0f}"
        if collaboration.agreed_amount is not None
        else "the amount to be confirmed in writing"
    )
    window = (
        f"between {collaboration.starts_on} and {collaboration.ends_on}"
        if collaboration.starts_on and collaboration.ends_on
        else "within the campaign window agreed in writing"
    )
    clauses = [
        f"1. Parties. {brand.brand_name} (the brand) and {creator.display_name} (the creator) "
        f'collaborate on the campaign "{campaign.title}".',
        f"2. Deliverables. The creator produces {items}.",
        f"3. Schedule. Content is produced and published {window}.",
        f"4. Fee. The brand pays {amount} on completion, as recorded on the accepted proposal.",
        "5. Disclosure. Every piece is marked as a paid partnership as the platform requires.",
        "6. Approval. Both sides approve this draft on BrandBridge before work starts; "
        "either may propose changes before approving.",
    ]
    if guidelines:
        refs = "; ".join(
            f"{g['filename']}" + (f" p.{g['page']}" if g.get("page") else "") for g in guidelines
        )
        clauses.append(f"7. Brand guidelines. The creator follows the brand's guidelines ({refs}).")
    return "\n".join(clauses)


# Where each numbered clause of the template comes from (the LLM rewrite keeps the numbering).
CLAUSE_KINDS = {
    1: "PROFILE",
    2: "PROPOSAL",
    3: "PROPOSAL",
    4: "PROPOSAL",
    5: "TEMPLATE",
    6: "TEMPLATE",
    7: "GUIDELINE",
}
CLAUSE_RE = re.compile(r"^\s*(\d+)\.\s*(.*)$")


def agreement_clauses(text: str, evidence: list[dict]) -> list[ClauseOut]:
    """Split an agreement into its numbered clauses and say where each came from.

    Deterministic: the clause number decides the source (see ``CLAUSE_KINDS``). Clauses from
    the platform template are flagged, since neither side wrote them.
    """
    version = next((e for e in evidence if e.get("kind") == "proposal_version"), {})
    guides = [e for e in evidence if e.get("kind") == "document_chunk"]
    out: list[ClauseOut] = []
    for line in text.splitlines():
        match = CLAUSE_RE.match(line)
        if match:
            number, body = int(match.group(1)), match.group(2).strip()
            title, _, rest = body.partition(". ")
            out.append(
                ClauseOut(number=number, title=title.rstrip("."), text=rest or body, sources=[])
            )
        elif out and line.strip():
            out[-1].text = f"{out[-1].text} {line.strip()}"
    for clause in out:
        kind = CLAUSE_KINDS.get(clause.number, "TEMPLATE")
        if kind == "PROPOSAL":
            label = (
                f"proposal v{version.get('version_no')}"
                if version.get("version_no")
                else "proposal"
            )
            clause.sources = [ClauseSourceOut(kind=kind, label=label)]
        elif kind == "GUIDELINE" and guides:
            clause.sources = [
                ClauseSourceOut(
                    kind=kind,
                    label=str(g.get("filename") or "guidelines")
                    + (f" p.{g['page']}" if g.get("page") else ""),
                )
                for g in guides
            ]
        elif kind == "PROFILE":
            clause.sources = [ClauseSourceOut(kind=kind, label="profiles")]
        else:
            clause.sources = [
                ClauseSourceOut(kind="TEMPLATE", label="platform template", flagged=True)
            ]
    return out


def rewrite_clauses(template: str, rewritten: list[str] | None, guidelines: list[dict],
                    keep: list[str]) -> tuple[str, str | None, list[str]]:
    """The AI rewrite of each template clause under the template's own number and title, or
    the template with the reason it was kept: (text, fallback reason, violations)."""
    lines = [line for line in template.splitlines() if line.strip()]
    if rewritten is None:
        return template, "error", []
    if len(rewritten) != len(lines) or not all(r.strip() for r in rewritten):
        return template, "invalid_output", ["CLAUSE_COUNT"]
    allowed = template + "\n" + "\n".join(g.get("text") or "" for g in guidelines)
    if ungrounded_numbers(" ".join(rewritten), allowed):
        return template, "numeric_validator_rejected", ["NUMBER_NOT_IN_FACTS"]
    if not all(name in " ".join(rewritten) for name in keep):
        return template, "invalid_output", ["PARTY_NAME_MISSING"]
    out = []
    for line, body in zip(lines, rewritten, strict=True):
        match = CLAUSE_RE.match(line)
        number, title = (match.group(1), match.group(2).partition(". ")[0]) if match else ("", "")
        out.append(f"{number}. {title.rstrip('.')}. {' '.join(body.split())}")
    return "\n".join(out), None, []


class CollaborationService:
    def __init__(self, db: Session, *, guidelines: GuidelineLoader | None = None,
                 model: Any = DEFAULT_MODEL) -> None:
        self._db = db
        self._collaborations = CollaborationRepository(db)
        self._proposals = ProposalRepository(db)
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._guidelines = guidelines or retrieve_guidelines(db)
        self._model = model

    # ---- read ------------------------------------------------------------------------

    def get(self, user: User, collaboration_id: UUID) -> CollaborationDetailOut:
        collaboration, parties = self._load(user, collaboration_id)
        return self._detail(collaboration, parties)

    # ---- changes ---------------------------------------------------------------------

    def add_message(self, user: User, collaboration_id: UUID, body: str) -> CollaborationDetailOut:
        collaboration, _parties = self._load(user, collaboration_id)
        self._proposals.add_message(
            Message(collaboration_id=collaboration.id, sender_user_id=user.id, body=body.strip())
        )
        self._db.commit()
        return self.get(user, collaboration_id)

    def draft_agreement(self, user: User, collaboration_id: UUID) -> CollaborationDetailOut:
        """C06 "Request a change" / "draft failed (retry)": a new version; approvals reset."""
        collaboration, parties = self._load(user, collaboration_id)
        if _status(collaboration.status) in TERMINAL:
            raise CollaborationConflictError("A closed collaboration takes no new draft.")
        self.add_draft(user, collaboration, parties)
        self._db.commit()
        return self.get(user, collaboration_id)

    def add_draft(self, user: User, collaboration: Collaboration, parties: Any) -> Agreement:
        """Add the next agreement version without committing (C05 accepts and drafts in one
        transaction). One ai_execution_logs row (no text)."""
        started = time.perf_counter()
        proposal = self._proposals.get(collaboration.accepted_proposal_id)
        version = self._proposals.current_version(proposal) if proposal else None
        source = version.deliverables if version else (proposal.deliverables if proposal else [])
        deliverables = list(source or [])
        guidelines = [
            {"filename": g.source, "page": None, "text": g.text}
            for g in self._guidelines(BrandScope(parties.brand.id),
                                      GUIDELINE_QUERY.format(title=parties.campaign.title), 3)
        ]
        template = template_agreement(
            parties.campaign,
            parties.brand,
            parties.creator,
            collaboration,
            deliverables,
            guidelines,
        )
        lines = [line for line in template.splitlines() if line.strip()]
        run = (run_agreement_chain(lines, [g["text"] for g in guidelines], model=self._model)
               if settings.ai_chains_enabled else None)
        keep = [parties.brand.brand_name, parties.creator.display_name]
        text, reason, violations = rewrite_clauses(
            template, run.output.clauses if run and run.output is not None else None,
            guidelines, keep)
        if run is None:
            reason = "unconfigured"
        elif run.failure:
            reason = run.failure
        generated_by = "AI_DRAFT" if reason is None else "TEMPLATE"
        log_chain(self._db, workflow=DRAFT_WORKFLOW, actor_user_id=user.id,
                  subject_type="collaboration", subject_id=collaboration.id,
                  prompt_version=AGREEMENT_PROMPT_VERSION, run=run, fallback_reason=reason,
                  violations=violations,
                  latency_ms=round((time.perf_counter() - started) * 1000))
        previous = self._collaborations.latest_agreement(collaboration.id)
        evidence: list[dict] = [
            {
                "kind": "proposal_version",
                "proposal_id": str(proposal.id) if proposal else None,
                "version_no": version.version_no if version else None,
            }
        ]
        evidence += [
            {
                "kind": "document_chunk",
                "document_id": g.get("document_id"),
                "filename": g.get("filename"),
                "page": g.get("page"),
                "chunk_index": g.get("chunk_index"),
                "similarity": g.get("similarity"),
            }
            for g in guidelines
        ]
        return self._collaborations.add_agreement(
            Agreement(
                collaboration_id=collaboration.id,
                version=(previous.version + 1) if previous else 1,
                draft_text=text,
                evidence_refs=evidence,
                generated_by=generated_by,
                status="DRAFT",
            )
        )

    def approve_agreement(self, user: User, collaboration_id: UUID) -> CollaborationDetailOut:
        collaboration, parties = self._load(user, collaboration_id)
        agreement = self._collaborations.latest_agreement(collaboration.id)
        if agreement is None:
            raise CollaborationConflictError("Draft the agreement first.")
        now = datetime.now(UTC)
        if parties.my_side == BRAND:
            agreement.brand_approved_at = agreement.brand_approved_at or now
        else:
            agreement.creator_approved_at = agreement.creator_approved_at or now
        if agreement.brand_approved_at and agreement.creator_approved_at:
            agreement.status = "APPROVED"
        self._db.commit()
        return self.get(user, collaboration_id)

    # ---- helpers ---------------------------------------------------------------------

    def _load(self, user: User, collaboration_id: UUID) -> tuple[Collaboration, Parties]:
        collaboration = self._collaborations.get(collaboration_id)
        if collaboration is None:
            raise CollaborationError("Collaboration not found.")
        campaign = self._campaigns.get(collaboration.campaign_id)
        brand = self._brands.get(collaboration.brand_id)
        creator = self._creators.get(collaboration.creator_id)
        if campaign is None or brand is None or creator is None:
            raise CollaborationError("Collaboration not found.")
        if brand.user_id == user.id:
            side = BRAND
        elif creator.user_id == user.id:
            side = CREATOR
        else:
            raise CollaborationForbiddenError("You are not a party to this collaboration.")
        parties = Parties(campaign=campaign, brand=brand, creator=creator, my_side=side)
        return collaboration, parties

    def _summary(self, collaboration: Collaboration, side: str) -> CollaborationSummaryOut:
        """The collaboration's header facts (posts and views come with Flow 08)."""
        campaign = self._campaigns.get(collaboration.campaign_id)
        brand = self._brands.get(collaboration.brand_id)
        creator = self._creators.get(collaboration.creator_id)
        agreement = self._collaborations.latest_agreement(collaboration.id)
        proposal = self._proposals.get(collaboration.accepted_proposal_id)
        amount = collaboration.agreed_amount
        return CollaborationSummaryOut(
            id=collaboration.id,
            campaign=CampaignRefOut(
                id=collaboration.campaign_id,
                title=campaign.title if campaign else "",
                status=_status(campaign.status) if campaign else "",
            ),
            brand=PartyOut(id=collaboration.brand_id, name=brand.brand_name if brand else ""),
            creator=PartyOut(
                id=collaboration.creator_id, name=creator.display_name if creator else ""
            ),
            status=_status(collaboration.status),
            my_side=side,
            agreed_amount=float(amount) if amount is not None else None,
            currency=collaboration.currency,
            starts_on=collaboration.starts_on,
            ends_on=collaboration.ends_on,
            paid_at=collaboration.paid_at,
            created_at=collaboration.created_at,
            agreement_status=agreement.status if agreement else None,
            agreement_version=agreement.version if agreement else None,
            brand_approved_at=agreement.brand_approved_at if agreement else None,
            creator_approved_at=agreement.creator_approved_at if agreement else None,
            deliverables=list((proposal.deliverables if proposal else None) or []),
        )

    def _detail(self, collaboration: Collaboration, parties: Parties) -> CollaborationDetailOut:
        summary = self._summary(collaboration, parties.my_side)
        proposal = self._proposals.get(collaboration.accepted_proposal_id)
        agreement = self._collaborations.latest_agreement(collaboration.id)
        status = summary.status
        open_ = status not in TERMINAL
        approved_by_me = agreement is not None and (
            (parties.my_side == BRAND and agreement.brand_approved_at is not None)
            or (parties.my_side == CREATOR and agreement.creator_approved_at is not None)
        )
        permissions = CollaborationPermissionsOut(
            next_status=next_status_for(status, parties.my_side) if open_ else None,
            can_cancel=open_,
            can_mark_paid=parties.my_side == BRAND and collaboration.paid_at is None,
            can_draft_agreement=open_,
            can_approve_agreement=agreement is not None and not approved_by_me,
            can_message=True,
        )
        messages = [
            MessageOut(
                id=m.id,
                sender_side=self._sender_side(m.sender_user_id, parties),
                body=m.body,
                created_at=m.created_at,
            )
            for m in self._thread(collaboration)
        ]
        agreement_out = (
            AgreementOut(
                id=agreement.id,
                version=agreement.version,
                draft_text=agreement.draft_text,
                clauses=agreement_clauses(
                    agreement.draft_text, list(agreement.evidence_refs or [])
                ),
                evidence_refs=list(agreement.evidence_refs or []),
                generated_by=agreement.generated_by,
                status=agreement.status,
                brand_approved_at=agreement.brand_approved_at,
                creator_approved_at=agreement.creator_approved_at,
                created_at=agreement.created_at,
            )
            if agreement
            else None
        )
        return CollaborationDetailOut(
            **summary.model_dump(),
            proposal_id=collaboration.accepted_proposal_id,
            context=ProposalService(self._db).context(proposal) if proposal else None,
            outcome=None,
            messages=messages,
            agreement=agreement_out,
            permissions=permissions,
        )

    def _thread(self, collaboration: Collaboration) -> list[Message]:
        """C07: the thread continues from the proposal, so the proposal's messages come
        first and the collaboration's own follow, oldest first."""
        before = self._proposals.list_messages(proposal_id=collaboration.accepted_proposal_id)
        after = self._proposals.list_messages(collaboration_id=collaboration.id)
        seen = {m.id for m in after}
        return sorted(
            [m for m in before if m.id not in seen] + after,
            key=lambda m: (m.created_at.timestamp() if m.created_at else 0.0, str(m.id)),
        )

    @staticmethod
    def _sender_side(user_id: UUID, parties: Parties) -> str:
        if user_id == parties.brand.user_id:
            return BRAND
        if user_id == parties.creator.user_id:
            return CREATOR
        return "OTHER"


def _float(value) -> float | None:
    return float(value) if value is not None else None
