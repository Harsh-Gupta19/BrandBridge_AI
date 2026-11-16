"""Pydantic v2 request/response models for the creator profile and its setup flow.

The frontend mirror is frontend/src/services/Creators/types.ts; keep both in step.

    GET  /creators/me                     -> CreatorProfileOut (404 until a profile exists)
    POST /creators                        -> CreatorProfileOut (first save)
    PUT  /creators/{creator_id}           -> CreatorProfileOut (every later "Save and continue")
    GET  /creators/{creator_id}/content   -> ContentItemPage (posts read from platforms)

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import ContentType, DataProvenance


class CreatorProfileStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class CreatorSetupStep(StrEnum):
    """Every screen of creator setup, in the order a creator walks them (A03 -> B01...B09)."""

    CONNECT_ACCOUNTS = "CONNECT_ACCOUNTS"
    FIRST_SYNC = "FIRST_SYNC"
    BASICS = "BASICS"
    CONTENT = "CONTENT"
    RATES_AVAILABILITY = "RATES_AVAILABILITY"
    VALUES = "VALUES"
    REVIEW = "REVIEW"


class CreatorSetupSection(StrEnum):
    CONNECT = "CONNECT"
    PROFILE = "PROFILE"
    RATES = "RATES"
    VALUES = "VALUES"


class SectionStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


class ApiPlatform(StrEnum):
    """The platforms a creator can connect (Platform.MANUAL is internal)."""

    INSTAGRAM = "INSTAGRAM"
    YOUTUBE = "YOUTUBE"
    BLUESKY = "BLUESKY"


class SocialAccountStatus(StrEnum):
    VERIFIED = "VERIFIED"
    PUBLIC = "PUBLIC"
    # A brand's Instagram saved by handle, with nothing read (no sign-in): shown without a tick.
    HANDLE_ONLY = "HANDLE_ONLY"
    SYNCING = "SYNCING"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"


class ContentFormat(StrEnum):
    INSTAGRAM_REEL = "INSTAGRAM_REEL"
    INSTAGRAM_STORY = "INSTAGRAM_STORY"
    INSTAGRAM_CAROUSEL = "INSTAGRAM_CAROUSEL"
    INSTAGRAM_STATIC_POST = "INSTAGRAM_STATIC_POST"
    YOUTUBE_LONG_FORM = "YOUTUBE_LONG_FORM"
    YOUTUBE_SHORTS = "YOUTUBE_SHORTS"
    BLUESKY_POST = "BLUESKY_POST"


class RateFormat(StrEnum):
    YOUTUBE_LONG_FORM = "YOUTUBE_LONG_FORM"
    YOUTUBE_SHORTS = "YOUTUBE_SHORTS"
    YOUTUBE_LIVE = "YOUTUBE_LIVE"
    INSTAGRAM_REEL = "INSTAGRAM_REEL"
    INSTAGRAM_POST_AND_STORY = "INSTAGRAM_POST_AND_STORY"
    INSTAGRAM_CAROUSEL = "INSTAGRAM_CAROUSEL"
    INSTAGRAM_LIVE = "INSTAGRAM_LIVE"
    BLUESKY_POST = "BLUESKY_POST"
    CUSTOM = "CUSTOM"


class CollaborationType(StrEnum):
    PAID = "PAID"
    AFFILIATE = "AFFILIATE"
    BARTER = "BARTER"
    GIFTING = "GIFTING"


class AvailabilityStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"


class CreatorGender(StrEnum):
    """Optional self-description. Never inferred; the creator picks it or leaves it blank."""

    MALE = "MALE"
    FEMALE = "FEMALE"
    NON_BINARY = "NON_BINARY"
    PREFER_NOT_TO_SAY = "PREFER_NOT_TO_SAY"


class TravelScope(StrEnum):
    NONE = "NONE"
    STATE = "STATE"
    COUNTRY = "COUNTRY"
    ANYWHERE = "ANYWHERE"


class ContentAnalysisStatus(StrEnum):
    RUNNING = "RUNNING"
    READY = "READY"
    FAILED = "FAILED"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class SuggestionDecision(StrEnum):
    USED = "USED"
    IGNORED = "IGNORED"


ProfileField = Literal["display_name", "headline", "bio", "profile_image_url", "city"]
FieldSource = Literal["INSTAGRAM", "YOUTUBE", "BLUESKY", "CREATOR"]


# ---- Read models -------------------------------------------------------------


class SectionCompletenessOut(BaseModel):
    section: CreatorSetupSection
    status: SectionStatus
    weight: float


class CompletenessOut(BaseModel):
    score: float
    publish_threshold: float
    sections: list[SectionCompletenessOut]


class SocialMetricsOut(BaseModel):
    followers: int | None
    median_views: float | None
    average_views: float | None
    average_likes: float | None
    average_comments: float | None
    engagement_rate: float | None
    posts_last_30_days: int | None
    sample_size: int | None
    total_content: int | None
    captured_at: datetime


class SocialAccountOut(BaseModel):
    """A connected account. Tokens never leave the server."""

    id: UUID
    platform: ApiPlatform
    handle: str
    display_name: str | None
    profile_url: str | None
    account_type: str | None
    status: SocialAccountStatus
    verified_by_oauth: bool
    data_provenance: DataProvenance
    permissions: list[str]
    token_expires_at: datetime | None
    last_synced_at: datetime | None
    metrics: SocialMetricsOut | None
    content_items_count: int


class ContentShare(BaseModel):
    label: str
    share: float


class LanguageShare(BaseModel):
    code: str
    share: float


class DetectedFormat(BaseModel):
    format: ContentFormat
    seen: int


class CategoryShare(BaseModel):
    category: str
    share: float


class ContentAnalysisOut(BaseModel):
    status: ContentAnalysisStatus
    posts_read: int = 0
    posts_total: int = 0
    analysed_at: datetime | None = None
    topics: list[ContentShare] = []
    languages: list[LanguageShare] = []
    detected_formats: list[DetectedFormat] = []
    suggested_categories: list[str] = []
    suggested_topics: list[str] = []
    low_content_categories: list[CategoryShare] = []
    decision: SuggestionDecision | None = None


class CreatorPreferencesOut(BaseModel):
    min_rate_inr: float | None
    max_campaigns_month: int | None
    responds_within_hours: int | None
    collaboration_types: list[CollaborationType]
    excluded_categories: list[str]
    values_statement: str | None
    is_paused: bool


class RateCardItemModel(BaseModel):
    """One row of the rate table. Read and write share this shape."""

    format: RateFormat
    platform: ApiPlatform | None
    content_type: ContentType
    label: str | None = Field(default=None, max_length=80)
    offered: bool
    rate_amount: float | None = Field(default=None, ge=0, le=100_000_000)
    is_negotiable: bool = True
    usage_days: int | None = Field(default=None, ge=0, le=3650)

    @model_validator(mode="after")
    def custom_rows_need_a_label(self) -> RateCardItemModel:
        if self.format == RateFormat.CUSTOM and not (self.label or "").strip():
            raise ValueError("A custom format needs a name")
        return self


class BundleItemModel(BaseModel):
    rate_key: str = Field(min_length=1, max_length=120)
    quantity: int = Field(ge=1, le=50)


class RateBundleModel(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    items: list[BundleItemModel] = Field(min_length=1, max_length=20)
    price_inr: float = Field(ge=0, le=100_000_000)
    active: bool = True


class AvailabilityRangeModel(BaseModel):
    start_date: date
    end_date: date
    status: AvailabilityStatus
    notes: str | None = Field(default=None, max_length=240)

    @model_validator(mode="after")
    def end_not_before_start(self) -> AvailabilityRangeModel:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class CreatorProfileOut(BaseModel):
    id: UUID
    user_id: UUID
    status: CreatorProfileStatus
    setup_step: CreatorSetupStep
    completed_steps: list[CreatorSetupStep]
    completeness: CompletenessOut

    display_name: str
    headline: str | None
    gender: CreatorGender | None
    gender_visible: bool
    bio: str | None
    profile_image_url: str | None
    country_code: str | None
    city: str | None
    travel_scope: TravelScope
    languages: list[str]
    field_sources: dict[str, FieldSource]

    categories: list[str]
    content_topics: list[str]
    content_formats: list[ContentFormat]
    custom_formats: list[str]
    content_analysis: ContentAnalysisOut

    preferences: CreatorPreferencesOut
    rate_card: list[RateCardItemModel]
    bundles: list[RateBundleModel]
    availability: list[AvailabilityRangeModel]
    social_accounts: list[SocialAccountOut]

    is_discoverable: bool
    published_at: datetime | None
    updated_at: datetime


class ContentItemOut(BaseModel):
    """One post read from a platform, with its engagement counts."""

    id: UUID
    platform: ApiPlatform | None
    external_content_id: str | None
    media_type: ContentType | None
    caption: str | None
    published_at: datetime | None
    url: str | None
    view_count: int | None
    like_count: int | None
    comment_count: int | None
    share_count: int | None
    organic_or_sponsored: str
    data_provenance: DataProvenance


class ContentItemPage(BaseModel):
    items: list[ContentItemOut]
    total: int
    limit: int
    offset: int


class CreatorCollaborationsOut(BaseModel):
    active: int
    completed: int


class CreatorClusterOut(BaseModel):
    label: str
    share: float
    item_count: int | None


class CreatorMatchOut(BaseModel):
    """The stored score for this creator on one campaign (E04 opened from discovery)."""

    campaign_id: UUID
    match_score_id: UUID
    rank: int | None
    reciprocal: float | None
    brand_side: float | None
    creator_side: float | None
    semantic: float | None
    eligibility_status: str


class CreatorPublicOut(BaseModel):
    """What a brand sees of a creator (E04): the public card, reach, rates, availability,
    values and recent posts. No preferences a creator keeps private (exclusions, minimum
    rate), no setup state, no tokens; gender only when the creator chose to show it."""

    id: UUID
    display_name: str
    headline: str | None
    bio: str | None
    profile_image_url: str | None
    gender: CreatorGender | None
    country_code: str | None
    city: str | None
    travel_scope: TravelScope
    languages: list[str]
    categories: list[str]
    content_topics: list[str]
    content_formats: list[ContentFormat]
    completeness_score: float
    is_discoverable: bool
    published_at: datetime | None
    values_statement: str | None
    collaboration_types: list[CollaborationType]
    responds_within_hours: int | None
    social_accounts: list[SocialAccountOut]
    rate_card: list[RateCardItemModel]
    bundles: list[RateBundleModel]
    availability: list[AvailabilityRangeModel]
    collaborations: CreatorCollaborationsOut
    recent_content: list[ContentItemOut]
    clusters: list[CreatorClusterOut]  # what they actually make, from their posts
    max_campaigns_month: int | None
    match: CreatorMatchOut | None  # when opened with ?campaign_id= by that campaign's brand
    is_me: bool


# ---- Write models ------------------------------------------------------------


def _clean_list(values: list[str], *, max_items: int, max_length: int) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        text = value.strip()
        if not text:
            continue
        if len(text) > max_length:
            raise ValueError(f"Each entry must be at most {max_length} characters")
        if text.casefold() not in {item.casefold() for item in cleaned}:
            cleaned.append(text)
    if len(cleaned) > max_items:
        raise ValueError(f"At most {max_items} entries")
    return cleaned


class CreatorProfileFields(BaseModel):
    """creator_profiles columns a client may send. Computed columns are deliberately absent."""

    model_config = ConfigDict(str_strip_whitespace=True)

    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    headline: str | None = Field(default=None, max_length=160)
    gender: CreatorGender | None = None
    gender_visible: bool | None = None  # "show on my card"; False until switched on
    bio: str | None = Field(default=None, max_length=5000)
    profile_image_url: str | None = Field(default=None, max_length=500)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    city: str | None = Field(default=None, max_length=120)
    travel_scope: TravelScope | None = None
    languages: list[str] | None = None
    categories: list[str] | None = None
    content_topics: list[str] | None = None
    content_formats: list[ContentFormat] | None = None
    custom_formats: list[str] | None = None
    suggestion_decision: SuggestionDecision | None = None
    is_discoverable: bool | None = None

    @field_validator("country_code")
    @classmethod
    def country_is_two_letters(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.isalpha():
            raise ValueError("country_code must be two letters")
        return value.upper()

    @field_validator("languages", "categories", "content_topics")
    @classmethod
    def clean_tags(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _clean_list(value, max_items=30, max_length=60)

    @field_validator("custom_formats")
    @classmethod
    def clean_custom_formats(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _clean_list(value, max_items=10, max_length=60)


class SocialAccountWrite(BaseModel):
    """Attach a finished connection. The server reads the data it collected itself, so the
    numbers on a profile can't be edited from the browser."""

    connection_id: UUID


