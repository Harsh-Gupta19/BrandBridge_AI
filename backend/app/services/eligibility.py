"""Deterministic hard filters, evaluated before any scoring (Build Manual, discovery stage 1).

Rules, in the order they run. The first FAIL ends the evaluation and becomes the creator's
exclusion row; a creator with no FAIL may still carry REVIEW_REQUIRED flags, which are stored
too (with ``confidence`` < 1) but do not remove them from the pool.

  R1 GEOGRAPHY     creator's country / state is in the campaign's geographies. Compared at
                   country and state level only: a city, in the brief or on the profile, counts
                   as its state. A profile we can't place is REVIEW_REQUIRED, never a FAIL.
  R2 PLATFORM      an active rate card on a required platform
  R3 CONTENT_TYPE  an active rate card for a required deliverable, compared through the
                   shared vocabulary (app/domain/vocab.py): INSTAGRAM_POST is met by a POST or
                   a CAROUSEL rate, YOUTUBE_LONG_FORM means YOUTUBE_VIDEO, YOUTUBE_SHORTS means
                   YOUTUBE_SHORT. A spelling difference is never a mismatch.
  R8 FOLLOWERS     follower floor policy (app/services/stretch_policy.py, follower_floor_v1):
                   the largest latest follower count on a campaign platform ≥ min_followers
                   passes; down to follower_floor(min) is REVIEW_REQUIRED, below that FAIL.
                   The floor is generous for small minimums and tight for large ones (never
                   under a fifth of the minimum); no upper bound. No count on any campaign
                   platform is REVIEW_REQUIRED, never a FAIL.
  R4 LANGUAGE      creator.languages ∩ requirements.languages ≠ ∅
  R5 BUDGET        budget stretch policy (app/services/stretch_policy.py, budget_stretch_v2):
                   the ask is the higher of the cheapest matching rate and the creator's own
                   minimum (min_rate_inr). An ask ≤ max_rate_inr passes; up to
                   stretch_limit(cap) is REVIEW_REQUIRED (negotiable), above that FAIL. The
                   stretch is large for small budgets and shrinks as the budget grows (at most
                   5 x the cap); no lower bound.
  R6 CREATOR_BLOCK creator not paused; brand not blocked; none of the campaign's sensitive
                   tags (vocab.sensitive_tags over title, product and brand industry, never
                   the brief: a beer under the vertical "food" is still Alcohol) and none of its
                   categories in the creator's excluded_categories
  R7 AVAILABILITY  physical attendance city (or willing to travel); no block over the dates
  R9 COMPETITOR    paid posts for a listed competitor within lookback_days
                   (verified paid + EXCLUDE → FAIL; anything else → REVIEW_REQUIRED, never FAIL)

R8 runs right after R3 (before R4): the order is R1, R2, R3, R8, R4, R5, R6, R7, R9.
REVIEW confidence for R5 and R8 is 1 - fit, floored at MIN_REVIEW_CONFIDENCE.

A requirement that is not set skips its rule: missing is the correct output, never a guess.
Eligibility reads only confirmed requirements (campaign_requirements.confirmed_at).

The rule functions take plain dataclasses and are pure, so they are unit-tested without a
database. ``EligibilityService`` loads the facts through the repositories, runs the rules and
writes ``eligibility_exclusions``. No model is involved anywhere here.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy.orm import Session

from app.domain import vocab
from app.models.brand_product import BrandProduct
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.competitor_registry import CompetitorRegistry
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import EligibilityStatus
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.social_repo import SocialRepository
from app.services import places
from app.services.stretch_policy import (
    # budget_fit, stretch_limit, follower_floor and the policy versions are re-exported:
    # callers import them from here.
    BUDGET_POLICY_VERSION,  # noqa: F401
    FOLLOWER_POLICY_VERSION,  # noqa: F401
    budget_fit,
    count,
    effective_ask,
    follower_fit,
    follower_floor,
    pct_over,
    pct_under,
    stretch_limit,
)

logger = logging.getLogger(__name__)

RULE_VERSION = "eligibility-v4"  # v4: R3 through FORMAT_EQUIV, R6 through sensitive tags

# Smallest confidence stored for a REVIEW flag, so a rate ₹1 over the cap is still a flag.
MIN_REVIEW_CONFIDENCE = 0.05

# Rate card rows are facts about what the creator sells; these are the only rate formats a
# campaign can budget against (a RANGE / STARTING_FROM rate still has a lowest amount).
AVAILABLE = "AVAILABLE"
SPONSORED = "SPONSORED"
PAID_ONLY = "PAID_ONLY"
ANY_MENTION = "ANY_MENTION"
EXCLUDE = "EXCLUDE"


class Rule(StrEnum):
    GEOGRAPHY = "GEOGRAPHY"
    PLATFORM = "PLATFORM"
    CONTENT_TYPE = "CONTENT_TYPE"
    FOLLOWERS = "FOLLOWERS"
    LANGUAGE = "LANGUAGE"
    BUDGET = "BUDGET"
    CREATOR_BLOCK = "CREATOR_BLOCK"
    AVAILABILITY = "AVAILABILITY"
    COMPETITOR = "COMPETITOR"


# ---- facts: plain data the rules read -----------------------------------------------------


@dataclass(frozen=True)
class RateFact:
    platform: str
    content_type: str
    rate_amount: Decimal
    currency: str = "INR"


@dataclass(frozen=True)
class AvailabilityFact:
    start_date: date
    end_date: date
    status: str


@dataclass(frozen=True)
class MentionFact:
    brand_entity: str
    published_at: datetime
    association: str  # SPONSORED / ORGANIC / UNKNOWN (creator_content_items.organic_or_sponsored)


@dataclass
class CreatorFacts:
    creator_id: UUID
    country_code: str | None = None
    city: str | None = None
    languages: list[str] = field(default_factory=list)
    travel_willingness: bool = False
    rates: list[RateFact] = field(default_factory=list)
    excluded_categories: list[str] = field(default_factory=list)
    excluded_brand_ids: list[str] = field(default_factory=list)
    min_rate_inr: Decimal | None = None
    is_paused: bool = False
    availability: list[AvailabilityFact] = field(default_factory=list)
    mentions: list[MentionFact] = field(default_factory=list)
    # platform -> follower count from the latest snapshot of each account (largest per platform)
    followers: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class CompetitorRule:
    label: str  # the competitor's brand name, for the detail text
    names: frozenset[str]  # normalised brand, aliases and handles
    association: str  # PAID_ONLY / ANY_MENTION
    lookback_days: int
    action: str  # EXCLUDE / FLAG


@dataclass
class CampaignFacts:
    campaign_id: UUID
    brand_id: UUID
    category: str | None = None
    geographies: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    content_types: list[str] = field(default_factory=list)
    max_rate_inr: Decimal | None = None
    min_followers: int | None = None
    physical_attendance: bool = False
    attendance_city: str | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    competitors: list[CompetitorRule] = field(default_factory=list)
    # The categories the brief asks for besides ``category`` (R6 checks both).
    preferred_categories: list[str] = field(default_factory=list)
    # vocab.sensitive_tags over the title, brief, product and brand industry (R6).
    sensitive_tags: frozenset[str] = frozenset()
    today: date = field(default_factory=lambda: datetime.now(UTC).date())


# ---- decisions ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Decision:
    rule: Rule
    status: EligibilityStatus  # FAIL or REVIEW_REQUIRED
    detail: str
    confidence: float = 1.0  # < 1 marks a REVIEW_REQUIRED flag in eligibility_exclusions


def _fail(rule: Rule, detail: str) -> Decision:
    return Decision(rule, EligibilityStatus.FAIL, detail[:240], 1.0)


def _review(rule: Rule, detail: str, confidence: float = 0.5) -> Decision:
    return Decision(rule, EligibilityStatus.REVIEW_REQUIRED, detail[:240], confidence)


@dataclass
class EligibilityResult:
    campaign_id: UUID
    rule_version: str
    decisions: dict[UUID, list[Decision]]  # every evaluated creator, [] means PASS

    def status_of(self, creator_id: UUID) -> EligibilityStatus:
        flags = self.decisions.get(creator_id, [])
        if any(d.status == EligibilityStatus.FAIL for d in flags):
            return EligibilityStatus.FAIL
        if flags:
            return EligibilityStatus.REVIEW_REQUIRED
        return EligibilityStatus.PASS

    @property
    def passing(self) -> set[UUID]:
        return {c for c in self.decisions if self.status_of(c) == EligibilityStatus.PASS}

    @property
    def review_required(self) -> set[UUID]:
        return {c for c in self.decisions if self.status_of(c) == EligibilityStatus.REVIEW_REQUIRED}

    @property
    def excluded(self) -> set[UUID]:
        return {c for c in self.decisions if self.status_of(c) == EligibilityStatus.FAIL}

    def counts_by_rule(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for flags in self.decisions.values():
            for d in flags:
                if d.status == EligibilityStatus.FAIL:
                    counts[d.rule.value] = counts.get(d.rule.value, 0) + 1
        return counts


# ---- helpers -------------------------------------------------------------------------------


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def normalise_brand(value: str | None) -> str:
    """'@Haldiram_Official' and 'haldiram official' compare equal."""
    text = _norm(value).lstrip("@")
    for ch in (".", "_", "-", " "):
        text = text.replace(ch, "")
    return text


def _money(value: Decimal) -> str:
    return f"{value:,.0f}"


def _dates(start: date, end: date) -> str:
    return f"{start.isoformat()} to {end.isoformat()}"


# ---- rules ----------------------------------------------------------------------------------


def rule_geography(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    """Country and state only; a city counts as its state ('Pune' = 'Mumbai' = 'IN-MH').

    FAIL only when we know the creator is in another country or another state. A profile we
    can't place (no location, or a city we can't put in a state) is a REVIEW, never a FAIL.
    """
    if not campaign.geographies:
        return None
    wanted = places.wanted_regions(campaign.geographies)
    if not wanted.countries and not wanted.states:
        return None  # nothing we can place: no rule rather than a guess
    label = ", ".join(campaign.geographies[:6])
    here = places.creator_place(creator.country_code, creator.city)
    city = places.city_label(creator.city)
    if here.country is None:
        what = f"Can't tell which state {city} is in" if city else "No location on the profile"
        return _review(Rule.GEOGRAPHY, f"{what}; campaign wants {label}")
    if here.country in wanted.countries or (here.state is not None and here.state in wanted.states):
        return None
    if here.state is None and here.country in wanted.state_countries:
        what = f"can't tell which state {city} is in" if city else "no state or city on the profile"
        return _review(Rule.GEOGRAPHY, f"In {here.country} but {what}; campaign wants {label}", 0.6)
    if here.state:
        where = f"{city} ({here.state})" if city else here.state
    else:
        where = here.country
    return _fail(Rule.GEOGRAPHY, f"{where} is not in {label}")


# Campaign content types come as plain types ('REEL') or as deliverables ('INSTAGRAM_REEL',
# or a creator format such as 'YOUTUBE_LONG_FORM'); rate cards store the platform and the
# type separately. The shared vocabulary maps every spelling to the rate-card pairs.
def _wanted_formats(
    campaign: CampaignFacts,
) -> tuple[frozenset[tuple[str, str]], frozenset[str]]:
    """(platform, type) pairs from deliverables, and plain types valid on any wanted platform."""
    return vocab.wanted_rate_pairs(campaign.content_types)


def matching_rates(creator: CreatorFacts, campaign: CampaignFacts) -> list[RateFact]:
    """Rates for the requested platforms/deliverables, shared by eligibility and scoring."""
    platforms = {p.upper() for p in campaign.platforms}
    pairs, plain = _wanted_formats(campaign)
    matching = []
    for r in creator.rates:
        platform, kind = r.platform.upper(), r.content_type.upper()
        on_platform = not platforms or platform in platforms
        if not pairs and not plain:
            ok = on_platform
        else:
            ok = (platform, kind) in pairs or (kind in plain and on_platform)
        if ok:
            matching.append(r)
    return matching


def rule_platform(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if not campaign.platforms:
        return None
    platforms = {p.upper() for p in campaign.platforms}
    if any(r.platform.upper() in platforms for r in creator.rates):
        return None
    return _fail(Rule.PLATFORM, f"No active rate card for {' / '.join(sorted(platforms))}")


def rule_content_type(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if not campaign.content_types:
        return None
    if matching_rates(creator, campaign):
        return None
    types = " / ".join(sorted(t.upper() for t in campaign.content_types))
    on = (
        f" on {' / '.join(sorted(p.upper() for p in campaign.platforms))}"
        if campaign.platforms
        else ""
    )
    return _fail(Rule.CONTENT_TYPE, f"No active rate for {types}{on}")


def rule_language(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if not campaign.languages:
        return None
    wanted = {_norm(lang) for lang in campaign.languages if lang}
    spoken = {_norm(lang) for lang in creator.languages if lang}
    if not spoken:
        return _review(
            Rule.LANGUAGE,
            f"No languages on the profile; campaign wants {', '.join(sorted(wanted))}",
        )
    if wanted & spoken:
        return None
    return _fail(
        Rule.LANGUAGE,
        f"Speaks {', '.join(sorted(spoken))}; campaign wants {', '.join(sorted(wanted))}",
    )


def rule_budget(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    """R5 under budget_stretch_v2. The ask is the higher of the cheapest matching rate and the
    creator's minimum. On or under the cap passes, up to stretch_limit(cap) is a REVIEW
    (negotiable) with confidence 1 - budget_fit(ask, cap), above it FAIL."""
    if campaign.max_rate_inr is None:
        return None
    cap = campaign.max_rate_inr
    cheapest = min((r.rate_amount for r in matching_rates(creator, campaign)), default=None)
    minimum = creator.min_rate_inr
    ask = effective_ask(cheapest, minimum)
    if ask is None or ask <= cap:
        return None  # no rate and no minimum: R2 / R3 already decided
    by_minimum = minimum is not None and (cheapest is None or minimum > cheapest)
    what = f"Asks at least ₹{_money(ask)}" if by_minimum else f"Asks ₹{_money(ask)} per post"
    asks = f"{what}; campaign pays up to ₹{_money(cap)}"
    if cap <= 0:
        return _fail(Rule.BUDGET, asks)  # the stretch policy needs a positive budget
    over = _percent_over(ask, cap)
    limit = stretch_limit(cap)
    if ask <= limit:
        confidence = max(MIN_REVIEW_CONFIDENCE, round(1 - budget_fit(ask, cap), 3))
        return _review(Rule.BUDGET, f"{asks} ({over}, negotiable)", confidence)
    return _fail(Rule.BUDGET, f"{asks} ({over}; stretch limit ₹{_money(limit)})")


def _percent_over(rate: Decimal, cap: Decimal) -> str:
    percent = pct_over(rate, cap)  # rounded half-up: 12.5% -> 13%
    return "under 1% over" if percent < 1 else f"{percent}% over"


def rule_followers(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    """R8 under follower_floor_v1, on the campaign's platforms only (the largest count wins).
    At or above the minimum passes, down to follower_floor(min) is a REVIEW with confidence
    1 - follower_fit, below it FAIL. No count is a REVIEW, never a FAIL."""
    minimum = campaign.min_followers
    if not minimum or minimum <= 0:
        return None
    wanted = {p.upper() for p in campaign.platforms}
    counts = {
        platform.upper(): n
        for platform, n in creator.followers.items()
        if n is not None and (not wanted or platform.upper() in wanted)
    }
    wants = f"campaign wants at least {count(minimum)}"
    if not counts:
        where = " / ".join(sorted(wanted)) if wanted else "any platform"
        return _review(Rule.FOLLOWERS, f"No follower count on {where}; {wants}")
    platform, n = max(counts.items(), key=lambda item: (item[1], item[0]))
    if n >= minimum:
        return None
    has = f"{count(n)} followers on {platform}; {wants}"
    under = f"{pct_under(n, minimum)}% under"
    floor = follower_floor(minimum)
    if n >= floor:
        fit = follower_fit(n, minimum) or 0.0
        confidence = max(MIN_REVIEW_CONFIDENCE, round(1 - fit, 3))
        return _review(Rule.FOLLOWERS, f"{has} ({under}, review)", confidence)
    return _fail(Rule.FOLLOWERS, f"{has} ({under}; floor {count(floor)})")


def rule_creator_block(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if creator.is_paused:
        return _fail(Rule.CREATOR_BLOCK, "Creator has paused new collaborations")
    if str(campaign.brand_id) in {str(b) for b in creator.excluded_brand_ids}:
        return _fail(Rule.CREATOR_BLOCK, "Creator has blocked this brand")
    # Sensitive tags: both sides normalised through the vocabulary, so a creator who typed
    # "alcohol" still excludes a campaign tagged "Alcohol".
    excluded_tags = {
        t for t in (vocab.normalise_sensitive(c) for c in creator.excluded_categories) if t
    }
    hit = sorted(campaign.sensitive_tags & excluded_tags)
    if hit:
        return _fail(Rule.CREATOR_BLOCK, f"Creator does not take {' / '.join(hit)} campaigns")
    # Plain categories: the brief's category and its preferred categories, compared as typed
    # and as normalised categories ("Health" vs "nutrition").
    excluded_words = {_norm(c) for c in creator.excluded_categories}
    excluded_words |= {
        c for c in (vocab.normalise_category(x) for x in creator.excluded_categories) if c
    }
    for raw in [campaign.category, *campaign.preferred_categories]:
        word = _norm(raw)
        if not word:
            continue
        if word in excluded_words or (vocab.normalise_category(raw) or "") in excluded_words:
            return _fail(Rule.CREATOR_BLOCK, f"Creator does not take {raw} campaigns")
    return None


def rule_availability(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if campaign.physical_attendance and campaign.attendance_city:
        same_city = places.city_name(creator.city) == places.city_name(campaign.attendance_city)
        if not same_city and not creator.travel_willingness:
            where = creator.city or "an unknown city"
            return _fail(
                Rule.AVAILABILITY,
                f"Must attend in {campaign.attendance_city}; creator is in {where} and does not travel",
            )
    if campaign.starts_on and campaign.ends_on:
        for block in creator.availability:
            if block.status.upper() == AVAILABLE:
                continue
            if block.start_date <= campaign.starts_on and block.end_date >= campaign.ends_on:
                return _fail(
                    Rule.AVAILABILITY,
                    f"Marked {block.status} {_dates(block.start_date, block.end_date)}, "
                    f"covering the campaign ({_dates(campaign.starts_on, campaign.ends_on)})",
                )
    return None


def rule_competitor(creator: CreatorFacts, campaign: CampaignFacts) -> list[Decision]:
    """May return one FAIL, or any number of REVIEW_REQUIRED flags (one per competitor)."""
    decisions: list[Decision] = []
    for rule in campaign.competitors:
        since = datetime.combine(
            campaign.today - timedelta(days=rule.lookback_days), datetime.min.time(), UTC
        )
        hits = [
            m
            for m in creator.mentions
            if normalise_brand(m.brand_entity) in rule.names and m.published_at >= since
        ]
        if not hits:
            continue
        paid = [m for m in hits if m.association == SPONSORED]
        unverified = [m for m in hits if m.association != SPONSORED]
        newest = max(m.published_at for m in hits).date().isoformat()
        if paid:
            detail = (
                f"{len(paid)} paid post(s) for {rule.label} in the last {rule.lookback_days} days "
                f"(newest {newest})"
            )
            if rule.action == EXCLUDE:
                return [_fail(Rule.COMPETITOR, detail)]
            decisions.append(_review(Rule.COMPETITOR, detail, 0.9))
        elif rule.association == ANY_MENTION or any(m.association == "UNKNOWN" for m in unverified):
            # Organic or unresolved mentions are never a verified paid association.
            decisions.append(
                _review(
                    Rule.COMPETITOR,
                    f"{len(unverified)} unpaid or unverified mention(s) of {rule.label} in the "
                    f"last {rule.lookback_days} days (newest {newest})",
                    0.4,
                )
            )
    return decisions


def evaluate(creator: CreatorFacts, campaign: CampaignFacts) -> list[Decision]:
    """All decisions for one pair: [] is a PASS, a FAIL stops the evaluation."""
    flags: list[Decision] = []
    for rule_fn in (
        rule_geography,
        rule_platform,
        rule_content_type,
        rule_followers,
        rule_language,
        rule_budget,
        rule_creator_block,
        rule_availability,
    ):
        decision = rule_fn(creator, campaign)
        if decision is None:
            continue
        if decision.status == EligibilityStatus.FAIL:
            return [decision]
        flags.append(decision)
    competitor = rule_competitor(creator, campaign)
    if any(d.status == EligibilityStatus.FAIL for d in competitor):
        return [d for d in competitor if d.status == EligibilityStatus.FAIL][:1]
    return flags + competitor


def evaluate_all(creators: Iterable[CreatorFacts], campaign: CampaignFacts) -> EligibilityResult:
    return EligibilityResult(
        campaign_id=campaign.campaign_id,
        rule_version=RULE_VERSION,
        decisions={c.creator_id: evaluate(c, campaign) for c in creators},
    )


# ---- service ------------------------------------------------------------------------------


class EligibilityError(Exception):
    """A campaign that cannot be filtered yet (shown to the user in plain language)."""


class EligibilityService:
    """Loads the facts, runs the rules, writes eligibility_exclusions. Owns the transaction."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._campaigns = CampaignRepository(db)
        self._creators = CreatorRepository(db)
        self._social = SocialRepository(db)
        self._matches = MatchRepository(db)
        self._brands = BrandRepository(db)

    def campaign_facts(self, campaign_id: UUID) -> CampaignFacts:
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise EligibilityError("Campaign not found.")
        requirements = self._campaigns.get_requirements(campaign_id)
        if requirements is None or requirements.confirmed_at is None:
            raise EligibilityError(
                "The brief hasn't been checked yet. Confirm the requirements before matching."
            )
        competitors = [
            competitor_rule(policy_association, lookback, action, entry)
            for policy_association, lookback, action, entry in (
                (p.association_type, p.lookback_days, p.action, e)
                for p, e in self._campaigns.list_competitor_policies(campaign_id)
            )
        ]
        product = self._campaigns.get_product(campaign.product_id) if campaign.product_id else None
        brand = self._brands.get(campaign.brand_profile_id)
        return campaign_facts_from(campaign, requirements, competitors, product, brand)

    def creator_facts(
        self,
        campaign: CampaignFacts,
        creator_ids: Sequence[UUID] | None = None,
        *,
        creator_id: UUID | None = None,
    ) -> list[CreatorFacts]:
        """Facts for every discoverable creator, or for ``creator_ids`` (Direction B runs the
        same rules for one creator against many campaigns), or for one discoverable
        ``creator_id`` (the opportunities feed)."""
        if creator_id is not None:
            profile = self._creators.get(creator_id)
            profiles = [profile] if profile is not None and profile.is_discoverable else []
        elif creator_ids is None:
            profiles = self._creators.list_discoverable()
        else:
            profiles = self._creators.list_profiles(creator_ids)
        ids = [p.id for p in profiles]
        preferences = self._creators.preferences_for(ids)
        rates = self._creators.active_rates_for(ids)
        availability = self._creators.availability_for(ids)
        mentions: dict[UUID, list] = {}
        if campaign.competitors:
            longest = max(r.lookback_days for r in campaign.competitors)
            since = datetime.combine(
                campaign.today - timedelta(days=longest), datetime.min.time(), UTC
            )
            mentions = self._social.brand_mentions(ids, since)
        followers: dict[UUID, dict[str, int]] = {}
        if campaign.min_followers:
            followers = self._social.creator_followers(ids)
        facts: list[CreatorFacts] = []
        for profile in profiles:
            prefs = preferences.get(profile.id)
            facts.append(
                CreatorFacts(
                    creator_id=profile.id,
                    country_code=profile.country_code,
                    city=profile.city,
                    languages=list(profile.languages or []),
                    travel_willingness=bool(profile.travel_willingness),
                    rates=[
                        RateFact(str(r.platform), str(r.content_type), Decimal(r.rate_amount),
                                 r.currency)
                        for r in rates.get(profile.id, [])
                    ],
                    excluded_categories=list(prefs.excluded_categories or []) if prefs else [],
                    excluded_brand_ids=[str(b) for b in (prefs.excluded_brand_ids or [])]
                    if prefs
                    else [],
                    min_rate_inr=Decimal(prefs.min_rate_inr)
                    if prefs and prefs.min_rate_inr is not None
                    else None,
                    is_paused=bool(prefs.is_paused) if prefs else False,
                    availability=[
                        AvailabilityFact(a.start_date, a.end_date, str(a.status))
                        for a in availability.get(profile.id, [])
                    ],
                    mentions=[
                        MentionFact(
                            m.brand_entity or "",
                            _aware(m.published_at),
                            str(m.organic_or_sponsored or "UNKNOWN").upper(),
                        )
                        for m in mentions.get(profile.id, [])
                        if m.published_at is not None
                    ],
                    followers=followers.get(profile.id, {}),
                )
            )
        return facts

    def campaign_facts_many(self, campaigns: Sequence[Campaign]) -> dict[UUID, CampaignFacts]:
        """Same confirmed facts as campaign_facts, with two queries for the whole feed."""
        ids = [campaign.id for campaign in campaigns]
        requirements = self._campaigns.requirements_for(ids)
        policies = self._campaigns.competitor_policies_for(ids)
        result = {}
        for campaign in campaigns:
            requirement = requirements.get(campaign.id)
            if requirement is None or requirement.confirmed_at is None:
                raise EligibilityError(
                    "The brief hasn't been checked yet. Confirm the requirements before matching."
                )
            competitors = [competitor_rule(p.association_type, p.lookback_days, p.action, entry)
                           for p, entry in policies.get(campaign.id, [])]
            result[campaign.id] = campaign_facts_from(campaign, requirement, competitors)
        return result

    def creator_facts_for_campaigns(
        self, campaigns: Sequence[CampaignFacts], *, creator_id: UUID,
    ) -> list[CreatorFacts]:
        """Load shared profile facts once, including the widest competitor evidence window.

        Each campaign still evaluates its own follower floor, competitors and lookback dates.
        The aggregate only controls which evidence is fetched, not any eligibility rule.
        """
        if not campaigns:
            return []
        evidence_scope = replace(
            campaigns[0],
            competitors=[rule for campaign in campaigns for rule in campaign.competitors],
            min_followers=max(campaign.min_followers or 0 for campaign in campaigns),
            today=min(campaign.today for campaign in campaigns),
        )
        return self.creator_facts(evidence_scope, creator_id=creator_id)

    def run_for_campaign(self, campaign_id: UUID, *, persist: bool = True) -> EligibilityResult:
        """Evaluate every discoverable creator against the campaign; replace its exclusion rows."""
        campaign = self.campaign_facts(campaign_id)
        unresolved = places.wanted_regions(campaign.geographies).unresolved
        if unresolved:
            logger.warning(
                "eligibility %s: R1 can't place %s; compared on the rest",
                campaign_id,
                ", ".join(unresolved),
            )
        result = evaluate_all(self.creator_facts(campaign), campaign)
        if persist:
            self._matches.replace_exclusions(campaign_id, list(exclusion_rows(result)))
            self._db.commit()
        logger.info(
            "eligibility %s: %d pass, %d review, %d excluded %s",
            campaign_id,
            len(result.passing),
            len(result.review_required),
            len(result.excluded),
            result.counts_by_rule(),
        )
        return result


