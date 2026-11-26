"""Pydantic v2 request/response models for proposals.

E05 Invite the shortlist: the page's data (``InvitePageOut``) and one invitation
(``InvitationIn`` → ``InvitationOut``). An invitation is an ordinary proposal: initiated_by
BRAND, version 1, with the stored match it came from.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# The message box. The mock shows "/ 1,000"; the AI draft (proposal_draft_v1) may write up to
# 2,000 characters, so the limit follows the draft rather than cutting it.
MESSAGE_LIMIT = 2000


class DeliverableLine(BaseModel):
    content_type: str  # e.g. INSTAGRAM_REEL
    count: int = 1


class InviteCreatorOut(BaseModel):
    """One shortlisted creator on E05."""

    creator_id: UUID
    display_name: str
    rank: int | None = None
    reciprocal_score: float | None = None
    match_score_id: UUID | None = None
    # The campaign's deliverables at the creator's own card rates ("Their card"); None when a
    # deliverable has no rate on their card.
    card_total: float | None = None
    # A plain-code first message from the campaign terms. With AI on, the screen asks
    # POST /ai/proposals/draft for the AI-assisted draft and keeps this one if that fails.
    template_message: str
    # Already has an open proposal with this campaign: shown, not sendable.
    open_proposal: bool = False
    # A saved, unsent invitation (Save as draft) to continue from.
    draft_proposal_id: UUID | None = None
    draft_amount: float | None = None
    draft_message: str | None = None
    # The saved draft started from the AI (the LangGraph flow saves its drafts this way).
    draft_ai_assisted: bool = False


class InvitePageOut(BaseModel):
    campaign_id: UUID
    title: str
    # Invitations are sent only for a published campaign; before that they can be saved.
    published: bool = False
    deliverables: list[DeliverableLine] = []
    starts_on: date | None = None
    ends_on: date | None = None
    # The brief's cap per creator (an offer above it is blocked) and the campaign budget.
    cap: float | None = None
    budget_max: float | None = None
    creators: list[InviteCreatorOut] = []
    # Chosen creators with no stored match for this campaign (not invitable from here).
    unknown_creator_ids: list[UUID] = []


class InvitationIn(BaseModel):
    creator_id: UUID
    amount: float | None = Field(default=None, gt=0)
    message: str | None = Field(default=None, max_length=MESSAGE_LIMIT)
    # DRAFT saves it unsent (E05 Save as draft); SUBMITTED sends it.
    status: Literal["SUBMITTED", "DRAFT"] = "SUBMITTED"
    # The ai_execution_logs run of the AI draft the message started from. The server checks
    # it and sets proposals.ai_assisted; the creator is told AI helped (E05 "AI help").
    ai_draft_run_id: UUID | None = None


class InvitationOut(BaseModel):
    proposal_id: UUID
    creator_id: UUID
    status: str
    current_version: int
    amount: float | None = None
    ai_assisted: bool
    match_score_id: UUID | None = None
    created_at: datetime | None = None
