"""B17 Content insights: how BrandBridge reads each of the signed-in creator's posts.

GET  /creators/me/content-insights                     header stats and content area cards
GET  /creators/me/content-insights/posts               one row per post, filterable, paged
POST /creators/me/content-items/{item_id}/topic         the creator fixes one post's topic

Owner only; nothing here is shown to brands. Never imports SQLAlchemy models.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.content_analysis import ContentModelOut, StaleReason


class InsightsFilter(StrEnum):
    ALL = "all"
    CANT_TELL = "cant_tell"
    PAID = "paid"
    FIXED = "fixed"


class ContentAreaCard(BaseModel):
    category: str
    share: float = Field(ge=0, le=1)
    posts: int = Field(ge=0)
    top_subcategories: list[str] = Field(max_length=3)
    example_item_ids: list[UUID] = Field(max_length=3)


class ContentInsightsOut(BaseModel):
    creator_id: UUID
    status: Literal["pending", "ready", "stale"]
    stale_reasons: list[StaleReason] = Field(default_factory=list)
    models: list[ContentModelOut] = Field(default_factory=list)
    usable_for_matching: bool = False
    posts_read: int = 0
    posts_total: int = 0
    # Posts the topic model couldn't place ("too short to tell").
    posts_gated: int = 0
    areas_count: int = 0
    # Share of posts with a paid commercial intent (anything but organic); None without Output02.
    paid_share: float | None = None
    # The paid share split by intent (brand_sponsored, affiliate_marketplace, self_promotion).
    paid_shares: dict[str, float] = Field(default_factory=dict)
    # Posts with a current topic fix by the creator.
    fixes: int = 0
    areas: list[ContentAreaCard] = Field(default_factory=list)


class PostTopic(BaseModel):
    category: str | None
    subcategory: str | None
    score: float | None
    # MODEL: the topic model's label · CREATOR: the creator's fix · GATED: too short to tell.
    source: Literal["MODEL", "CREATOR", "GATED"]


class PostPaid(BaseModel):
    # The commercial intent id (organic, brand_sponsored, …); None while it isn't read yet.
    value: str | None
    # True when a rule, not the model, decided it (e.g. a #ad hashtag).
    rule_decided: bool = False


class InsightPostOut(BaseModel):
    item_id: UUID
    platform: str | None
    caption_excerpt: str = Field(max_length=120)
    published_at: datetime | None
    url: str | None
    topic: PostTopic
    language: str | None
    paid: PostPaid
    fixed: bool
    intent: str | None = None
    formats: list[str] = []


class FilterCounts(BaseModel):
    all: int = 0
    cant_tell: int = 0
    paid: int = 0
    fixed: int = 0


class InsightPostsPage(BaseModel):
    items: list[InsightPostOut]
    total: int
    counts: FilterCounts
    # Posts left out of the table: the model failed on them, or hasn't read them yet.
    hidden_failed: int = 0
    hidden_pending: int = 0


class TopicFixIn(BaseModel):
    """A creator's fix of one post's topic: taxonomy ids (GET /taxonomy)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: str = Field(min_length=1, max_length=80)
    subcategory: str | None = Field(default=None, max_length=120)