def competitor_rule(
    association: str, lookback_days: int, action: str, entry: CompetitorRegistry
) -> CompetitorRule:
    names = {normalise_brand(entry.brand), normalise_brand(entry.parent_entity)}
    names.update(normalise_brand(a) for a in (entry.aliases or []))
    names.update(normalise_brand(h) for h in (entry.handles or []))
    names.discard("")
    return CompetitorRule(
        label=entry.brand,
        names=frozenset(names),
        association=str(association or PAID_ONLY).upper(),
        lookback_days=int(lookback_days or 180),
        action=str(action or "FLAG").upper(),
    )


def campaign_facts_from(
    campaign: Campaign,
    requirements: CampaignRequirement,
    competitors: Sequence[CompetitorRule] = (),
    product: BrandProduct | None = None,
    brand: BrandProfile | None = None,
) -> CampaignFacts:
    """``product`` and ``brand`` only feed the sensitive tags; the rules never read them."""
    # Title, product and brand only: the brief carries the brand's own restrictions
    # ("no alcohol"), which must not tag the campaign (see vocab.sensitive_tags).
    tags = vocab.sensitive_tags(
        campaign.title,
        requirements.category,
        product.name if product else None,
        product.category if product else None,
        product.description if product else None,
        brand.industry if brand else None,
    )
    return CampaignFacts(
        campaign_id=campaign.id,
        brand_id=campaign.brand_profile_id,
        category=requirements.category,
        geographies=[g for g in (requirements.geographies or []) if g],
        languages=[lang for lang in (requirements.languages or []) if lang],
        platforms=[p for p in (requirements.platforms or []) if p],
        content_types=[t for t in (requirements.content_types or []) if t],
        max_rate_inr=Decimal(requirements.max_rate_inr)
        if requirements.max_rate_inr is not None
        else None,
        min_followers=requirements.min_followers,
        physical_attendance=bool(requirements.physical_attendance),
        attendance_city=requirements.attendance_city,
        starts_on=campaign.starts_on,
        ends_on=campaign.ends_on,
        competitors=list(competitors),
        preferred_categories=[c for c in (requirements.preferred_categories or []) if c],
        sensitive_tags=frozenset(tags),
    )


def exclusion_rows(result: EligibilityResult) -> Iterable[EligibilityExclusion]:
    """One row per FAIL, plus one per REVIEW_REQUIRED flag (confidence < 1)."""
    for creator_id, flags in result.decisions.items():
        for d in flags:
            yield EligibilityExclusion(
                campaign_id=result.campaign_id,
                creator_id=creator_id,
                rule_code=d.rule.value,
                rule_version=result.rule_version,
                detail=d.detail,
                confidence=Decimal(str(round(d.confidence, 3))),
            )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
