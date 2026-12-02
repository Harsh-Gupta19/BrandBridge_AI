"""Pydantic models for A06 Notifications: a read-only inbox derived from existing tables.

There is no notifications table, so nothing here is stored: every item is assembled on request
from proposals, collaborations, agreements, the Wall and the creator's opportunity feed. Read /
unread lives in the browser. The client composes the sentence from ``kind`` and the data fields
and builds the link from ``target_kind`` + ``target_id``.

Layer rule: must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

NotificationKind = Literal[
    "PROPOSAL",  # a proposal is waiting on my answer (new, or a counter)
    "AGREEMENT",  # an agreement draft waits for my approval
    "DRAFT_REVIEW",  # brand: the creator's content is in review
    "PAYMENT",  # brand: a completed collaboration has no payment recorded
    "COMMENT",  # someone commented on my Wall post
    "REACTION",  # someone reacted to my Wall post
    "FOLLOW",  # someone followed my profile
    "OPPORTUNITY",  # creator: a campaign in my opportunity feed
    "DOCUMENT",  # brand: an uploaded document finished processing (READY) or failed
]
NotificationCategory = Literal["proposals", "collaborations", "wall", "opportunities", "documents"]
TargetKind = Literal[
    "PROPOSAL", "COLLABORATION", "WALL_POST", "WALL_ME", "OPPORTUNITY", "DOCUMENT"
]


class NotificationOut(BaseModel):
    # Stable while nothing changes; a new version, comment or status gives a new id, so the
    # browser's read marks reset by themselves.
    id: str
    kind: NotificationKind
    category: NotificationCategory
    actor: str | None = None  # the other party's display name, when there is one
    title: str  # the object: campaign title or the start of the post
    body: str | None = None  # a short excerpt (comment text) when there is one
    status: str | None = None  # the object's status, e.g. SUBMITTED / COUNTER_OFFER
    amount: float | None = None
    previous_amount: float | None = None  # proposals: the first offer, for "You offered …"
    currency: str | None = None
    match: float | None = None  # proposals: the pair's two-way match when it came from a ranking
    pages: int | None = None  # documents: pages read
    needs_action: bool = False
    target_kind: TargetKind
    target_id: UUID | None = None
    created_at: datetime | None = None


class NotificationsOut(BaseModel):
    role: Literal["BRAND", "CREATOR"] | None = None  # the side the inbox was built for
    items: list[NotificationOut] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)  # per category
