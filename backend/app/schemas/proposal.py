"""Pydantic v2 request/response models for proposals.

E05 Invite the shortlist: the page's data (``InvitePageOut``) and one invitation
(``InvitationIn`` → ``InvitationOut``). An invitation is an ordinary proposal: initiated_by
BRAND, version 1, with the stored match it came from.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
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


# ---- Flow 07: proposals, the negotiation and the agreement (C01-C06, E06) ----


class DeliverableIn(BaseModel):
    content_type: str = Field(min_length=1, max_length=40)
    quantity: int = Field(default=1, ge=1, le=50)
    platform: str | None = Field(default=None, max_length=20)


class ProposalCreate(BaseModel):
    """A creator's pitch for a campaign (POST /campaigns/{id}/proposals)."""

    message: str | None = Field(default=None, max_length=2000)
    amount: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"))
    deliverables: list[DeliverableIn] = Field(default_factory=list, max_length=20)
    collaboration_model: str = Field(default="PAID", max_length=16)
    match_score_id: UUID | None = None
    # C01: "Save draft keeps status DRAFT"; Send is SUBMITTED.
    status: Literal["SUBMITTED", "DRAFT"] = "SUBMITTED"
    # The AI draft the message started from (C01 "AI-drafted message"); checked on the server.
    ai_draft_run_id: UUID | None = None


