"""Search results ranked by the two-way match (screens v10, Flow 10: A04-A05c).

Search decides who or what is in the list (the built hybrid search, top 50); the two-way match
decides the order, with the same rows, scores and reasons as Discover (E01, brand) and
Opportunities (B11, creator). Nothing here is stored.

Layer rule: must not import SQLAlchemy models.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.discovery import CampaignSummary, RecommendationRow

SearchSort = Literal["match", "relevance"]
MatchedBy = Literal["meaning", "words", "both", "brand", "name"]


class SearchReason(BaseModel):
    """Why an entry matched the words: by meaning, by the exact words, or both."""

    matched_by: MatchedBy
    semantic_similarity: float | None = None  # cosine, when it matched by meaning
    lexical_score: float | None = None
    exact_name: bool = False  # the words are the campaign's (or brand's) own name
    snippet: str | None = None  # the public text it matched in
    relevance: int  # 1, 2, 3... in the words' order ("Most relevant")


# ---- brand: creators for a query (A04b / A05b) ------------------------------------------------


class CreatorSearchRow(RecommendationRow):
    """An E01 row plus why the creator matched the words."""

    search: SearchReason


class LeftOutReason(BaseModel):
    """One must-have the creator does not meet, worded like E03 ("FOLLOWERS", "12K < 50K")."""

    rule: str
    detail: str | None = None


class NamedLeftOutRow(BaseModel):
    """A creator the brand searched for by name who does not meet the campaign's must-haves.
    Listed by name with the reasons, so a name search never comes back silently empty."""

    creator_id: UUID
    creator_name: str | None = None
    name_match: Literal["exact", "partial"]
    reasons: list[LeftOutReason] = []
    search: SearchReason


class CreatorSearchPage(BaseModel):
    campaign: CampaignSummary | None = None
    query: str
    sort: SearchSort
    matched: int  # creators whose public text matches the words (top 50)
    passed: int  # of those, the ones who meet every must-have of the campaign
    left_out: int  # matched but excluded by a must-have
    left_out_by_rule: dict[str, int] = {}
    total: int  # rows after the filters, before paging
    limit: int
    offset: int
    items: list[CreatorSearchRow] = []
    # Left out (counted in left_out) but named by the words: exact names first.
    named_left_out: list[NamedLeftOutRow] = []
    keyword_only: int | None = Field(default=None, exclude_if=lambda v: v is None)


# ---- creator: campaigns and brands for a query (A04 / A05 / A05c) -----------------------------


class BrandSearchHit(BaseModel):
    id: UUID
    brand_name: str
    industry: str | None = None
    city: str | None = None
    open_campaigns: int = 0  # live campaigns open to creators now
    name_match: Literal["exact", "partial"] | None = None  # the words are (in) its name
    search: SearchReason
    # "You and <brand>": collaborations with this brand that are still running
    collaborations_in_progress: int = 0
    collaboration_id: UUID | None = None  # the latest running one (C07)
    collaboration_campaign: str | None = None


class CampaignSearchPage(BaseModel):
    query: str
    sort: SearchSort
    platform: str | None = None
    brands: list[BrandSearchHit] = []  # best name match first
    matched: int  # live campaigns whose words match (plus a named brand's live campaigns)
    total: int  # open to the creator, after the filter
    limit: int
    offset: int
    # B11 cards (the Opportunities section dict) plus "search" and "in_collaboration"
    campaigns: list[dict[str, Any]] = []
    not_open: int = 0  # matched campaigns her own limits left out (counts only, no names)
    not_open_by_rule: dict[str, int] = {}
    keyword_only: int | None = Field(default=None, exclude_if=lambda v: v is None)


# ---- documents for a query (A04 / A04b "Documents") -------------------------------------------


class DocumentSearchHit(BaseModel):
    """One document whose text matches the words, at its best passage: "p.7 · 'Say millet-based…'"."""

    document_id: UUID
    title: str
    page: int | None = None
    snippet: str  # the passage around the words


class DocumentSearchPage(BaseModel):
    query: str
    items: list[DocumentSearchHit] = []
