"""Pydantic v2 request/response models for campaigns (D06 -> D09).

Mirrors the frontend contract in frontend/src/services/Campaigns/types.ts. Like brand setup, each
new-campaign screen sends only its own part together with the step it saves.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.content_types import (
    current_content_type,
    current_content_types,
    current_objective,
)
from app.core.taxonomy.normalise import to_stored_id, to_stored_ids
from app.schemas.creator import ApiPlatform, CollaborationType

TITLE_MAX = 120
BRIEF_MAX = 4000
# A brief needs this many words before it can be read (frontend MIN_BRIEF_WORDS).
MIN_BRIEF_WORDS = 15


class CampaignStatusApi(StrEnum):
    DRAFT = "DRAFT"
    PARSED = "PARSED"  # the brief was read; waiting for the brand to check it (D08)
    READY = "READY"  # confirmed by a person; the shortlist can be shaped (D09)
    PUBLISHED = "PUBLISHED"
    PAUSED = "PAUSED"
    CLOSED = "CLOSED"
    ARCHIVED = "ARCHIVED"


class CampaignStep(StrEnum):
    DESCRIBE = "DESCRIBE"
    CHECK_BRIEF = "CHECK_BRIEF"
    SHORTLIST = "SHORTLIST"


class Deliverable(StrEnum):
    INSTAGRAM_REEL = "INSTAGRAM_REEL"
    INSTAGRAM_STORY = "INSTAGRAM_STORY"
    INSTAGRAM_POST = "INSTAGRAM_POST"
    INSTAGRAM_CAROUSEL = "INSTAGRAM_CAROUSEL"
    YOUTUBE_VIDEO = "YOUTUBE_VIDEO"  # a long-form video
    YOUTUBE_SHORT = "YOUTUBE_SHORT"
    YOUTUBE_LIVE = "YOUTUBE_LIVE"
    BLUESKY_POST = "BLUESKY_POST"


class CampaignObjective(StrEnum):
    AWARENESS = "AWARENESS"
    LAUNCH = "LAUNCH"
    SALES = "SALES"
    CONTENT = "CONTENT"


class DiscoveryModeApi(StrEnum):
    CONVENTIONAL = "CONVENTIONAL"
    ADJACENT = "ADJACENT"
    FRESH_TO_VERTICAL = "FRESH_TO_VERTICAL"
    NO_PREFERENCE = "NO_PREFERENCE"


class CompetitorAssociation(StrEnum):
    """Stored as campaign_competitor_policies.association_type PAID_ONLY / ANY_MENTION."""

    PAID_PARTNERSHIP = "PAID_PARTNERSHIP"
    ANY_MENTION = "ANY_MENTION"


class CompetitorAction(StrEnum):
    EXCLUDE = "EXCLUDE"
    FLAG = "FLAG"


ExtractedField = Literal[
    "objective",
    "budget",
    "dates",
    "deliverables",
    "platforms",
    "geographies",
    "audience_age",
    "languages",
    "min_followers",
    "max_rate",
    "categories",
    "rules",
    "exclusivity",
    "competitors",
]


# ---- Read models ----------------------------------------------------------------------


class ExtractionOut(BaseModel):
    field: ExtractedField
    confidence: float
    source_span: str | None


class CategoryReadingOut(BaseModel):
    """What a category word in the brief was read as: 'millet snacks' -> Food & cooking."""

    words: list[str]
    term_id: str  # taxonomy category or subcategory id
    name: str  # "Food & cooking" or "Beauty & personal care / Skincare"
    subject_tags: list[str] = []


class ModelSuggestion(BaseModel):
    """The deal type the brief points at ("discount code" -> AFFILIATE), for D08 to offer."""

    value: CollaborationType
    source_span: str | None = None


class DeliverableCount(BaseModel):
    """One line of what each creator delivers: 3 x INSTAGRAM_REEL."""

    model_config = ConfigDict(extra="forbid")

    content_type: Deliverable
    count: int = Field(ge=1, le=20)


def _one_line_per_type(value: list[DeliverableCount]) -> list[DeliverableCount]:
    seen: set[Deliverable] = set()
    for line in value:
        if line.content_type in seen:
            raise ValueError(
                f"{line.content_type.value} is listed twice; give one count per content type."
            )
        seen.add(line.content_type)
    return value


class RequirementsFields(BaseModel):
    """campaign_requirements: the typed reading of the brief, as the brand confirms it."""

    model_config = ConfigDict(extra="forbid")

    category: str | None = Field(default=None, max_length=64)
    target_age_min: int | None = Field(default=None, ge=13, le=99)
    target_age_max: int | None = Field(default=None, ge=13, le=99)
    geographies: list[str] = Field(default_factory=list, max_length=40)
    languages: list[str] = Field(default_factory=list, max_length=20)
    platforms: list[ApiPlatform] = Field(default_factory=list)
    content_types: list[Deliverable] = Field(default_factory=list)
    min_followers: int | None = Field(default=None, ge=0)
    max_rate_inr: float | None = Field(default=None, ge=0)
    preferred_categories: list[str] = Field(default_factory=list, max_length=20)
    mandatory_constraints: list[str] = Field(default_factory=list, max_length=20)
    exclusivity_days: int | None = Field(default=None, ge=0, le=365)
    exclusivity_scope: str | None = Field(default=None, max_length=120)
    physical_attendance: bool = False
    attendance_city: str | None = Field(default=None, max_length=120)
    # 0018_matching_inputs: the terms the matching rules read (design Appendix B.2).
    # The deal on offer; BARTER_PLUS_FEE is not a model and is refused (422).
    collaboration_model: CollaborationType | None = None
    # What each creator delivers, with counts. `content_types` is kept as its distinct types.
    deliverables: list[DeliverableCount] = Field(default_factory=list, max_length=20)
    # True: no budget stretch; the limit is max_rate_inr itself.
    strict_budget: bool = False


class RequirementsCheck(RequirementsFields):
    """The requirements D08 sends back when the brand confirms.

    The page echoes the requirements it was shown, `confirmed_at` included. That value is
    accepted and dropped: only the server sets `confirmed_at`, when the brand confirms.
    """

    confirmed_at: datetime | None = Field(
        default=None,
        exclude=True,
        description="Ignored; the server records when the brand confirms.",
    )

    @field_validator("category")
    @classmethod
    def category_is_a_taxonomy_id(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return to_stored_id(value, what="campaign category")

    @field_validator("preferred_categories")
    @classmethod
    def preferred_are_taxonomy_ids(cls, value: list[str]) -> list[str]:
        """Stored as taxonomy ids; an ambiguous or unknown word is refused (422)."""
        return to_stored_ids(value, what="creator category")

    @field_validator("deliverables")
    @classmethod
    def one_line_per_content_type(cls, value: list[DeliverableCount]) -> list[DeliverableCount]:
        return _one_line_per_type(value)


class RequirementsOut(RequirementsFields):
    model_config = ConfigDict(extra="ignore")

    confirmed_at: datetime | None = None

    @field_validator("content_types", mode="before")
    @classmethod
    def older_content_types_read_as_current(cls, value: object) -> object:
        """Rows stored before the deliverable names hold REEL, STORY, ...: shown as today's
        values. An unknown value is still refused, with its name."""
        return current_content_types(value) if isinstance(value, list) else value

    @field_validator("deliverables", mode="before")
    @classmethod
    def older_deliverables_read_as_current(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        return [
            {**line, "content_type": current_content_type(line.get("content_type"))}
            if isinstance(line, dict) else line
            for line in value
        ]


class DiscoveryPolicyOut(BaseModel):
    mode: DiscoveryModeApi
    enable_fairness_rerank: bool
    # Derived from the mode on the server.
    novelty_weight: float
    diversity_lambda: float


class CompetitorEntryOut(BaseModel):
    id: UUID
    parent_entity: str
    brand: str
    product_line: str | None
    aliases: list[str]


class CompetitorPolicyOut(BaseModel):
    competitor: CompetitorEntryOut
    association_type: CompetitorAssociation
    lookback_days: int
    action: CompetitorAction


class IntentShare(BaseModel):
    id: str  # a taxonomy intent id
    name: str
    share: float


class IntentReading(BaseModel):
    """What the campaign is read to want (Matching v3.1, Phase 6b): the objective's intents, moved
    by intent words in the brief. Shown on D08 as "we read the brief as …"."""

    wanted: list[IntentShare]  # largest first
    words_found: dict[str, list[str]] = {}


class CampaignOut(BaseModel):
    id: UUID
    brand_profile_id: UUID
    status: CampaignStatusApi
    step: CampaignStep

    title: str
    product_id: UUID | None
    raw_brief: str
    objective: CampaignObjective | None
    budget_min: float | None
    budget_max: float | None
    currency: str
    starts_on: date | None
    ends_on: date | None
    preferred_platforms: list[ApiPlatform]
    content_formats: list[Deliverable]

    requirements: RequirementsOut

    extraction: list[ExtractionOut]
    category_readings: list[CategoryReadingOut] = []
    # Deliverable counts named in the brief, for the brand to confirm on D08 (never stored as
    # requirements until confirmed).
    deliverable_suggestions: list[DeliverableCount] = []
    # The deal type the brief points at, offered on D08; the brand's own choice always wins.
    collaboration_model_suggestion: ModelSuggestion | None = None
    intent_reading: IntentReading | None = None
    parser_version: str | None
    parsed_at: datetime | None
    confirmed_at: datetime | None

    is_discoverable: bool
    discovery_policy: DiscoveryPolicyOut | None
    competitor_policies: list[CompetitorPolicyOut]
    discovery_running: bool
    published_at: datetime | None
    updated_at: datetime

    @field_validator("content_formats", mode="before")
    @classmethod
    def older_formats_read_as_current(cls, value: object) -> object:
        return current_content_types(value) if isinstance(value, list) else value

    @field_validator("objective", mode="before")
    @classmethod
    def older_objective_reads_as_current(cls, value: object) -> object:
        """CONSIDERATION (older rows) is shown as AWARENESS; an unknown value is still refused."""
        return current_objective(value)


class CampaignSummaryOut(BaseModel):
    """One row of D06."""

    id: UUID
    title: str
    product_name: str | None
    product_id: UUID | None
    status: CampaignStatusApi
    step: CampaignStep
    starts_on: date | None
    ends_on: date | None
    budget_max: float | None
    matched: int
    invited: int
    signed: int
    committed_spend_inr: float
    discovery_running: bool
    updated_at: datetime


# ---- Writes ---------------------------------------------------------------------------


class CampaignDescribe(BaseModel):
    """D07."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=TITLE_MAX)
    product_id: UUID | None = None
    raw_brief: str = Field(max_length=BRIEF_MAX)
    preferred_platforms: list[ApiPlatform] = Field(default_factory=list)
    content_formats: list[Deliverable] = Field(default_factory=list)
    # The brand's own bundle per creator, with counts ("1 Reel + 2 Stories"). When sent, its
    # distinct types are the content formats; the counts are what D08 starts from.
    deliverables: list[DeliverableCount] = Field(default_factory=list, max_length=20)

    @field_validator("deliverables")
    @classmethod
    def one_line_per_content_type(cls, value: list[DeliverableCount]) -> list[DeliverableCount]:
        return _one_line_per_type(value)


