"""Deterministic hard filters, evaluated before any scoring (Build Manual, discovery stage 1).

Rules, in the order they run. The first FAIL ends the evaluation and becomes the creator's
exclusion row; a creator with no FAIL may still carry REVIEW_REQUIRED flags, which are stored
too (with ``confidence`` < 1) but do not remove them from the pool.

  R1 GEOGRAPHY     creator.country_code / city is in the campaign's geographies
  R2 PLATFORM      an active rate card on a required platform
  R3 CONTENT_TYPE  an active rate card for a required content type (on a required platform)
  R4 LANGUAGE      creator.languages ∩ requirements.languages ≠ ∅
  R5 BUDGET        cheapest matching rate ≤ max_rate_inr, and the creator's floor too
  R6 CREATOR_BLOCK campaign category / brand not blocked by the creator; creator not paused
  R7 AVAILABILITY  physical attendance city (or willing to travel); no block over the dates
  R8 FOLLOWERS     newest follower count on a required platform ≥ min_followers
  R9 COMPETITOR    paid posts for a listed competitor within lookback_days
                   (verified paid + EXCLUDE → FAIL; anything else → REVIEW_REQUIRED, never FAIL)

A requirement that is not set skips its rule: missing is the correct output, never a guess.
Eligibility reads only confirmed requirements (campaign_requirements.confirmed_at).

The rule functions take plain dataclasses and are pure, so they are unit-tested without a
database. ``EligibilityService`` loads the facts through the repositories, runs the rules and
writes ``eligibility_exclusions``. No model is involved anywhere here.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.competitor_registry import CompetitorRegistry
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import EligibilityStatus
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.social_repo import SocialRepository
from app.services import places

logger = logging.getLogger(__name__)

RULE_VERSION = "eligibility-v1"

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
    LANGUAGE = "LANGUAGE"
    BUDGET = "BUDGET"
    CREATOR_BLOCK = "CREATOR_BLOCK"
    AVAILABILITY = "AVAILABILITY"
    FOLLOWERS = "FOLLOWERS"
    COMPETITOR = "COMPETITOR"


# ---- facts: plain data the rules read -----------------------------------------------------


@dataclass(frozen=True)
class RateFact:
    platform: str
    content_type: str
    rate_amount: Decimal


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
    followers_by_platform: dict[str, int] = field(default_factory=dict)
    mentions: list[MentionFact] = field(default_factory=list)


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
    """Codes and names both count ('IN-MH' = 'Maharashtra'); FAIL only when we know it's elsewhere."""
    if not campaign.geographies:
        return None
    wanted_places = [places.resolve(g) for g in campaign.geographies]
    countries = {p.code for p in wanted_places if p.kind == "COUNTRY"}
    states = {p.code for p in wanted_places if p.kind == "STATE"}
    cities = {p.code for p in wanted_places if p.kind == "CITY"}
    narrow_countries = {p.country for p in wanted_places if p.kind != "COUNTRY" and p.country}
    here = places.creator_place(creator.country_code, creator.city)
    wanted = ", ".join(campaign.geographies[:6])
    if not here.country and not here.city:
        return _review(Rule.GEOGRAPHY, f"No location on the profile; campaign wants {wanted}")
    if here.country in countries or here.city in cities or here.state in states:
        return None
    if states or cities:
        same_country = here.country is None or here.country in narrow_countries
        # The right country, but no city, or a city we can't place in a state.
        unknown_state = not here.city or (bool(states) and here.state is None)
        if same_country and unknown_state:
            return _review(
                Rule.GEOGRAPHY,
                f"In {here.country or 'an unknown country'} but can't tell the state of "
                f"{places.city_label(creator.city) or 'an unknown city'}; campaign wants {wanted}",
                0.6,
            )
    city = places.city_label(creator.city)
    where = f"{city}, {here.country}" if city and here.country else city or here.country
    return _fail(Rule.GEOGRAPHY, f"{where} is not in {wanted}")


# Campaign content types come as plain types ('REEL') or as deliverables ('INSTAGRAM_REEL');
# rate cards store the platform and the type separately.
_DELIVERABLE_PLATFORMS = ("INSTAGRAM", "YOUTUBE", "BLUESKY")


