"""Global search and creator opportunity contracts; no ORM dependencies."""

from datetime import date
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field


class SearchKind(StrEnum):
    BRAND = "brand"
    CAMPAIGN = "campaign"
    CREATOR = "creator"


class SearchDocument(BaseModel):
    """Public text assembled by the repository for indexing."""

    kind: SearchKind
    id: UUID
    title: str
    text: str
    brand_id: UUID | None = None


class SearchRequest(BaseModel):
    q: str = Field(min_length=2, max_length=500)
    kind: SearchKind | None = None
    limit: int = Field(default=10, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=1000)


class SearchHit(BaseModel):
    kind: SearchKind
    id: UUID
    title: str
    snippet: str
    brand_id: UUID | None = None
    semantic_similarity: float
    lexical_score: float
    rank_score: float
    reason: str


class SearchResponse(BaseModel):
    query: str
    items: list[SearchHit]
    counts: dict[SearchKind, int]
    total: int
    encoder: str
    encoder_revision: str
    corpus_version: str
    ranking_version: str = "rrf-v1"
    scope: str = "Public brands, published campaigns and discoverable creators"
    # Matching v3.1 fallback: entries matched by keyword only because they have no current vector.
    keyword_only: int | None = Field(default=None, exclude_if=lambda v: v is None)


# ---- Creator opportunities ---------------------------------------------------

class OpportunityRequest(BaseModel):
    creator_id: UUID
    as_of: date
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=1000)
    min_similarity: float = Field(default=0.0, ge=-1, le=1)
    min_creator_score: float = Field(default=0.5, ge=0, le=1)


class OpportunityDecision(BaseModel):
    campaign_id: UUID
    title: str
    reasons: list[str]


class OpportunitySideScore(BaseModel):
    score: float = Field(ge=0, le=1)
    components: dict[str, float | None]
    effective_weights: dict[str, float]
    observed_weight: float = Field(ge=0, le=1)


class OpportunityHit(OpportunityDecision):
    brand_id: UUID
    semantic_similarity: float
    eligibility: str
    review_flags: list[str]
    brand_side_score: float = Field(ge=0, le=1)
    creator_side_score: float = Field(ge=0, le=1)
    reciprocal_score: float = Field(ge=0, le=1)
    brand_components: OpportunitySideScore
    creator_components: OpportunitySideScore
    brief_excerpt: str = ""


class OpportunityResponse(BaseModel):
    creator_id: UUID
    creator_name: str
    categories: list[str]
    topics: list[str]
    as_of: date
    candidates_evaluated: int
    eligible_count: int
    below_similarity_count: int
    below_creator_score_count: int
    min_creator_score: float
    creator_gate_excluded: list[OpportunityDecision]
    total: int
    items: list[OpportunityHit]
    excluded: list[OpportunityDecision]
    ranking_version: str = "opportunity-reciprocal-rules-v1"
    scoring_note: str = (
        "Uncalibrated rule-based fit scores, not probabilities. Final ranking uses the "
        "harmonic mean of brand-side and creator-side fit, with a creator-side gate. "
        "Missing signals are omitted and available weights renormalized. "
        "Budget feasibility compares a per-deliverable rate with the cap, not an offered payment."
    )
