"""E05 Invite the shortlist: the page's data and one invitation (screens v8, Flow 06 · 5 of 5).

An invitation is an ordinary proposal, "exactly like a creator applying": a ``proposals`` row
(initiated_by BRAND, SUBMITTED, current_version 1, match_score_id) and its ``proposal_versions``
v1 with the amount, the campaign's deliverables and the message. Save as draft keeps it DRAFT
(not visible to the creator) and Send later turns the same row into SUBMITTED.

Rules (the mock's "States to design"):
- only the campaign's own brand (404 for anyone else) and only a published campaign is sent;
- an offer above the brief's cap per creator is blocked (409); below the card is allowed (the
  screen nudges, it never blocks);
- one open proposal per campaign and creator (409);
- ``ai_assisted`` is set only when the message started from an AI draft this brand asked for on
  this campaign (the ``ai_execution_logs`` run of ``POST /ai/proposals/draft`` with status OK).
  The draft itself is the LangChain chain (``app/services/proposal_draft.py``); the page carries
  the plain template so E05 works with AI off.

Nothing is sent without the brand pressing Send (human approval, principle 5). Services own the
transaction: ``send`` commits.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.ai_execution_log import AIExecutionLog
from app.models.enums import CampaignStatus, InitiatedBy, ProposalStatus
from app.models.proposal import Proposal
from app.models.proposal_version import ProposalVersion
from app.models.user import User
from app.repositories.ai_log_repo import AILogRepository
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.proposal_repo import ProposalRepository
from app.schemas.proposal import (
    DeliverableLine,
    InvitationIn,
    InvitationOut,
    InviteCreatorOut,
    InvitePageOut,
)
from app.services.card_price import card_price
from app.services.discovery import BRAND_TO_CREATOR, DiscoveryNotFound, DiscoveryService
from app.services.discovery import _deliverable_lines as deliverable_lines
from app.services.proposal_draft import WORKFLOW as DRAFT_WORKFLOW
from app.services.proposal_draft import proposal_facts, template_proposal

MAX_CREATORS = 20


class InvitationError(Exception):
    """Plain-language message for the brand; the route maps it to HTTP."""


class InvitationNotFound(InvitationError):
    """No such campaign or creator, or not the brand's own campaign (404)."""


class InvitationConflict(InvitationError):
    """Not allowed in the current state: unpublished, above the cap, already open (409)."""


def _float(value: Decimal | float | None) -> float | None:
    return float(value) if value is not None else None


def _status(value: Any) -> str:
    return str(getattr(value, "value", value))




