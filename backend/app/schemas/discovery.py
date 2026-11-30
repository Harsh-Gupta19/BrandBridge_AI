"""Discover (E01-E05), match detail (E02 / B12), Opportunities (B11) and the public brand page:
Pydantic only (Matching v3.1, Phase 7)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.search import OpportunityResponse

StatusFilter = Literal["eligible", "review", "all"]


class Staleness(BaseModel):
    stale: bool
    reasons: list[str] = []  # requirements | creator_profile | ... | config
    computed_at: datetime | None = None


class ReviewReason(BaseModel):
    rule: str
    detail: str | None = None


class GateBadge(BaseModel):
    state: str  # PASS | BELOW
    badge: str | None = None  # "Unlikely to accept" below the gate (Discover)


class PriceSummary(BaseModel):
    band: str | None = None
    ask: float | None = None
    budget: float | None = None  # the campaign's budget per creator
    limit: float | None = None  # the suggested stretch limit
    overrun_inr: float | None = None
    overrun_pct: float | None = None


class CreatorSnapshot(BaseModel):
    """Public facts for the E01 evidence line: where, which languages and platforms, and the
    numbers of the best account on the campaign's platforms, with the date they were read."""

    city: str | None = None
    languages: list[str] = []
    platforms: list[str] = []
    followers: int | None = None
    engagement_rate: float | None = None  # 0-1
    as_of: datetime | None = None


class RecommendationRow(BaseModel):
    campaign_id: UUID
    creator_id: UUID
    creator_name: str | None = None
    rank: int | None = None  # the pair's rank in the full run (stored for reference)
    position: int | None = None  # 1, 2, 3... among the listed creators of this filter
    status: Literal["eligible", "review"]
    brand_side_score: float
    creator_side_score: float
    reciprocal_score: float
    gate: GateBadge
    price: PriceSummary
    coverage: dict[str, float] = {}
    reason: str  # one short line
    review_reasons: list[ReviewReason] = []  # why a REVIEW pair is flagged
    info: list[dict[str, Any]] = []  # information only, never a flag
    verified: bool = False  # an OAuth-connected account is behind the numbers (badge only)
    creator: CreatorSnapshot | None = None


class CampaignSummary(BaseModel):
    """The campaign a list belongs to (breadcrumb, header, bundle and budget lines)."""

    id: UUID
    title: str
    status: str
    deliverables: list[dict[str, Any]] = []
    budget_min: float | None = None
    budget_max: float | None = None
    confirmed_at: datetime | None = None


class RecommendationPage(BaseModel):
    campaign_id: UUID
    status: StatusFilter
    price_band: str | None = None
    platform: str | None = None
    total: int  # rows of this filter, over the full set
    totals: dict[str, int]  # eligible / review / excluded, over the full set
    listed: dict[str, int] = {}  # eligible / review rows stored for the list (0020: review = 0)
    limit: int
    offset: int
    items: list[RecommendationRow]
    staleness: Staleness
    run_id: str | None = None
    campaign: CampaignSummary | None = None


class GenerateCounts(BaseModel):
    candidates: int
    eligible: int
    review: int
    excluded: int
    excluded_by_rule: dict[str, int]  # FAIL rows per rule
    review_by_rule: dict[str, int]
    written: dict[str, int]  # scores / evidence / exclusions (what was, or would be, written)


class GenerateResult(BaseModel):
    campaign_id: UUID
    run_id: str
    dry_run: bool = False
    counts: GenerateCounts
    versions: dict[str, Any]
    first_page: RecommendationPage | None = None


class ExclusionRow(BaseModel):
    creator_id: UUID
    creator_name: str | None = None
    rule: str
    outcome: Literal["FAIL", "REVIEW"]
    detail: str | None = None


class RecoverySuggestion(BaseModel):
    rule: str
    change: str  # "allow budget stretch to ₹50,000"
    recovered_in_top: int  # how many would reach the top N
    top_n: int = 20
    creators_excluded_only_by_rule: int


class SuggestionsOut(BaseModel):
    campaign_id: UUID
    suggestions: list[RecoverySuggestion] = []


class ExclusionPage(BaseModel):
    campaign_id: UUID
    counts: dict[str, dict[str, int]]  # rule -> FAIL / REVIEW
    total: int
    limit: int
    offset: int
    items: list[ExclusionRow]
    suggestion: RecoverySuggestion | None = None
    suggestions: list[RecoverySuggestion] = []


class EvidenceOut(BaseModel):
    id: UUID
    kind: str
    label: str
    value_text: str | None = None
    value_numeric: float | None = None
    source: str | None = None  # oauth | public | creator
    source_table: str | None = None
    source_id: UUID | None = None


class Neighbour(BaseModel):
    rank: int | None
    campaign_id: UUID
    creator_id: UUID
    reciprocal_score: float | None
    deltas: dict[str, float]  # this pair's feature value minus the neighbour's


class PriceLine(BaseModel):
    content_type: str
    count: int
    rate: float | None = None  # None: the creator has no active rate for it
    total: float | None = None


class PriceAdjustment(BaseModel):
    """A line that takes the itemised deliverables to the creator's card total, so the table adds
    up: her bundle's saving (negative) or the top-up to her minimum (positive)."""

    kind: Literal["BUNDLE", "MINIMUM"]
    label: str | None = None  # the bundle's name
    amount: float
    # The bundle also prices deliverables that have no rate of their own (shown "in the bundle").
    covers_lines: bool = False


