"""Pydantic models for the Wall (Build Manual Part 5, wireframes 10 and 11).

Post text is user-generated content: it is returned as text, never interpreted, and never
sent to a model by this module.

Layer rule: must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

PostKind = Literal["IDEA", "OPEN_CALL", "RESULT", "QUESTION", "TIP"]
POST_KINDS: tuple[str, ...] = ("IDEA", "OPEN_CALL", "RESULT", "QUESTION", "TIP")
Audience = Literal["EVERYONE", "FOLLOWERS"]


class PostCreate(BaseModel):
    kind: PostKind = "IDEA"
    body: str = Field(min_length=1, max_length=2000)
    topics: list[str] = Field(default_factory=list, max_length=10)
    linked_campaign_id: UUID | None = None
    media_uri: str | None = Field(default=None, max_length=500)
    audience: Audience = "EVERYONE"  # FOLLOWERS: only people who follow me (and me) see it
    draft: bool = False  # saved for me only (status DRAFT) until I publish it


class PostUpdate(BaseModel):
    """Changes to my own post. A draft can change its kind, text, tags, audience and linked
    campaign, and be published. A published open call can be closed and reopened."""

    kind: PostKind | None = None
    body: str | None = Field(default=None, min_length=1, max_length=2000)
    topics: list[str] | None = Field(default=None, max_length=10)
    linked_campaign_id: UUID | None = None
    audience: Audience | None = None
    publish: bool = False
    closed: bool | None = None


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


class FollowIn(BaseModel):
    kind: Literal["BRAND", "CREATOR"]


class ToProposalIn(BaseModel):
    """The bridge: a normal proposal from a thread. A creator pitches the linked campaign (or
    ``campaign_id``); a brand invites the post's author to one of its campaigns."""

    campaign_id: UUID | None = None
    message: str | None = Field(default=None, max_length=2000)
    amount: Decimal | None = Field(default=None, ge=0, le=Decimal("99999999.99"))


class AuthorOut(BaseModel):
    profile_id: UUID
    role: str  # BRAND | CREATOR
    name: str


class LinkedCampaignOut(BaseModel):
    id: UUID
    title: str
    status: str
    brand_name: str = ""
    starts_on: date | None = None
    ends_on: date | None = None
    max_rate_inr: float | None = None
    content_types: list[str] = []
    constraints: list[str] = []
    geographies: list[str] = []
    languages: list[str] = []
    exclusivity_days: int | None = None
    exclusivity_scope: str | None = None


class CommentOut(BaseModel):
    id: UUID
    author: AuthorOut
    body: str
    created_at: datetime | None
    applied: bool = False  # a creator with a proposal on the post's linked campaign


class PostOut(BaseModel):
    id: UUID
    author: AuthorOut
    kind: str
    body: str
    topics: list[str]
    linked_campaign: LinkedCampaignOut | None
    status: str
    reply_count: int
    reaction_count: int
    reacted_by_me: bool
    following_author: bool
    is_mine: bool
    audience: str = "EVERYONE"
    created_at: datetime | None
    edited_at: datetime | None
    # My own proposal on the linked campaign (creator viewers), so the card can say
    # "View your proposal" instead of "Apply".
    my_proposal_id: UUID | None = None
    # The first comment of an open call, shown under the card in the feed.
    top_comment: CommentOut | None = None


class PairMatchOut(BaseModel):
    """The stored match for (linked campaign, viewer creator). Read only; the Wall never
    computes or changes a score."""

    campaign_id: UUID
    # The viewer's creator profile, for the link to B12 (the campaign as matched to them).
    creator_id: UUID | None = None
    reciprocal: float | None
    brand_side: float | None
    creator_side: float | None


class AuthorAboutOut(BaseModel):
    profile_id: UUID
    role: str
    name: str
    subtitle: str | None  # industry or headline
    city: str | None
    website: str | None
    description: str | None
    followers: int
    posts: int
    payment_terms_days: int | None


class OpenCallOut(BaseModel):
    post_id: UUID
    campaign: LinkedCampaignOut
    my_match: float | None


class ThreadOut(BaseModel):
    post: PostOut
    comments: list[CommentOut]
    my_match: PairMatchOut | None = None
    my_proposal_id: UUID | None = None
    author_about: AuthorAboutOut | None = None
    other_open_calls: list[OpenCallOut] = []


class FeedOut(BaseModel):
    items: list[PostOut]
    next_cursor: str | None
    counts: dict[str, int] = {}  # published posts per kind, for the filter tabs
    me: AuthorOut | None  # the profile I post as, or None when the account has no profile yet


class FollowOut(BaseModel):
    profile_id: UUID
    kind: str
    following: bool


class ProfileCardOut(BaseModel):
    profile_id: UUID
    role: str
    name: str
    subtitle: str | None
    following: bool


class TopicCountOut(BaseModel):
    topic: str
    posts: int


class SidebarOut(BaseModel):
    """F01 right column: who I follow, topics this week, people I might follow (authors of
    recent posts; never from matches)."""

    following: list[ProfileCardOut]
    trending: list[TopicCountOut]
    suggestions: list[ProfileCardOut]


class ResponseOut(BaseModel):
    creator_id: UUID
    name: str
    city: str | None
    languages: list[str]
    applied: bool
    commented: bool
    match: float | None
    latest_at: datetime | None
    proposal_id: UUID | None
    is_me: bool = False  # the brand user's own creator profile: no Invite


class ResponsesOut(BaseModel):
    """F04: creators who applied to the linked campaign or commented on the open call."""

    post_id: UUID
    campaign_id: UUID | None
    applied: int
    strong: int  # applied with a stored match of 70 % or more
    commented_only: int
    items: list[ResponseOut]


class MyCommentOut(BaseModel):
    id: UUID
    body: str
    created_at: datetime | None
    post_id: UUID
    post_excerpt: str


class ActivityOut(BaseModel):
    """F05: my posts and comments, and how people responded."""

    posts_count: int  # published (or closed) posts; drafts are in ``posts`` with status DRAFT
    reactions: int
    comments_received: int
    followers: int
    following: int
    posts: list[PostOut]
    comments: list[MyCommentOut]