def _wanted_formats(campaign: CampaignFacts) -> tuple[set[tuple[str, str]], set[str]]:
    """(platform, type) pairs from deliverables, and plain types valid on any wanted platform."""
    pairs: set[tuple[str, str]] = set()
    plain: set[str] = set()
    for value in campaign.content_types:
        head, sep, tail = value.upper().partition("_")
        if sep and head in _DELIVERABLE_PLATFORMS:
            pairs.add((head, tail))
        else:
            plain.add(value.upper())
    return pairs, plain


def _matching_rates(creator: CreatorFacts, campaign: CampaignFacts) -> list[RateFact]:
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
    if _matching_rates(creator, campaign):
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
    if campaign.max_rate_inr is None:
        return None
    cap = campaign.max_rate_inr
    if creator.min_rate_inr is not None and creator.min_rate_inr > cap:
        return _fail(
            Rule.BUDGET,
            f"Asks at least ₹{_money(creator.min_rate_inr)} per post; campaign pays up to ₹{_money(cap)}",
        )
    matching = _matching_rates(creator, campaign)
    if not matching:
        return None  # R2 / R3 already decided what happens without a matching rate
    cheapest = min(r.rate_amount for r in matching)
    if cheapest > cap:
        return _fail(Rule.BUDGET, f"{_money(cheapest)} > {_money(cap)}")
    return None


def rule_creator_block(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if creator.is_paused:
        return _fail(Rule.CREATOR_BLOCK, "Creator has paused new collaborations")
    if str(campaign.brand_id) in {str(b) for b in creator.excluded_brand_ids}:
        return _fail(Rule.CREATOR_BLOCK, "Creator has blocked this brand")
    category = _norm(campaign.category)
    if category and category in {_norm(c) for c in creator.excluded_categories}:
        return _fail(Rule.CREATOR_BLOCK, f"Creator does not take {campaign.category} campaigns")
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


def rule_followers(creator: CreatorFacts, campaign: CampaignFacts) -> Decision | None:
    if not campaign.min_followers:
        return None
    platforms = {p.upper() for p in campaign.platforms} or set(creator.followers_by_platform)
    counts = [n for p, n in creator.followers_by_platform.items() if p.upper() in platforms]
    if not counts:
        return _review(
            Rule.FOLLOWERS,
            f"No follower count for {' / '.join(sorted(platforms)) or 'any platform'}; "
            f"campaign wants {campaign.min_followers:,}",
        )
    best = max(counts)
    if best < campaign.min_followers:
        return _fail(Rule.FOLLOWERS, f"{best:,} < {campaign.min_followers:,}")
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
        rule_language,
        rule_budget,
        rule_creator_block,
        rule_availability,
        rule_followers,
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
        return campaign_facts_from(campaign, requirements, competitors)

    def creator_facts(self, campaign: CampaignFacts) -> list[CreatorFacts]:
        profiles = self._creators.list_discoverable()
        ids = [p.id for p in profiles]
        preferences = self._creators.preferences_for(ids)
        rates = self._creators.active_rates_for(ids)
        availability = self._creators.availability_for(ids)
        followers = self._social.latest_followers_by_platform(ids)
        mentions: dict[UUID, list] = {}
        if campaign.competitors:
            longest = max(r.lookback_days for r in campaign.competitors)
            since = datetime.combine(
                campaign.today - timedelta(days=longest), datetime.min.time(), UTC
            )
            mentions = self._social.brand_mentions(ids, since)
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
                        RateFact(str(r.platform), str(r.content_type), Decimal(r.rate_amount))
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
                    followers_by_platform=followers.get(profile.id, {}),
                    mentions=[
                        MentionFact(
                            m.brand_entity or "",
                            _aware(m.published_at),
                            str(m.organic_or_sponsored or "UNKNOWN").upper(),
                        )
                        for m in mentions.get(profile.id, [])
                        if m.published_at is not None
                    ],
                )
            )
        return facts

    def run_for_campaign(self, campaign_id: UUID, *, persist: bool = True) -> EligibilityResult:
        """Evaluate every discoverable creator against the campaign; replace its exclusion rows."""
        campaign = self.campaign_facts(campaign_id)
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
) -> CampaignFacts:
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