class CreatorPreferencesWrite(BaseModel):
    min_rate_inr: float | None = Field(default=None, ge=0, le=100_000_000)
    max_campaigns_month: int | None = Field(default=None, ge=0, le=100)
    responds_within_hours: int | None = Field(default=None, ge=1, le=720)
    collaboration_types: list[CollaborationType] | None = None
    excluded_categories: list[str] | None = None
    values_statement: str | None = Field(default=None, max_length=2000)
    is_paused: bool | None = None

    @field_validator("excluded_categories")
    @classmethod
    def clean_categories(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _clean_list(value, max_items=30, max_length=60)


class RateCardWrite(BaseModel):
    items: list[RateCardItemModel] = Field(max_length=40)
    bundles: list[RateBundleModel] = Field(default=[], max_length=20)


class CreatorProfileWrite(BaseModel):
    """Body of POST /creators and PUT /creators/{creator_id}.

    Each step sends only its own sections; the server writes each section to its table(s),
    records the step as done and recomputes completeness. Fields left out are not touched;
    to clear a nullable field, send it as null.
    """

    setup_step: CreatorSetupStep
    profile: CreatorProfileFields | None = None
    social_accounts: list[SocialAccountWrite] | None = Field(default=None, max_length=3)
    preferences: CreatorPreferencesWrite | None = None
    rate_card: RateCardWrite | None = None
    availability: list[AvailabilityRangeModel] | None = Field(default=None, max_length=200)
    publish: bool = False
