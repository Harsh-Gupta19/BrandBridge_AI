"""Pydantic v2 shapes for the campaign-match workflow (LangGraph, Build Manual F12).

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

RunState = Literal["running", "needs_confirmation", "waiting_for_approval", "approved",
                   "rejected", "completed", "failed"]


class CampaignMatchStart(BaseModel):
    campaign_id: UUID
    # E05: the shortlist to invite. Empty: the campaign's top N stored matches.
    creator_ids: list[UUID] = Field(default=[], max_length=20)


class CampaignMatchApprove(BaseModel):
    creator_ids: list[UUID] = Field(min_length=1, max_length=20)


class RunCandidate(BaseModel):
    creator_id: UUID
    creator_name: str | None = None
    rank: int | None = None
    status: str | None = None  # eligible | review
    brand_side_score: float | None = None
    creator_side_score: float | None = None
    reciprocal_score: float | None = None
    # PR 1's "Why this match?" (MatchExplanationOut as JSON); None when read back from the logs.
    explanation: dict[str, Any] | None = None


class RunDraft(BaseModel):
    proposal_id: UUID  # a DRAFT proposal: not submitted, not sent


class CampaignMatchRunOut(BaseModel):
    run_id: UUID
    campaign_id: UUID | None = None
    state: RunState
    candidates: list[RunCandidate] = []
    drafts: list[RunDraft] = []
    errors: list[str] = []