class MatchTerms(BaseModel):
    """The campaign's confirmed terms, for B12 (the creator's view) and E02."""

    campaign_title: str
    brand_id: UUID
    brand_name: str | None = None
    collaboration_model: str | None = None
    deliverables: list[dict[str, Any]] = []
    content_types: list[str] = []
    starts_on: date | None = None
    ends_on: date | None = None
    payment_terms_days: int | None = None  # the brand's default
    # B16 exists only for a PUBLISHED, discoverable brand; otherwise B12 shows the name, unlinked.
    brand_page_published: bool = False
    brief: str | None = None  # the brief, word for word (B12)
    brand_city: str | None = None
    languages: list[str] = []
    rules: list[str] = []  # the brand's content rules, which become agreement clauses
    budget_per_creator: float | None = None
    price_lines: list[PriceLine] = []  # the deliverables priced from the creator's own rates
    # Her card for them: the lines plus price_adjustments (a cheaper bundle, her minimum); the
    # same total as C01 / C02 / E05 and the ask in components.price. None: price unknown.
    card_total: float | None = None
    price_adjustments: list[PriceAdjustment] = []


class MatchDetail(BaseModel):
    view: Literal["brand", "creator"]
    campaign_id: UUID
    creator_id: UUID
    direction: str
    rank: int | None
    status: Literal["eligible", "review"]
    brand_side_score: float | None = None
    creator_side_score: float
    reciprocal_score: float
    components: dict[str, Any]  # as built by the pair engine (content.used / reason / intent ...)
    evidence: list[EvidenceOut]
    review_reasons: list[ReviewReason] = []
    content: dict[str, Any] | Literal["not_used_yet"]
    neighbours: list[Neighbour] = []
    verified: bool = False
    computed_at: datetime | None = None
    creator_name: str | None = None
    terms: MatchTerms | None = None
    # The match_scores row shown; "Why this match?" is cached per row (Build Manual F9).
    match_score_id: UUID | None = None


class ShortlistCheckIn(BaseModel):
    creator_ids: list[UUID] = Field(min_length=1, max_length=200)


class ShortlistCheckOut(BaseModel):
    campaign_id: UUID
    band: str
    total_ask: float | None = None
    budget: float | None = None
    limit: float | None = None
    overrun_inr: float | None = None
    overrun_pct: float | None = None
    strict: bool = False
    unknown_creator_ids: list[UUID] = []  # no stored ask: the total is unknown
    note: str = "Suggested stretch: a recommendation allowance, not permission to spend."


class OpportunitiesV2(OpportunityResponse):
    """The earlier response (fields the current page reads) plus the Matching v3.1 sections."""

    recommended: list[dict[str, Any]] = []
    worth_a_look: list[dict[str, Any]] = []
    not_shown: dict[str, int] = {}  # campaigns left out, by rule
    staleness: Staleness | None = None
    run_id: str | None = None


class RefreshResult(BaseModel):
    creator_id: UUID
    run_id: str
    campaigns: int
    scored: int
    excluded: int
    written: dict[str, int]


class CreatorBrandView(BaseModel):
    """E04: a creator as the campaign's brand sees them. Public facts only: never the minimum
    rate, blocked brands or contact details."""

    creator_id: UUID
    campaign_id: UUID
    campaign_title: str
    display_name: str
    headline: str | None = None
    city: str | None = None
    languages: list[str] = []
    categories: list[str] = []  # display names
    content_topics: list[str] = []
    content_formats: list[str] = []
    verified: bool = False
    accounts: list[dict[str, Any]] = []  # platform, handle, verified, followers, views, ...
    rates: list[dict[str, Any]] = []  # platform, content_type, label, amount, negotiable
    deliverables: list[dict[str, Any]] = []
    price: PriceSummary
    starts_on: date | None = None
    ends_on: date | None = None
    blocked: list[dict[str, Any]] = []  # busy / away ranges inside the campaign window
    max_campaigns_month: int | None = None
    responds_within_hours: int | None = None
    content_restrictions: list[str] = []
    values_statement: str | None = None
    recent_posts: list[dict[str, Any]] = []
    rank: int | None = None
    status: Literal["eligible", "review"] | None = None
    reciprocal_score: float | None = None
    review_reasons: list[ReviewReason] = []
    excluded_by: list[str] = []  # rule codes, when the rules left the creator out


class BrandCampaign(BaseModel):
    """One open campaign on B16, with the signed-in creator's match when there is one."""

    id: UUID
    title: str
    product: str | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    deliverables: list[dict[str, Any]] = []
    budget_per_creator: float | None = None
    your_match: float | None = None  # Sr of the creator's stored pair
    not_eligible: list[str] = []  # rule codes that left the creator out


class BrandPublic(BaseModel):
    id: UUID
    brand_name: str
    industry: str | None = None
    vertical: str | None = None
    vertical_name: str | None = None
    description: str | None = None
    website_url: str | None = None
    logo_uri: str | None = None
    city: str | None = None
    country_code: str
    live_campaigns: int = 0
    open_campaigns: list[BrandCampaign] = []
    viewer_creator_id: UUID | None = None  # the signed-in creator's profile (links to B12)
    products: list[dict[str, Any]] = []  # active products: name, price_inr
    accounts: list[dict[str, Any]] = []  # platform, handle, verified (signed in), followers
