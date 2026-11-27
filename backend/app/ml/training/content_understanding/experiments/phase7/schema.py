"""creator_profile_summary_v2 (research schema, D152): today's ContentSummaryOut fields plus what
Phase 7 adds. Lives in the experiment package; production is not changed (deployment is a later,
separate plan)."""

from pydantic import BaseModel, Field


class ShareWithInterval(BaseModel):
    share: float
    ci95: tuple[float, float] | None = None  # bootstrap over the creator's posts


class PrimaryNiche(BaseModel):
    id: str
    share: float
    margin: float = Field(description="top-1 minus top-2 category share")


class TagShare(BaseModel):
    id: str
    share: float


class CreatorProfileSummaryV2(BaseModel):
    version: str = "creator_profile_summary_v2"
    # as ContentSummaryOut (production v1)
    category_shares: dict[str, float]
    content_areas: list[str]
    subcategory_shares: dict[str, float] = {}
    top_subject_tags: list[TagShare] = []
    language_shares: dict[str, float]
    commercial_shares: dict[str, float]
    sponsored_share: float | None
    sufficient_support: bool
    # added by Phase 7
    method: str = Field(
        description="M1 hard counts | M2 confidence | M3 + 1/n + recency | M4 + abstain"
    )
    recency_half_life_days: float | None = None
    posts: int
    effective_posts: float = Field(description="sum of post weights after 1/n, recency, abstain")
    abstained_posts: int = 0
    primary_niche: PrimaryNiche | None
    category_share_intervals: dict[str, ShareWithInterval] = {}
    languages: list[str] = Field(
        description="language groups with share >= 0.10 and >= 3 posts (R4)"
    )
    sponsored_heavy: bool | None = Field(None, description="sponsored share > 0.35 (authenticity)")
    mean_calibrated_confidence: float | None = None
    model_versions: dict[str, str] = {}