class InvitationService:
    def __init__(self, db: Session, *, discovery: Any = None) -> None:
        self._db = db
        self._discovery = discovery or DiscoveryService(db)
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)
        self._creators = CreatorRepository(db)
        self._matches = MatchRepository(db)
        self._proposals = ProposalRepository(db)
        self._logs = AILogRepository(db)

    def card_total(self, creator_id: UUID, price_lines: Sequence[Any]) -> float | None:
        """What the creator asks for the campaign's deliverables ("Their card", E05's pre-filled
        offer): each line at their own active rate, or a cheaper bundle of theirs covering all of
        them (app/services/card_price.py). Read from the rate card now, never from a stored
        match's ask. None when a deliverable has no rate."""
        if not price_lines:
            return None
        prefs = self._creators.get_preferences(creator_id)
        return card_price(
            [(str(line.content_type), int(line.count or 1)) for line in price_lines],
            self._creators.list_active_rates(creator_id),
            self._matches.active_bundles_for([creator_id]).get(creator_id, []),
            minimum=prefs.min_rate_inr if prefs else None,
        ).total

    def _own_campaign(self, user: User, campaign_id: UUID):
        campaign = self._campaigns.get(campaign_id)
        brand = self._brands.get_by_user(user.id)
        if campaign is None or brand is None or campaign.brand_profile_id != brand.id:
            raise InvitationNotFound("Campaign not found.")
        return campaign

    # ---- E05 page ----------------------------------------------------------------------

    def page(self, user: User, campaign_id: UUID, creator_ids: Sequence[UUID]) -> InvitePageOut:
        campaign = self._own_campaign(user, campaign_id)
        requirements = self._campaigns.get_requirements(campaign_id)
        ids = list(dict.fromkeys(creator_ids))[:MAX_CREATORS]
        open_ids = self._proposals.open_for_pairs(campaign_id, ids)
        drafts = self._proposals.drafts_for_pairs(campaign_id, ids, InitiatedBy.BRAND)
        creators, unknown = [], []
        for creator_id in ids:
            try:
                detail = self._discovery.match_detail(campaign_id, creator_id, user)
            except DiscoveryNotFound:
                unknown.append(creator_id)
                continue
            facts = proposal_facts(detail, self._creators.list_active_rates(creator_id))
            _subject, message = template_proposal(facts)
            draft = drafts.get(creator_id)
            creators.append(InviteCreatorOut(
                creator_id=creator_id, display_name=detail.creator_name or "—",
                rank=detail.rank, reciprocal_score=detail.reciprocal_score,
                match_score_id=detail.match_score_id,
                card_total=self.card_total(creator_id,
                                           detail.terms.price_lines if detail.terms else []),
                template_message=message, open_proposal=creator_id in open_ids,
                draft_proposal_id=draft.id if draft else None,
                draft_amount=_float(draft.commercial_offer) if draft else None,
                draft_message=draft.message if draft else None,
                draft_ai_assisted=bool(draft and draft.ai_assisted)))
        return InvitePageOut(
            campaign_id=campaign_id, title=campaign.title,
            published=campaign.status == CampaignStatus.PUBLISHED,
            deliverables=[DeliverableLine(content_type=str(d.get("content_type", "")),
                                          count=int(d.get("count") or 1))
                          for d in deliverable_lines(requirements)],
            starts_on=campaign.starts_on, ends_on=campaign.ends_on,
            cap=_float(requirements.max_rate_inr) if requirements else None,
            budget_max=_float(campaign.budget_max), creators=creators,
            unknown_creator_ids=unknown)

    # ---- one invitation ----------------------------------------------------------------

    def send(self, user: User, campaign_id: UUID, body: InvitationIn) -> InvitationOut:
        campaign = self._own_campaign(user, campaign_id)
        sending = body.status == ProposalStatus.SUBMITTED.value
        if campaign.status != CampaignStatus.PUBLISHED and (
                sending or campaign.status != CampaignStatus.READY):
            raise InvitationConflict("Publish the campaign before sending invitations.")
        creator = self._creators.get(body.creator_id)
        if creator is None:
            raise InvitationNotFound("Creator not found.")
        if self._proposals.open_for_pairs(campaign_id, [creator.id]):
            raise InvitationConflict(
                f"{creator.display_name} already has an open proposal for this campaign.")
        requirements = self._campaigns.get_requirements(campaign_id)
        cap = requirements.max_rate_inr if requirements else None
        if sending and body.amount is None:
            raise InvitationConflict("Enter an amount before sending.")
        if body.amount is not None and cap is not None and Decimal(str(body.amount)) > cap:
            raise InvitationConflict(
                f"The offer is above your cap of ₹{int(cap):,} per creator. Lower it, or raise "
                "the cap in the brief.")
        found = self._matches.get_pair(campaign_id, creator.id, BRAND_TO_CREATOR)
        match_score_id = found[0].id if found else None
        ai_assisted = self._ai_drafted(user, campaign_id, body.ai_draft_run_id)
        amount = Decimal(str(body.amount)) if body.amount is not None else None
        message = (body.message or "").strip() or None
        deliverables = [{"content_type": str(d.get("content_type", "")),
                         "quantity": int(d.get("count") or 1)}
                        for d in deliverable_lines(requirements)]
        status = ProposalStatus.SUBMITTED if sending else ProposalStatus.DRAFT

        proposal = self._proposals.drafts_for_pairs(
            campaign_id, [creator.id], InitiatedBy.BRAND).get(creator.id)
        if proposal is None:
            proposal = self._proposals.add(Proposal(
                campaign_id=campaign_id, creator_profile_id=creator.id,
                initiated_by=InitiatedBy.BRAND, current_version=1,
                currency=campaign.currency or "INR",
                collaboration_model=(requirements.collaboration_model
                                     if requirements and requirements.collaboration_model
                                     else "PAID")))
        proposal.status = status
        proposal.commercial_offer = amount
        proposal.message = message
        proposal.deliverables = deliverables
        proposal.match_score_id = match_score_id
        # A draft that started from the AI stays AI-assisted when it is resumed and sent.
        proposal.ai_assisted = bool(proposal.ai_assisted) or ai_assisted
        # Until it is sent the draft stays version 1: nothing was offered yet.
        version = self._proposals.version(proposal.id, 1)
        if version is None:
            version = self._proposals.add_version(ProposalVersion(
                proposal_id=proposal.id, version_no=1, currency=proposal.currency,
                created_by_user_id=user.id, created_by_role=InitiatedBy.BRAND))
        version.amount = amount
        version.message = message
        version.deliverables = deliverables
        self._db.commit()
        return InvitationOut(
            proposal_id=proposal.id, creator_id=creator.id, status=_status(proposal.status),
            current_version=int(proposal.current_version), amount=_float(amount),
            ai_assisted=bool(proposal.ai_assisted), match_score_id=match_score_id,
            created_at=proposal.created_at)

    def _ai_drafted(self, user: User, campaign_id: UUID, run_id: UUID | None) -> bool:
        return ai_drafted(self._logs, user, campaign_id, run_id)


def ai_drafted(logs: AILogRepository, user: User, campaign_id: UUID, run_id: UUID | None) -> bool:
    """True only for an AI-written draft (status OK) this user asked for on this campaign;
    a template draft or someone else's run does not count. Used by E05 and C01."""
    if run_id is None:
        return False
    row: AIExecutionLog | None = logs.get(run_id)
    return bool(row is not None and row.workflow_type == DRAFT_WORKFLOW
                and row.status == "OK" and row.actor_user_id == user.id
                and row.subject_id == campaign_id)