class CounterIn(BaseModel):
    amount: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"))
    deliverables: list[DeliverableIn] | None = Field(default=None, max_length=20)
    message: str | None = Field(default=None, max_length=2000)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class CollaborationUpdateIn(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    paid: bool | None = None


class RatingIn(BaseModel):
    """One side's rating of a finished collaboration (C08). Kept to that side; the other side
    only learns that it was given."""

    rating: int = Field(ge=1, le=5)
    note: str | None = Field(default=None, max_length=1000)
    again: Literal["YES", "MAYBE", "NO"] | None = None


class PartyOut(BaseModel):
    id: UUID
    name: str


class CampaignRefOut(BaseModel):
    id: UUID
    title: str
    status: str


class VersionOut(BaseModel):
    version_no: int
    amount: float | None
    currency: str
    deliverables: list[dict]
    message: str | None
    created_by_role: str
    created_at: datetime | None


class MessageOut(BaseModel):
    id: UUID
    sender_side: str  # BRAND | CREATOR | OTHER
    body: str
    created_at: datetime | None


class ProposalPermissionsOut(BaseModel):
    can_counter: bool
    can_accept: bool
    can_reject: bool
    can_withdraw: bool
    can_message: bool


class ProposalSummaryOut(BaseModel):
    id: UUID
    campaign: CampaignRefOut
    brand: PartyOut
    creator: PartyOut
    status: str
    initiated_by: str
    my_side: str  # BRAND | CREATOR
    box: str  # incoming | outgoing, from my side
    amount: float | None
    currency: str
    current_version: int
    collaboration_model: str
    collaboration_id: UUID | None
    ai_assisted: bool
    last_actor: str  # who wrote the current version: BRAND | CREATOR
    waiting_on: str  # ME | THEM | NOBODY (closed), from my side
    opening_amount: float | None  # the first version's amount, to show "15,000 -> 18,000"
    match: float | None  # reciprocal score of the pair when the proposal came from a ranking
    created_at: datetime | None
    updated_at: datetime | None


class CardAdjustmentOut(BaseModel):
    """A line between the deliverables at the creator's card and the card total, so the table adds
    up: her covering bundle's saving (negative) or the top-up to her minimum (positive)."""

    kind: Literal["BUNDLE", "MINIMUM"]
    label: str | None = None  # the bundle's name
    amount: float
    # The bundle also prices lines that have no rate of their own (shown "in the bundle").
    covers_lines: bool = False


class CardLineOut(BaseModel):
    """One deliverable of the offer priced at the creator's own card."""

    content_type: str
    quantity: int
    platform: str | None = None
    unit_rate: float | None  # cheapest active rate for this format; None = not on the card
    line_total: float | None


class MatchEvidenceOut(BaseModel):
    kind: str
    label: str
    value_text: str | None


class ProposalMatchOut(BaseModel):
    """Why the creator was picked (C02): the stored score for this pair, never recomputed."""

    rank: int | None
    ranked: int  # how many creators were on the brand's list
    reciprocal: float | None
    brand_side: float | None
    creator_side: float | None
    evidence: list[MatchEvidenceOut]


class ProposalContextOut(BaseModel):
    """What both sides need beside the offer: the creator's card for the same bundle, the
    brief in short, the two profiles and the match. Read-only; filled from stored rows."""

    card_lines: list[CardLineOut]
    # card_lines' totals + card_adjustments = card_total (when the total is known).
    card_adjustments: list[CardAdjustmentOut] = []
    card_total: float | None
    cap: float | None  # the brief's per-creator cap (max_rate_inr)
    budget_max: float | None
    starts_on: date | None
    ends_on: date | None
    exclusivity_days: int | None
    exclusivity_scope: str | None
    constraints: list[str]
    geographies: list[str]
    languages: list[str]
    brand_industry: str | None
    brand_city: str | None
    brand_website: str | None
    brand_description: str | None
    brand_verified: bool
    brand_contact: str | None
    payment_terms_days: int | None
    creator_headline: str | None
    creator_city: str | None
    match: ProposalMatchOut | None


class ProposalDetailOut(ProposalSummaryOut):
    message: str | None
    deliverables: list[dict]
    match_score_id: UUID | None
    responded_at: datetime | None
    context: ProposalContextOut
    versions: list[VersionOut]
    messages: list[MessageOut]
    permissions: ProposalPermissionsOut


class ProposalListOut(BaseModel):
    items: list[ProposalSummaryOut]
    counts: dict[str, int]  # status -> rows (before the box / status filter)


class ClauseSourceOut(BaseModel):
    kind: str  # PROPOSAL | GUIDELINE | PROFILE | TEMPLATE
    label: str  # "proposal v2", "guidelines.pdf p.14", "platform template"
    flagged: bool = False  # True when the clause is not from the proposal or the guidelines


class ClauseOut(BaseModel):
    number: int
    title: str
    text: str
    sources: list[ClauseSourceOut]


class AgreementOut(BaseModel):
    id: UUID
    version: int
    draft_text: str
    clauses: list[ClauseOut]
    evidence_refs: list[dict]
    generated_by: str
    status: str
    brand_approved_at: datetime | None
    creator_approved_at: datetime | None
    created_at: datetime | None


class CollaborationPermissionsOut(BaseModel):
    next_status: str | None  # what my side may advance to, or None
    can_cancel: bool
    can_mark_paid: bool
    can_draft_agreement: bool
    can_approve_agreement: bool
    can_message: bool


class CollaborationSummaryOut(BaseModel):
    id: UUID
    campaign: CampaignRefOut
    brand: PartyOut
    creator: PartyOut
    status: str
    my_side: str
    agreed_amount: float | None
    currency: str
    starts_on: date | None
    ends_on: date | None
    paid_at: datetime | None
    created_at: datetime | None
    agreement_status: str | None  # latest agreement's status, if any
    # E07 board cards: who has approved the latest agreement, what is to be delivered, and
    # (completed collaborations only) what the posts in the window did.
    agreement_version: int | None = None
    brand_approved_at: datetime | None = None
    creator_approved_at: datetime | None = None
    deliverables: list[dict] = Field(default_factory=list)
    views: int | None = None
    views_per_post: float | None = None
    median_views: float | None = None


class OutcomeOut(BaseModel):
    """C08: my own rating (never the other side's), and the posts published in the
    collaboration's window against the creator's median views before it."""

    my_rating: int | None
    my_note: str | None
    my_again: str | None
    other_rated: bool
    posts: int  # posts published between the start and a week after the end
    views: int | None  # their summed views; None when the platform shares none
    views_per_post: float | None
    median_views: float | None  # the creator's median before, from the latest snapshot
    window_start: date | None
    window_end: date | None


class CollaborationDetailOut(CollaborationSummaryOut):
    proposal_id: UUID
    deliverables: list[dict]
    context: ProposalContextOut | None
    outcome: OutcomeOut | None  # only once the collaboration is completed
    messages: list[MessageOut]
    agreement: AgreementOut | None
    permissions: CollaborationPermissionsOut


class ApplyLineOut(BaseModel):
    content_type: str
    platform: str | None
    quantity: int
    unit_rate: float | None  # the creator's cheapest active rate; None = not on the card


class ApplyCheckOut(BaseModel):
    key: str  # floor | dates | slots | exclusivity
    status: str  # OK | WARN | BLOCK | UNKNOWN
    value: float | None


class ApplyContextOut(BaseModel):
    """C01: the brief's ask priced at the creator's own card, and the checks before sending.
    The floor is the creator's own private minimum; only they see it here."""

    campaign_id: UUID
    creator_id: UUID  # the applying creator (B12 is /matches/{campaign}/{creator})
    title: str
    brand_name: str
    brand_industry: str | None
    brand_city: str | None
    starts_on: date | None
    ends_on: date | None
    cap: float | None
    exclusivity_days: int | None
    exclusivity_scope: str | None
    constraints: list[str]
    lines: list[ApplyLineOut]
    card_adjustments: list[CardAdjustmentOut] = []
    card_total: float | None
    floor: float | None
    slots_total: int | None
    slots_used: int
    checks: list[ApplyCheckOut]
    match_score_id: UUID | None
    reciprocal: float | None
    open_proposal_id: UUID | None
    draft: str
    # The message above is the creator's saved draft (Save draft), not the suggestion.
    saved_draft: bool = False
    # B12: the brief in the brand's own words (falls back to the cleaned brief).
    brief: str | None = None


class CampaignResultRowOut(BaseModel):
    collaboration_id: UUID
    creator_id: UUID
    creator_name: str
    status: str
    rank: int | None
    match: float | None
    amount: float | None
    paid: bool
    posts: int | None  # None until the collaboration is completed
    views: int | None
    views_per_post: float | None
    median_views: float | None  # the creator's median before: what we expected per post
    cost_per_1k: float | None
    my_rating: int | None


class CampaignResultsOut(BaseModel):
    """E08: what a campaign delivered, creator by creator, and whether rank predicted it."""

    campaign_id: UUID
    title: str
    status: str
    ends_on: date | None
    budget_max: float | None
    committed: float
    paid_total: float
    completed: int
    total: int  # collaborations that were not cancelled
    views: int | None
    cost_per_1k: float | None
    rows: list[CampaignResultRowOut]


class CollaborationBoardOut(BaseModel):
    columns: dict[str, list[CollaborationSummaryOut]]  # status -> cards, kanban order
    total: int
