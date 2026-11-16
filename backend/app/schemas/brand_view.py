"""Pydantic models for the brand page a creator sees (B16) and the brand's searchable
documents (B15).

Built only from stored rows. Never carries contact_name, contact_email or gstin.

Layer rule: must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel


class BrandAccountOut(BaseModel):
    platform: str
    handle: str | None
    profile_url: str | None
    verified: bool
    followers: int | None


class BrandProductOut(BaseModel):
    id: UUID
    name: str
    category: str | None
    price_inr: float | None


class BrandCampaignOut(BaseModel):
    """One published campaign with my stored match (None when I was never scored for it)."""

    id: UUID
    title: str
    product_name: str | None
    starts_on: date | None
    ends_on: date | None
    max_rate_inr: float | None
    content_types: list[str]
    eligibility_status: str | None
    reciprocal: float | None
    excluded_rule: str | None


class TrackRecordOut(BaseModel):
    """Worked out from collaborations, outcomes and proposals, not from the brand's claims."""

    completed: int
    paid: int
    pays_within_days: float | None
    rating: float | None
    rated_by: int
    reply_hours: float | None


class BrandWallPostOut(BaseModel):
    id: UUID
    post_kind: str
    body: str
    created_at: datetime
    reply_count: int
    reaction_count: int


class BrandWallOut(BaseModel):
    followers: int
    posts: int
    following: bool
    recent: list[BrandWallPostOut]


class BrandDocumentOut(BaseModel):
    id: UUID
    filename: str
    page_count: int | None
    sections: int
    ingest_status: str
    created_at: datetime


class BrandViewOut(BaseModel):
    brand_id: UUID
    brand_name: str
    industry: str | None
    city: str | None
    description: str | None
    website_url: str | None
    website_verified: bool
    logo_uri: str | None
    since_year: int | None
    payment_terms_days: int | None
    accounts: list[BrandAccountOut]
    products: list[BrandProductOut]
    campaigns: list[BrandCampaignOut]
    track_record: TrackRecordOut
    wall: BrandWallOut
    documents: list[BrandDocumentOut]
    # Asking about their documents goes through a campaign I was scored for (knowledge access).
    ask_campaign_id: UUID | None
