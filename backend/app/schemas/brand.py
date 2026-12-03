"""Brand profile API contract (brand setup D01 -> D04, brand home D05).

Mirrors frontend/src/services/Brands/types.ts; keep both in step.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.taxonomy.normalise import to_stored_id
from app.schemas.creator import ApiPlatform, SectionStatus, SocialAccountOut

GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")


class BrandProfileStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class BrandSetupStep(StrEnum):
    """Every screen of brand setup, in order. Campaigns are not part of setup."""

    CONNECT_ACCOUNTS = "CONNECT_ACCOUNTS"
    WHAT_WE_FOUND = "WHAT_WE_FOUND"
    COMPANY = "COMPANY"
    PRODUCTS = "PRODUCTS"
    COMPLETE = "COMPLETE"


class BrandSetupSection(StrEnum):
    CONNECT = "CONNECT"
    COMPANY = "COMPANY"
    PRODUCTS = "PRODUCTS"


class BrandProductStatusApi(StrEnum):
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


class DocumentIngestStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


BrandPrefillField = Literal["brand_name", "logo_uri", "description", "website_url", "country_code"]
RemainingItem = Literal["industry", "city", "contact", "billing", "products", "guidelines"]


# ---- Reads ------------------------------------------------------------------------


class BrandSectionCompletenessOut(BaseModel):
    section: BrandSetupSection
    status: SectionStatus
    weight: float


class BrandCompletenessOut(BaseModel):
    score: float
    publish_threshold: float
    sections: list[BrandSectionCompletenessOut]


class BrandProductOut(BaseModel):
    id: UUID
    name: str
    category: str | None
    description: str | None
    price_inr: float | None
    status: BrandProductStatusApi
    retired_at: datetime | None


class BrandDocumentOut(BaseModel):
    id: UUID
    filename: str
    document_type: str
    page_count: int | None
    ingest_status: DocumentIngestStatus
    sections: int | None
    error: str | None
    created_at: datetime


class BrandProfileOut(BaseModel):
    id: UUID
    user_id: UUID
    status: BrandProfileStatus
    setup_step: BrandSetupStep
    completed_steps: list[BrandSetupStep]
    completeness: BrandCompletenessOut

    brand_name: str
    industry: str | None
    # Market vertical: a taxonomy category id, or an older value (see GET /taxonomy legacy list).
    vertical: str | None = None
    website_url: str | None
    description: str | None
    logo_uri: str | None
    city: str | None
    country_code: str
    contact_name: str | None
    contact_email: str | None
    gstin: str | None
    default_payment_terms_days: int
    website_verified_at: datetime | None
    # Who wrote each pre-fillable field last: a platform or "BRAND".
    field_sources: dict[str, str]

    social_accounts: list[SocialAccountOut]
    products: list[BrandProductOut]
    documents: list[BrandDocumentOut]
    campaign_count: int

    is_discoverable: bool
    published_at: datetime | None
    updated_at: datetime


class FoundFieldOut(BaseModel):
    field: BrandPrefillField
    value: str | None
    # The account the value came from; None when nothing could be read.
    source: ApiPlatform | None
    # The brand had already typed this field, so the account didn't overwrite it.
    kept_yours: bool


class BrandFoundOut(BaseModel):
    fields: list[FoundFieldOut]
    remaining: list[RemainingItem]


# ---- Writes -----------------------------------------------------------------------


class BrandProfileFields(BaseModel):
    """brand_profiles columns a client may send. Unset fields are left alone."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    brand_name: str | None = Field(default=None, min_length=1, max_length=120)
    industry: str | None = Field(default=None, max_length=120)
    # brand_profiles.vertical is VARCHAR(32) with ck_brand_vertical: a category id only.
    vertical: str | None = Field(default=None, max_length=32)
    website_url: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=1500)
    logo_uri: str | None = Field(default=None, max_length=3_000_000)
    city: str | None = Field(default=None, max_length=120)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    contact_name: str | None = Field(default=None, max_length=160)
    contact_email: EmailStr | None = None
    gstin: str | None = Field(default=None, max_length=15)
    default_payment_terms_days: int | None = Field(default=None, ge=0, le=120)

    @field_validator("gstin")
    @classmethod
    def gstin_format(cls, value: str | None) -> str | None:
        if not value:
            return None
        value = value.upper()
        if not GSTIN_PATTERN.match(value):
            raise ValueError("Enter a valid 15-character GSTIN, e.g. 27ABCDE1234F1Z5.")
        return value

    @field_validator("country_code")
    @classmethod
    def upper_country(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @field_validator("vertical", mode="before")
    @classmethod
    def vertical_is_a_taxonomy_category(cls, value: object) -> object:
        """Stored as a taxonomy CATEGORY id: a subcategory becomes its parent category, an older
        word its new category; an ambiguous word (entertainment) is refused. Runs before the
        length check, so what is checked and stored is the category id (27 characters at most)."""
        if not isinstance(value, str):
            return value
        value = value.strip()
        if not value:
            return None
        if len(value) > 64:  # no taxonomy id is longer; the length check answers
            return value
        return to_stored_id(value, what="vertical", level="category")


PRODUCT_DESCRIPTION_MAX = 1000


class BrandProductWrite(BaseModel):
    """A product row on D04. New rows have no id; a retired one sends status RETIRED."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    id: UUID | None = None
    name: str = Field(min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=64)
    # What the product is, in the brand's words. It is part of the brand's and its campaigns'
    # search embeddings. Left out: the stored description is kept (older clients).
    description: str | None = Field(default=None, max_length=PRODUCT_DESCRIPTION_MAX)
    price_inr: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    status: BrandProductStatusApi = BrandProductStatusApi.ACTIVE


class ConnectionRef(BaseModel):
    connection_id: UUID


class BrandProfileWrite(BaseModel):
    """Body of POST /brands and PUT /brands/{brand_id}. Each step sends its own sections."""

    model_config = ConfigDict(extra="forbid")

    setup_step: BrandSetupStep
    # Autosave / "Save draft": write the fields without marking the step done.
    draft: bool = False
    profile: BrandProfileFields | None = None
    social_accounts: list[ConnectionRef] | None = Field(default=None, max_length=6)
    products: list[BrandProductWrite] | None = Field(default=None, max_length=50)
    publish: bool = False


class AddByHandleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    platform: ApiPlatform
    handle: str = Field(min_length=1, max_length=120)


# ---- D05 Brand home ------------------------------------------------------------


class PendingDecisionOut(BaseModel):
    id: str
    kind: Literal["APPLICATION", "DRAFT", "CAPTION", "BRIEF"]
    title: str
    detail: str
    campaign_id: UUID
    creator_name: str | None
    match: float | None


class BrandQuarterOut(BaseModel):
    spent_share: float | None
    spent_campaign: str | None
    median_cpm_inr: float | None
    completed_collaborations: int
    invitations_accepted: float | None
    best_views: int | None
    best_views_label: str | None


class BrandDashboardOut(BaseModel):
    pending: list[PendingDecisionOut]
    live_campaigns: int
    committed_spend_inr: float
    budget_inr: float
    creators_signed: int
    active_collaborations: int
    active_collaborations_detail: str | None
    quarter: BrandQuarterOut
    median_cpm_inr: float | None