class CampaignCheck(BaseModel):
    """D08: the brief as the brand confirms it."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=TITLE_MAX)
    objective: CampaignObjective | None = None
    budget_min: float | None = Field(default=None, ge=0)
    budget_max: float | None = Field(default=None, ge=0)
    starts_on: date | None = None
    ends_on: date | None = None
    requirements: RequirementsCheck
    is_discoverable: bool = True


class DiscoveryWrite(BaseModel):
    """D09 preset."""

    model_config = ConfigDict(extra="forbid")

    mode: DiscoveryModeApi
    enable_fairness_rerank: bool


class CompetitorPolicyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competitor_id: UUID
    association_type: CompetitorAssociation = CompetitorAssociation.PAID_PARTNERSHIP
    lookback_days: int = Field(default=180, ge=0, le=730)
    action: CompetitorAction = CompetitorAction.FLAG


class CampaignWrite(BaseModel):
    """Body of POST /campaigns and PUT /campaigns/{id}.

    - DESCRIBE: ``describe``; ``read_brief: true`` reads the brief (DRAFT -> PARSED).
    - CHECK_BRIEF: ``check`` and ``competitors``; the person confirms (PARSED -> READY).
    - SHORTLIST: ``discovery``; ``publish: true`` publishes (-> PUBLISHED).
    """

    model_config = ConfigDict(extra="forbid")

    step: CampaignStep
    describe: CampaignDescribe | None = None
    read_brief: bool = False
    check: CampaignCheck | None = None
    discovery: DiscoveryWrite | None = None
    competitors: list[CompetitorPolicyWrite] | None = Field(default=None, max_length=30)
    publish: bool = False
