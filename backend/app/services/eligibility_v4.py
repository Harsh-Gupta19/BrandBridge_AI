"""eligibility-v4: every rule runs and answers PASS, REVIEW, FAIL or SKIPPED with a reason.

Driven by app/core/matching/config/eligibility-v4.yaml (design §4). What changes from
eligibility-v3 (app/services/eligibility.py, still used by the label cards and the current
Opportunities feed):

- all 13 rules are evaluated for every pair; nothing stops at the first FAIL;
- the pair status comes from all outcomes: EXCLUDED if a hard rule FAILs, REVIEW if any rule says
  REVIEW, ELIGIBLE otherwise. A REVIEW pair stays in the pool and is scored; only FAIL removes it;
- R2, R3, R5, R6, R8 and R9 follow the v4 definitions, R10-R13 are new, there is no audience rule;
- each outcome carries a threshold snapshot and the rows the facts came from.

The shared policies are not copied: the budget stretch and the follower floor
(stretch_policy.py), the package price and price bands (budget_policy.py), places (places.py),
taxonomy ids (core/taxonomy) and current content types (core/content_types.py).

The rule functions are pure: ``(PairFacts, RuleConfig) -> RuleOutcome``. ``EligibilityV4Service``
loads the facts with a fixed number of queries and writes eligibility_exclusions (FAIL and REVIEW
rows, with ``outcome``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.content_types import (
    current_content_type,
    current_content_types,
    current_objective,
    rate_card_key,
)
from app.core.matching.config import EligibilityConfig, RuleConfig, load_matching_config
from app.core.taxonomy import brief_words
from app.core.taxonomy.normalise import TaxonomyRef, display_name, normalise_category
from app.ml.content.human_edits import effective_summary
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.enums import EligibilityStatus
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.services import places
from app.services.budget_policy import (
    BudgetInputError,
    Deliverable,
    PriceBand,
    classify_price,
    package_price,
)
from app.services.eligibility import MIN_REVIEW_CONFIDENCE, normalise_brand
from app.services.stretch_policy import (
    BUDGET_POLICY_VERSION,
    FOLLOWER_POLICY_VERSION,
    count,
    follower_fit,
    follower_floor,
    pct_under,
)

logger = logging.getLogger(__name__)

RULE_VERSION = "eligibility-v4"
DETAIL_MAX = 240  # eligibility_exclusions.detail

AVAILABLE = "AVAILABLE"
SPONSORED = "SPONSORED"
PAID_ONLY = "PAID_ONLY"
EXCLUDE = "EXCLUDE"
PLATFORMS = ("INSTAGRAM", "YOUTUBE", "BLUESKY")


class Outcome(StrEnum):
    PASS = "PASS"
    REVIEW = "REVIEW"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"  # the campaign did not set this requirement


class PairStatus(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    REVIEW = "REVIEW"
    EXCLUDED = "EXCLUDED"


# What match_scores.eligibility_status stores for each pair status.
STORED_STATUS = {
    PairStatus.ELIGIBLE: EligibilityStatus.PASS,
    PairStatus.REVIEW: EligibilityStatus.REVIEW_REQUIRED,
    PairStatus.EXCLUDED: EligibilityStatus.FAIL,
}


@dataclass(frozen=True)
class Evidence:
    """One stored row a rule read. ``source`` is how the row is known: oauth | public for an
    account (a badge only), creator for something she entered, brand for a campaign term."""

    kind: str  # PRICE | REACH | ACCOUNT | PREFERENCE | COMPETITOR | EXCLUSIVITY | AVAILABILITY
    label: str
    source_table: str | None = None
    source_id: UUID | None = None
    value_text: str | None = None
    value_numeric: Decimal | None = None
    source: str | None = None


@dataclass(frozen=True)
class RuleOutcome:
    code: str
    outcome: Outcome
    reason: str
    threshold_snapshot: str = ""  # the numbers the outcome was decided on
    confidence: float = 1.0
    evidence: tuple[Evidence, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "threshold_snapshot", self.threshold_snapshot[:DETAIL_MAX])

    @property
    def detail(self) -> str:
        """What eligibility_exclusions.detail holds: the reason with its threshold snapshot."""
        text = f"{self.reason}: {self.threshold_snapshot}" if self.threshold_snapshot else self.reason
        return text[:DETAIL_MAX]


# ---- facts: plain data the rules read -----------------------------------------------------


@dataclass(frozen=True)
class Rate:
    platform: str
    content_type: str
    amount: Decimal
    currency: str = "INR"
    id: UUID | None = None


@dataclass(frozen=True)
class Bundle:
    items: tuple[tuple[tuple[str, str], int], ...]  # (((platform, content_type), quantity), ...)
    price: Decimal
    id: UUID | None = None


@dataclass(frozen=True)
class Account:
    platform: str
    followers: int | None = None
    verified: bool = False  # OAuth and still syncing: evidence and a badge, never a rule
    id: UUID | None = None
    snapshot_id: UUID | None = None
    engagement_rate: float | None = None  # from the same snapshot; read by scoring only

    @property
    def source(self) -> str:
        return "oauth" if self.verified else "public"


@dataclass(frozen=True)
class Block:
    start_date: date
    end_date: date
    status: str
    id: UUID | None = None


@dataclass(frozen=True)
class Post:
    published_at: datetime
    brand_entity: str | None = None
    caption: str | None = None
    association: str = "UNKNOWN"  # SPONSORED | ORGANIC | UNKNOWN
    confidence: float | None = None  # detection confidence of the association
    paid_flag: bool | None = None  # the platform's paid-partnership tag, when it gives one
    id: UUID | None = None


@dataclass(frozen=True)
class Deal:
    """An earlier collaboration of hers, with that campaign's exclusivity terms."""

    brand_id: UUID
    status: str
    starts_on: date | None = None
    ends_on: date | None = None
    category: str | None = None
    exclusivity_days: int | None = None
    exclusivity_scope: str | None = None
    brand_name: str | None = None
    campaign_id: UUID | None = None
    id: UUID | None = None


@dataclass(frozen=True)
class Negotiation:
    """A proposal of hers still in negotiation, with its campaign's dates and exclusivity."""

    brand_id: UUID
    campaign_id: UUID
    starts_on: date | None = None
    ends_on: date | None = None
    category: str | None = None
    exclusivity_days: int | None = None
    exclusivity_scope: str | None = None
    brand_name: str | None = None
    id: UUID | None = None


@dataclass
class CreatorFacts:
    creator_id: UUID
    country_code: str | None = None
    city: str | None = None
    languages: list[str] = field(default_factory=list)
    travel_willingness: bool = False
    rates: list[Rate] = field(default_factory=list)
    bundles: list[Bundle] = field(default_factory=list)
    accounts: list[Account] = field(default_factory=list)
    preferred_models: list[str] = field(default_factory=list)
    excluded_categories: list[str] = field(default_factory=list)
    excluded_brand_ids: list[str] = field(default_factory=list)
    content_restrictions: list[str] = field(default_factory=list)
    min_rate_inr: Decimal | None = None
    max_campaigns_month: int | None = None
    is_paused: bool = False
    availability: list[Block] = field(default_factory=list)
    posts: list[Post] = field(default_factory=list)
    deals: list[Deal] = field(default_factory=list)
    negotiations: list[Negotiation] = field(default_factory=list)
    # language -> share of her posts (Output03 summary); None when there is no summary.
    language_shares: dict[str, float] | None = None
    # Read by scoring only (app/services/pair_engine.py), never by a rule:
    categories: list[str] = field(default_factory=list)  # what she makes
    accepted_categories: list[str] = field(default_factory=list)  # what she takes
    content_summary: dict[str, Any] | None = None  # content_analysis["output01"], as stored


@dataclass(frozen=True)
class CachedCreator:
    """One creator's campaign-independent facts, immutable (T5_FACTS_ONCE): tuples of the frozen
    fact types, and the content summary as JSON text (a dict could be changed by a reader)."""

    creator_id: UUID
    country_code: str | None
    city: str | None
    languages: tuple[str, ...]
    travel_willingness: bool
    rates: tuple[Rate, ...]
    bundles: tuple[Bundle, ...]
    accounts: tuple[Account, ...]
    preferred_models: tuple[str, ...]
    excluded_categories: tuple[str, ...]
    excluded_brand_ids: tuple[str, ...]
    content_restrictions: tuple[str, ...]
    min_rate_inr: Decimal | None
    max_campaigns_month: int | None
    is_paused: bool
    availability: tuple[Block, ...]
    negotiations: tuple[Negotiation, ...]
    categories: tuple[str, ...]
    accepted_categories: tuple[str, ...]
    summary_json: str | None


@dataclass(frozen=True)
class CreatorFactsCache:
    """The discoverable creators' campaign-independent facts, built once per generate-all run
    (T5_FACTS_ONCE) and never across requests. Self-contained and picklable (plain values, frozen
    dataclasses, tuples; no session or ORM object), so a process pool can send it to each worker
    once (M2). ``now`` is when it was built: rates are those active on now's date and accounts
    carry the snapshots up to now, once per run instead of once per campaign. It is kept as ISO
    text, so the cache holds no clock-library type (a frozen test clock's datetime would not
    unpickle in a plain worker). Deals and competitor posts depend on the campaign and are not
    in it."""

    now_iso: str
    creators: tuple[CachedCreator, ...]

    @property
    def now(self) -> datetime:
        return datetime.fromisoformat(self.now_iso)

    @property
    def ids(self) -> list[UUID]:
        return [c.creator_id for c in self.creators]

    def fingerprint(self) -> str:
        """sha256 of the cache's values (the repr of the frozen tree): it changes only when a
        value changes. Pickle bytes are not used for this: they also depend on how objects are
        shared in memory, not only on the values."""
        return hashlib.sha256(repr(self).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Competitor:
    label: str
    names: frozenset[str]  # normalised brand, parent, aliases and handles
    association: str = PAID_ONLY  # PAID_ONLY | ANY_MENTION
    lookback_days: int = 180
    action: str = "FLAG"  # EXCLUDE | FLAG
    id: UUID | None = None


@dataclass
class CampaignFacts:
    campaign_id: UUID
    brand_id: UUID
    brand_name: str | None = None
    title: str | None = None
    objective: str | None = None
    category: str | None = None  # taxonomy id or an older word
    product_category: str | None = None
    product_name: str | None = None
    brand_industry: str | None = None
    brand_vertical: str | None = None
    brief: str | None = None
    geographies: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    content_types: list[str] = field(default_factory=list)  # current deliverable names
    deliverables: list[tuple[str, int]] = field(default_factory=list)  # (deliverable, count)
    max_rate_inr: Decimal | None = None
    strict_budget: bool = False
    min_followers: int | None = None
    collaboration_model: str | None = None
    mandatory_constraints: list[str] = field(default_factory=list)
    physical_attendance: bool = False
    attendance_city: str | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    competitors: list[Competitor] = field(default_factory=list)
    confirmed_at: datetime | None = None
    today: date = field(default_factory=lambda: datetime.now(UTC).date())
    # Output03 language shares are read only when the content models are active.
    content_models_active: bool = False
    preferred_categories: list[str] = field(default_factory=list)  # read by scoring only


@dataclass(frozen=True)
class PairFacts:
    creator: CreatorFacts
    campaign: CampaignFacts


# ---- helpers -----------------------------------------------------------------------------


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def _upper(values: Iterable[str]) -> list[str]:
    return [str(getattr(v, "value", v)).upper() for v in values if v]


def _money(value: Decimal) -> str:
    return f"₹{value:,.0f}"


def _dates(start: date, end: date) -> str:
    return f"{start.isoformat()} to {end.isoformat()}"


def rate_key(deliverable: str) -> tuple[str, str]:
    """'INSTAGRAM_REEL' -> ('INSTAGRAM', 'REEL'): how a rate card stores a deliverable."""
    return rate_card_key(deliverable)


def _out(code: str, outcome: Outcome, reason: str, snapshot: str = "", confidence: float = 1.0,
         evidence: Iterable[Evidence] = ()) -> RuleOutcome:
    return RuleOutcome(code, outcome, reason, snapshot, round(float(confidence), 3),
                       tuple(evidence))


def _refs(*values: str | None) -> list[TaxonomyRef]:
    """Taxonomy readings of category values; a value that is not in the taxonomy gives nothing."""
    refs = []
    for value in values:
        ref = normalise_category(value) if value else None
        if ref is not None and not ref.needs_confirmation:
            refs.append(ref)
    return refs


def _same_area(a: TaxonomyRef, b: TaxonomyRef) -> bool:
    """Same category, and the same subcategory when both name one. 'Other' is a catch-all, so
    two 'other' readings only meet on the same named subcategory."""
    if a.category_id != b.category_id:
        return False
    if a.category_id == "other":
        return a.subcategory_id is not None and a.subcategory_id == b.subcategory_id
    return a.subcategory_id is None or b.subcategory_id is None or (
        a.subcategory_id == b.subcategory_id
    )


# ---- R1 geography -------------------------------------------------------------------------


def needs_presence(campaign: CampaignFacts, cfg: RuleConfig) -> bool:
    """The campaign needs her on the spot: in-person attendance, or a brand rule that says so
    (a store visit, a local service; the phrases are in the config)."""
    presence = cfg.settings.get("physical_presence") or {}
    if presence.get("from_attendance_flag", True) and campaign.physical_attendance:
        return True
    phrases = [p.lower() for p in presence.get("constraint_phrases") or ()]
    return any(p in _norm(rule) for rule in campaign.mandatory_constraints for p in phrases)


def rule_geography(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """FAIL only for another country, or when the campaign needs physical presence and she is
    based elsewhere and does not travel (willing to travel, or location unknown: REVIEW).

    Without physical presence, a creator based outside the target area (another state, another
    city of a state named only by its cities, or a location we can't place) is a PASS carrying an
    INFO evidence note: information for the screens, not a flag, and nothing is written to
    eligibility_exclusions. Naming the whole state covers everyone in it."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    confidence = cfg.settings.get("review_confidence") or {}
    texts = cfg.settings.get("info_text") or {}
    if not campaign.geographies:
        return _out(code, Outcome.SKIPPED, "No geography required")
    wanted = places.wanted_regions(campaign.geographies)
    if not wanted.countries and not wanted.states:
        return _out(code, Outcome.SKIPPED, "The campaign's places can't be placed on the map")
    label = ", ".join(campaign.geographies[:6])
    here = places.creator_place(creator.country_code, creator.city)
    city = places.city_label(creator.city)
    where = (f"{city} ({here.state})" if city and here.state else here.state or city
             or here.country or "unknown")
    presence = needs_presence(campaign, cfg)
    snapshot = (f"creator in {where}; campaign wants {label}"
                + ("; physical presence needed" if presence else ""))

    def unknown() -> RuleOutcome:
        text = texts.get("unknown_location", "Creator's location is not known")
        if presence:
            return _out(code, Outcome.REVIEW, text, snapshot, confidence.get("unknown", 0.5))
        return _out(code, Outcome.PASS, "Location not needed for this campaign", snapshot,
                    evidence=[Evidence("INFO", text, value_text=snapshot, source="creator")])

    def elsewhere() -> RuleOutcome:
        text = texts.get("outside_target_area", "Creator based outside the target area")
        if not presence:
            return _out(code, Outcome.PASS, "Based outside the target area (information only)",
                        snapshot, evidence=[Evidence("INFO", text, value_text=snapshot,
                                                     source="creator")])
        if creator.travel_willingness:
            return _out(code, Outcome.REVIEW, "Would have to travel to the campaign's place",
                        snapshot, confidence.get("willing_to_travel", 0.6))
        return _out(code, Outcome.FAIL, "Physical presence needed, based elsewhere", snapshot)

    if here.country is None:
        return unknown()
    if here.country not in wanted.countries | wanted.state_countries:
        return _out(code, Outcome.FAIL, "Outside the campaign's countries", snapshot)
    in_country = here.country in wanted.countries
    in_state = here.state is not None and here.state in wanted.states
    if in_country or in_state:
        if cfg.settings.get("city_level") and not in_country:
            named = [places.resolve(g) for g in campaign.geographies if g and g.strip()]
            whole_state = {p.code for p in named if p.kind == "STATE"}
            cities = {p.code for p in named
                      if p.kind == "CITY" and places.CITY_STATE.get(p.code) == here.state}
            if here.state not in whole_state and cities and here.city not in cities:
                return elsewhere()
        return _out(code, Outcome.PASS, "In a target place", snapshot)
    if here.state is None:
        return unknown()
    return elsewhere()


# ---- R2 platform --------------------------------------------------------------------------


def rule_platform(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """An active rate and an account on a required platform.

    ``require_verified_account: false`` (the setting in use): any account counts, OAuth or public
    data; whether it is verified is recorded in the evidence only. With ``true`` only a verified
    account counts, and a rate with an unverified handle is a REVIEW ("numbers unverified").
    """
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    wanted = set(_upper(campaign.platforms))
    if not wanted:
        return _out(code, Outcome.SKIPPED, "No platform required")
    label = " / ".join(sorted(wanted))
    rates = [r for r in creator.rates if r.platform.upper() in wanted]
    accounts = [a for a in creator.accounts if a.platform.upper() in wanted]
    require_verified = bool(cfg.settings.get("require_verified_account", False))
    counted = [a for a in accounts if a.verified] if require_verified else accounts
    texts = cfg.settings.get("review_detail") or {}
    evidence = [
        Evidence("ACCOUNT", f"{a.platform.title()} account", "social_accounts", a.id,
                 value_text="verified" if a.verified else "not verified", source=a.source)
        for a in accounts
    ]
    if rates:
        cheapest = min(rates, key=lambda r: r.amount)
        evidence.append(Evidence("PRICE", f"Active rate on {cheapest.platform.title()}",
                                 "rate_card_items", cheapest.id, value_numeric=cheapest.amount,
                                 source="creator"))
    snapshot = (f"wants {label}; active rates {len(rates)}; accounts {len(accounts)} "
                f"({sum(a.verified for a in accounts)} verified)")
    if rates and counted:
        return _out(code, Outcome.PASS, "Rate and account on a required platform", snapshot,
                    evidence=evidence)
    if rates:
        reason = ("Numbers unverified" if require_verified and accounts
                  else texts.get("rate_without_account", "No account to check reach"))
        return _out(code, Outcome.REVIEW, reason.capitalize(), snapshot, 0.5, evidence)
    if accounts:
        reason = texts.get("account_without_rate", "Price unknown")
        if require_verified and not counted:
            reason = f"{reason}, numbers unverified"
        return _out(code, Outcome.REVIEW, reason.capitalize(), snapshot, 0.5, evidence)
    return _out(code, Outcome.FAIL, "Not on the platform", snapshot)


# ---- R3 content type ----------------------------------------------------------------------


def required_deliverables(campaign: CampaignFacts) -> list[tuple[str, int]]:
    """(deliverable, count): the confirmed deliverables, else the content types once each."""
    if campaign.deliverables:
        return list(campaign.deliverables)
    return [(content_type, 1) for content_type in campaign.content_types]


def main_deliverable(campaign: CampaignFacts) -> str | None:
    """The deliverable with the largest count (the first on a tie); without counts, the first
    content type."""
    required = required_deliverables(campaign)
    if not required:
        return None
    if campaign.deliverables:
        return max(required, key=lambda item: item[1])[0]  # max keeps the first of equals
    return required[0][0]


def rule_content_type(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """The main deliverable decides: an active rate for it is a PASS (what else is missing goes
    into the evidence); main missing but another covered is a REVIEW; none covered is a FAIL."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    required = list(dict.fromkeys(name for name, _ in required_deliverables(campaign)))
    if not required:
        return _out(code, Outcome.SKIPPED, "No content type required")
    main = main_deliverable(campaign)
    offered = {(r.platform.upper(), r.content_type.upper()): r for r in creator.rates}
    have = [name for name in required if rate_key(name) in offered]
    missing = [name for name in required if rate_key(name) not in offered]
    snapshot = (f"main {main}; needs {', '.join(required)}; active rate for "
                f"{', '.join(have) or 'none'}" + (f"; missing: {', '.join(missing)}" if missing else ""))
    evidence = [
        Evidence("PRICE", f"Active rate for {name}", "rate_card_items",
                 offered[rate_key(name)].id, value_numeric=offered[rate_key(name)].amount,
                 source="creator")
        for name in have
    ]
    if missing:
        evidence.append(Evidence("MISSING", "No active rate", value_text=f"missing: {', '.join(missing)}"))
    if not have:
        return _out(code, Outcome.FAIL, "Offers none of the required deliverables", snapshot)
    if main in have:
        reason = ("Offers every required deliverable" if not missing
                  else "Offers the main deliverable")
        return _out(code, Outcome.PASS, reason, snapshot, evidence=evidence)
    return _out(code, Outcome.REVIEW, f"No active rate for the main deliverable ({main})", snapshot,
                0.5, evidence)


# ---- R4 language --------------------------------------------------------------------------


def rule_language(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    wanted = {_norm(lang) for lang in campaign.languages if lang}
    if not wanted:
        return _out(code, Outcome.SKIPPED, "No language required")
    spoken = {_norm(lang) for lang in creator.languages if lang}
    snapshot = (f"speaks {', '.join(sorted(spoken)) or 'unknown'}; "
                f"campaign wants {', '.join(sorted(wanted))}")
    if not spoken:
        return _out(code, Outcome.REVIEW, "No languages on the profile", snapshot, 0.5)
    if not wanted & spoken:
        return _out(code, Outcome.FAIL, "No required language", snapshot)
    shares = creator.language_shares
    use_shares = campaign.content_models_active or not cfg.settings.get(
        "output03_only_when_active", True)
    if use_shares and shares:
        minimum = float(cfg.settings.get("output03_min_post_share", 0.10))
        share = sum(float(v) for k, v in shares.items() if _norm(k) in wanted)
        if share < minimum:
            return _out(code, Outcome.REVIEW, "Few posts in a required language",
                        f"{snapshot}; {share:.0%} of posts, minimum {minimum:.0%}", 0.5)
    return _out(code, Outcome.PASS, "Speaks a required language", snapshot)


# ---- R5 budget ----------------------------------------------------------------------------


def package_for(creator: CreatorFacts, campaign: CampaignFacts) -> tuple[Decimal | None, list[Rate]]:
    """Her price for what the campaign asks, from her own active INR rates, and the rates used.

    With confirmed deliverables: the sum of count x rate, or a cheaper bundle that covers all of
    it. Without them: the cheapest matching rate, as eligibility-v3 does. None: price unknown.
    """
    rates: dict[tuple[str, str], Rate] = {}
    for r in creator.rates:
        key = (r.platform.upper(), r.content_type.upper())
        if r.currency.upper() == "INR" and (key not in rates or r.amount < rates[key].amount):
            rates[key] = r
    if campaign.deliverables:
        wanted = [Deliverable(*rate_key(name), n) for name, n in campaign.deliverables]
        price = package_price(
            wanted,
            {key: r.amount for key, r in rates.items()},
            [(dict(b.items), b.price) for b in creator.bundles],
        )
        used = [rates[(d.platform, d.content_type)] for d in wanted
                if (d.platform, d.content_type) in rates]
        return price, used
    platforms = set(_upper(campaign.platforms))
    keys = {rate_key(name) for name in campaign.content_types}
    matching = [r for key, r in rates.items()
                if (key in keys if keys else not platforms or key[0] in platforms)]
    if not matching:
        return None, []
    cheapest = min(matching, key=lambda r: r.amount)
    return cheapest.amount, [cheapest]


def price_check(creator: CreatorFacts, campaign: CampaignFacts):
    """The PriceCheck of the pair (budget_policy.classify_price), shared with scoring."""
    package, used = package_for(creator, campaign)
    check = classify_price(package, creator.min_rate_inr, campaign.max_rate_inr,
                           strict=campaign.strict_budget)
    return check, used


def rule_budget(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """R5 under budget_stretch_v2: WITHIN -> PASS, ABOVE (inside the stretch) -> REVIEW,
    OVER_LIMIT -> FAIL. An unknown price is a REVIEW of its own and never "affordable"; no budget
    means SKIPPED; strict_budget turns the stretch off."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    if campaign.max_rate_inr is None:
        return _out(code, Outcome.SKIPPED, "No budget per creator set")
    try:
        check, used = price_check(creator, campaign)
    except BudgetInputError:
        return _out(code, Outcome.SKIPPED, "The budget per creator is not a positive amount",
                    f"budget {campaign.max_rate_inr}")
    evidence = [
        Evidence("PRICE", f"{r.platform.title()} {r.content_type.title()} rate", "rate_card_items",
                 r.id, value_numeric=r.amount, source="creator")
        for r in used
    ]
    mode = "strict, no stretch" if check.strict else BUDGET_POLICY_VERSION
    limits = f"budget {_money(check.budget)}; limit {_money(check.limit)} ({mode})"
    if check.band == PriceBand.PRICE_UNKNOWN:
        return _out(code, Outcome.REVIEW, "Price unknown",
                    f"no active rate for the full package; {limits}", 0.5, evidence)
    snapshot = f"ask {_money(check.ask)}; {limits}"
    if check.band == PriceBand.WITHIN_BUDGET:
        return _out(code, Outcome.PASS, "Within budget", snapshot, evidence=evidence)
    over = f"{snapshot}; {_money(check.overrun_inr)} ({check.overrun_pct}%) over"
    if check.band == PriceBand.ABOVE_BUDGET:
        confidence = max(MIN_REVIEW_CONFIDENCE, round(1 - (check.budget_fit or 0.0), 3))
        return _out(code, Outcome.REVIEW, "Above budget, inside the suggested stretch", over,
                    confidence, evidence)
    return _out(code, Outcome.FAIL, "Over the limit", over, evidence=evidence)


# ---- R6 creator block ---------------------------------------------------------------------


def _whole(phrase: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)")


def keyword_hits(campaign: CampaignFacts,
                 keywords: Mapping[str, Sequence[str]]) -> dict[str, tuple[str, str] | None]:
    """T5_KEYWORD_ONCE: for every word of the keyword table, the first (phrase, where) that
    blocked_keyword would find in this campaign's texts, in the same order (the word itself, then
    its synonyms; industry, vertical, product name, product category, brief). The texts are the
    campaign's, so this is computed once per CampaignFacts object (one campaign of a run, or one
    request) and kept on it; nothing is shared across requests."""
    store = campaign.__dict__.setdefault("_t5_keyword_hits", {})
    entry = store.get(id(keywords))
    if entry is not None and entry[0] is keywords:
        return entry[1]
    table = {_norm(word): list(synonyms or ()) for word, synonyms in keywords.items()}
    texts = _keyword_texts(campaign)
    hits: dict[str, tuple[str, str] | None] = {}
    for word, synonyms in table.items():
        hit = None
        for phrase in dict.fromkeys([word, *(_norm(x) for x in synonyms)]):
            pattern = _whole(phrase)
            hit = next(((phrase, label) for label, text in texts if pattern.search(text)), None)
            if hit:
                break
        hits[word] = hit
    store[id(keywords)] = (keywords, hits)
    return hits


def _keyword_texts(campaign: CampaignFacts) -> list[tuple[str, str]]:
    where = [
        ("the brand's industry", campaign.brand_industry),
        ("the brand's vertical", (campaign.brand_vertical or "").replace("_", " ")),
        ("the product name", campaign.product_name),
        ("the product category", (campaign.product_category or "").replace("_", " ")),
        ("the brief", campaign.brief),
    ]
    return [(label, text.lower()) for label, text in where if text and text.strip()]


def blocked_keyword(creator: CreatorFacts, campaign: CampaignFacts,
                    keywords: Mapping[str, Sequence[str]]) -> tuple[str, str, str] | None:
    """(her blocked word, the word found, where) for a blocked word that is not a taxonomy
    category: its synonyms are searched as whole words in the brand's industry and vertical, the
    product's name and category, and the brief."""
    if settings.t5_keyword_once:  # the campaign's hits once, then a lookup per word
        hits = keyword_hits(campaign, keywords)
        for word in creator.excluded_categories:
            norm = _norm(word)
            if norm not in hits or _refs(word):
                continue
            if hits[norm] is not None:
                return (word, *hits[norm])
        return None
    table = {_norm(word): list(synonyms or ()) for word, synonyms in keywords.items()}
    where = [
        ("the brand's industry", campaign.brand_industry),
        ("the brand's vertical", (campaign.brand_vertical or "").replace("_", " ")),
        ("the product name", campaign.product_name),
        ("the product category", (campaign.product_category or "").replace("_", " ")),
        ("the brief", campaign.brief),
    ]
    texts = [(label, text.lower()) for label, text in where if text and text.strip()]
    for word in creator.excluded_categories:
        if _norm(word) not in table or _refs(word):
            continue
        for phrase in dict.fromkeys([_norm(word), *(_norm(x) for x in table[_norm(word)])]):
            pattern = _whole(phrase)
            for label, text in texts:
                if pattern.search(text):
                    return word, phrase, label
    return None


def _campaigns(name: str) -> str:
    """"Political" -> "Political campaigns"; a name that already says campaigns stays as it is."""
    return name if name.lower().rstrip("s").endswith("campaign") else f"{name} campaigns"


def rule_creator_block(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """The creator's permanent blocks. FAIL: paused, this brand, or the campaign's / product's category
    (compared as taxonomy ids). A blocked word that is not a taxonomy category (alcohol,
    gambling, ...) is looked up through the keyword list in the config: a match is a REVIEW that
    names the word and where it was found, never a FAIL."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    if creator.is_paused:
        return _out(code, Outcome.FAIL, "Creator has paused new collaborations",
                    evidence=[Evidence("PREFERENCE", "Paused", "creator_preferences",
                                       creator.creator_id, source="creator")])
    if str(campaign.brand_id) in {str(b) for b in creator.excluded_brand_ids}:
        return _out(code, Outcome.FAIL, "Creator has blocked this brand",
                    evidence=[Evidence("PREFERENCE", "Blocked brand", "creator_preferences",
                                       creator.creator_id, source="creator")])
    here = _refs(campaign.category, campaign.product_category)
    blocked = _refs(*creator.excluded_categories)
    for ref in here:
        for block in blocked:
            if _same_area(block, ref):
                name = display_name(block.subcategory_id or block.category_id)
                return _out(code, Outcome.FAIL, f"Creator does not take {_campaigns(name)}",
                            f"campaign {ref.subcategory_id or ref.category_id}; "
                            f"blocked {block.subcategory_id or block.category_id}",
                            evidence=[Evidence("PREFERENCE", "Excluded category",
                                               "creator_preferences", creator.creator_id,
                                               value_text=name, source="creator")])
    found = blocked_keyword(creator, campaign, cfg.settings.get("blocked_keywords") or {})
    if found and cfg.settings.get("keyword_match", "review") == "review":
        word, phrase, label = found
        return _out(code, Outcome.REVIEW, f"Creator does not take {_campaigns(word)}",
                    f"“{phrase}” found in {label}; the creator blocks “{word}”",
                    float(cfg.settings.get("keyword_confidence", 0.6)),
                    [Evidence("PREFERENCE", "Excluded category", "creator_preferences",
                              creator.creator_id, value_text=f"{word}: “{phrase}” in {label}",
                              source="creator")])
    return _out(code, Outcome.PASS, "Not blocked by the creator",
                f"{len(blocked)} of {len(creator.excluded_categories)} blocked categories are "
                "taxonomy categories")


# ---- R7 availability ----------------------------------------------------------------------


def rule_availability(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """In-person attendance and her blocked days inside the campaign window. AWAY means
    unreachable, BUSY means booked: only AWAY days covering every day of the window are a FAIL.
    Blocked days of any kind over at least ``review_min_overlap_share`` of the window are a REVIEW
    (also when BUSY days complete the cover); less is a PASS with the overlap in the evidence. No
    city on the profile for an in-person campaign is a REVIEW."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    attend = campaign.physical_attendance and bool(campaign.attendance_city)
    window = campaign.starts_on is not None and campaign.ends_on is not None
    if not attend and not window:
        return _out(code, Outcome.SKIPPED, "No dates or attendance required")
    review: RuleOutcome | None = None
    if attend and not creator.travel_willingness:
        if not places.city_name(creator.city):
            if cfg.settings.get("attendance_city_unknown", "review") == "review":
                review = _out(code, Outcome.REVIEW, "City unknown",
                              f"must attend in {campaign.attendance_city}; no city on the profile",
                              0.5)
        elif places.city_name(creator.city) != places.city_name(campaign.attendance_city):
            return _out(code, Outcome.FAIL, "Cannot attend in person",
                        f"must attend in {campaign.attendance_city}; creator in {creator.city}, "
                        "does not travel")
    note, evidence = "", []
    if window:
        start, end = campaign.starts_on, campaign.ends_on
        total = (end - start).days + 1
        unreachable = {x.upper() for x in cfg.settings.get("full_cover_fail_statuses") or ("AWAY",)}
        blocked: set[date] = set()
        away: set[date] = set()
        for block in creator.availability:
            status = block.status.upper()
            if status == AVAILABLE or block.end_date < start or block.start_date > end:
                continue
            first, last = max(block.start_date, start), min(block.end_date, end)
            days = {first + timedelta(days=i) for i in range((last - first).days + 1)}
            blocked |= days
            if status in unreachable:
                away |= days
            evidence.append(Evidence("AVAILABILITY", f"Marked {block.status}",
                                     "creator_availability", block.id,
                                     value_text=_dates(block.start_date, block.end_date),
                                     source="creator"))
        share = len(blocked) / total if total > 0 else 0.0
        minimum = float(cfg.settings.get("review_min_overlap_share", 0.5))
        note = (f"blocked {len(blocked)} of {total} days ({share:.0%}), {len(away)} of them away; "
                f"window {_dates(start, end)}; review from {minimum:.0%}")
        if total > 0 and len(away) >= total:
            return _out(code, Outcome.FAIL, "Away for the whole campaign", note, evidence=evidence)
        if share >= minimum and cfg.settings.get("partial_overlap", "review") == "review":
            reason = ("Booked or away for the whole campaign" if len(blocked) >= total
                      else "Blocked for much of the campaign")
            return _out(code, Outcome.REVIEW, reason, note, min(round(share, 3), 0.95), evidence)
    if review:
        return review
    return _out(code, Outcome.PASS, "Available", note, evidence=evidence)


# ---- R8 followers -------------------------------------------------------------------------


def rule_followers(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """R8 under follower_floor_v1 (unchanged): at or above the minimum passes, down to the floor
    is a REVIEW, below it FAIL. No count on a campaign platform is a REVIEW, never a FAIL."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    minimum = campaign.min_followers
    if not minimum or minimum <= 0:
        return _out(code, Outcome.SKIPPED, "No minimum followers set")
    wanted = set(_upper(campaign.platforms))
    known = [a for a in creator.accounts
             if a.followers is not None and (not wanted or a.platform.upper() in wanted)]
    floor = follower_floor(minimum)
    thresholds = f"minimum {count(minimum)}; floor {count(floor)} ({FOLLOWER_POLICY_VERSION})"
    if not known:
        where = " / ".join(sorted(wanted)) if wanted else "any platform"
        return _out(code, Outcome.REVIEW, "Follower count unknown",
                    f"no count on {where}; {thresholds}", 0.5)
    best = max(known, key=lambda a: (a.followers, a.platform))
    evidence = [Evidence("REACH", f"Followers on {best.platform.title()}",
                         "social_metric_snapshots", best.snapshot_id,
                         value_numeric=Decimal(best.followers), source=best.source)]
    snapshot = f"{count(best.followers)} on {best.platform}; {thresholds}"
    if best.followers >= minimum:
        return _out(code, Outcome.PASS, "Meets the minimum", snapshot, evidence=evidence)
    under = f"{snapshot}; {pct_under(best.followers, minimum)}% under"
    if best.followers >= floor:
        fit = follower_fit(best.followers, minimum) or 0.0
        return _out(code, Outcome.REVIEW, "Under the minimum, above the floor", under,
                    max(MIN_REVIEW_CONFIDENCE, round(1 - fit, 3)), evidence)
    return _out(code, Outcome.FAIL, "Below the follower floor", under, evidence=evidence)


# ---- R9 competitor ------------------------------------------------------------------------

_HANDLE = re.compile(r"@([\w.]+)")


def _names_in(post: Post) -> set[str]:
    names = {normalise_brand(post.brand_entity)} if post.brand_entity else set()
    names.update(normalise_brand(h) for h in _HANDLE.findall(post.caption or ""))
    names.discard("")
    return names


def rule_competitor(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """Her posts that name a listed competitor inside the lookback, counted back from the day the
    brand confirmed the brief. FAIL only for action EXCLUDE with a verified paid post (the
    platform's paid tag when there is one, else detection confidence at or above the configured
    minimum). Every other match is a REVIEW. PAID_ONLY counts sponsored posts only."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    if not campaign.competitors:
        return _out(code, Outcome.SKIPPED, "No competitors listed")
    minimum = float(cfg.settings.get("verified_paid_min_confidence", 0.8))
    anchor = campaign.confirmed_at.date() if campaign.confirmed_at else campaign.today
    worst: RuleOutcome | None = None
    for rule in campaign.competitors:
        since = datetime.combine(anchor - timedelta(days=rule.lookback_days),
                                 datetime.min.time(), UTC)
        hits = [p for p in creator.posts if p.published_at >= since and _names_in(p) & rule.names]
        if rule.association == PAID_ONLY:
            hits = [p for p in hits if p.association == SPONSORED]
        if not hits:
            continue
        paid = [p for p in hits if p.association == SPONSORED]
        verified = [p for p in paid
                    if (p.paid_flag if p.paid_flag is not None
                        else (p.confidence or 0.0) >= minimum)]
        newest = max(hits, key=lambda p: p.published_at)
        snapshot = (f"{rule.label}: {len(hits)} post(s), {len(paid)} paid, {len(verified)} "
                    f"verified paid; newest {newest.published_at.date().isoformat()}; last "
                    f"{rule.lookback_days} days from {anchor.isoformat()}; {rule.association}, "
                    f"{rule.action}")
        evidence = [Evidence("COMPETITOR", f"Post naming {rule.label}", "creator_content_items",
                             p.id, value_text=p.association,
                             value_numeric=None if p.confidence is None
                             else Decimal(str(p.confidence)))
                    for p in (verified or paid or hits)[:3]]
        if rule.action == EXCLUDE and verified:
            return _out(code, Outcome.FAIL, f"Verified paid post for {rule.label}", snapshot,
                        evidence=evidence)
        found = _out(code, Outcome.REVIEW,
                     f"Paid post for {rule.label}, not verified" if paid and not verified
                     else f"Paid post for {rule.label}" if paid
                     else f"Mention of {rule.label}",
                     snapshot, 0.9 if verified else 0.6 if paid else 0.4, evidence)
        if worst is None or found.confidence > worst.confidence:
            worst = found
    return worst or _out(code, Outcome.PASS, "No post for a listed competitor in the window",
                         f"{len(campaign.competitors)} competitor(s) checked")


# ---- R10 deal model -----------------------------------------------------------------------


def rule_deal_model(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    model = (campaign.collaboration_model or "").upper()
    if not model:
        return _out(code, Outcome.SKIPPED, "No deal model set on the campaign")
    preferred = _upper(creator.preferred_models)
    if not preferred:
        return _out(code, Outcome.SKIPPED, "The creator stated no preferred deal model")
    snapshot = f"campaign offers {model}; the creator takes {', '.join(sorted(preferred))}"
    evidence = [Evidence("PREFERENCE", "Preferred deal models", "creator_preferences",
                         creator.creator_id, value_text=", ".join(sorted(preferred)),
                         source="creator")]
    if model in preferred:
        return _out(code, Outcome.PASS, "Deal model accepted", snapshot, evidence=evidence)
    return _out(code, Outcome.REVIEW, f"{model.title()} is not a deal the creator prefers", snapshot, 0.5,
                evidence)


# ---- R11 content rules --------------------------------------------------------------------


def rule_content_rules(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """What the brand demands against what she refuses to make, by the phrase table in the
    config. A "no ..." constraint is a prohibition, not a demand, and is never matched."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    if not campaign.mandatory_constraints:
        return _out(code, Outcome.SKIPPED, "The brand set no content rules")
    if not creator.content_restrictions:
        return _out(code, Outcome.PASS, "The creator stated no content restrictions")
    prefixes = tuple(cfg.settings.get("prohibition_prefixes") or ())
    demands = [c for c in campaign.mandatory_constraints if c and not _norm(c).startswith(prefixes)]
    for row in cfg.settings.get("conflicts") or ():
        brand = re.compile(row["brand"], re.IGNORECASE)
        mine = re.compile(row["creator"], re.IGNORECASE)
        demand = next((d for d in demands if brand.search(d)), None)
        restriction = next((r for r in creator.content_restrictions if r and mine.search(r)), None)
        if demand and restriction:
            return _out(code, Outcome.REVIEW, "A brand rule conflicts with the creator's restriction",
                        f"brand: “{demand}”; creator: “{restriction}”", 0.5,
                        [Evidence("PREFERENCE", "Content restriction", "creator_preferences",
                                  creator.creator_id, value_text=restriction[:240],
                                  source="creator")])
    return _out(code, Outcome.PASS, "No conflict with the creator's content restrictions",
                f"{len(demands)} demand(s) checked against "
                f"{len(creator.content_restrictions)} restriction(s)")


# ---- R12 exclusivity ----------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9]+")
_FILLER = {"and", "or", "the", "a", "an", "of", "for", "other", "brands", "brand", "products",
           "product", "competing", "against", "any", "all", "in", "category"}


def _tokens(*texts: str | None) -> set[str]:
    words: set[str] = set()
    for text in texts:
        for word in _WORD.findall((text or "").lower()):
            if word not in _FILLER:
                words.add(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return words


def _scope_refs(scope: str | None, category: str | None) -> list[TaxonomyRef]:
    """The exclusivity scope as taxonomy readings: the scope text itself, else category words in
    it, else (no scope written) the earlier campaign's own category."""
    if scope and scope.strip():
        direct = _refs(scope)
        if direct:
            return direct
        return [TaxonomyRef(m.category_id, m.subcategory_id)
                for m in brief_words.read_categories(scope)]
    return _refs(category)


def scope_covers(campaign: CampaignFacts, scope: str | None, category: str | None,
                 other_brand: str | None) -> str | None:
    """Why an earlier exclusivity covers this campaign, or None: taxonomy ids first, the scope's
    words second, and a brand this campaign lists as a competitor."""
    here = _refs(campaign.category, campaign.product_category)
    for ref in _scope_refs(scope, category):
        if any(_same_area(ref, mine) for mine in here):
            return f"same category ({display_name(ref.subcategory_id or ref.category_id)})"
    wanted = _tokens(scope)
    mine = _tokens(campaign.title, campaign.product_name, campaign.product_category,
                   campaign.category)
    if wanted and wanted <= mine:
        return f"scope “{scope}” matches this campaign"
    name = normalise_brand(other_brand)
    if name and any(name in rule.names for rule in campaign.competitors):
        return f"{other_brand} is a listed competitor"
    return None


def _lock(starts_on: date | None, ends_on: date | None, days: int) -> tuple[date, date]:
    """The locked period: from the deal's start to its end plus the exclusivity days."""
    return starts_on or date.min, (ends_on + timedelta(days=days)) if ends_on else date.max


def rule_exclusivity(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    """A time-limited contract with another brand. A signed deal whose lock (its end plus that
    campaign's exclusivity days) overlaps this campaign's dates and covers its category or brand
    is a FAIL; the same clash with a proposal still in negotiation is a REVIEW."""
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    start = campaign.starts_on or campaign.today
    end = campaign.ends_on or start
    signed = set(cfg.settings.get("signed_statuses") or ())
    review: RuleOutcome | None = None

    def clash(item: Deal | Negotiation) -> tuple[str, str] | None:
        days = int(item.exclusivity_days or 0)
        if days <= 0 or item.brand_id == campaign.brand_id or item.campaign_id == campaign.campaign_id:
            return None
        locked_from, locked_until = _lock(item.starts_on, item.ends_on, days)
        if start > locked_until or end < locked_from:
            return None
        why = scope_covers(campaign, item.exclusivity_scope, item.category, item.brand_name)
        if why is None:
            return None
        until = "open-ended" if locked_until == date.max else locked_until.isoformat()
        who = item.brand_name or "another brand"
        return who, (f"{who}: {days} days exclusivity, locked until {until}; this campaign "
                     f"{_dates(start, end)}; {why}")

    for deal in creator.deals:
        if str(getattr(deal.status, "value", deal.status)) not in signed:
            continue
        found = clash(deal)
        if found:
            return _out(code, Outcome.FAIL, f"Signed exclusivity with {found[0]}", found[1],
                        evidence=[Evidence("EXCLUSIVITY", "Signed collaboration", "collaborations",
                                           deal.id, value_text=found[0])])
    if cfg.settings.get("proposal_in_negotiation", "review") == "review":
        for talk in creator.negotiations:
            found = clash(talk)
            if found and review is None:
                review = _out(code, Outcome.REVIEW,
                              f"A proposal with {found[0]} would clash if signed", found[1], 0.5,
                              [Evidence("EXCLUSIVITY", "Proposal in negotiation", "proposals",
                                        talk.id, value_text=found[0])])
    return review or _out(code, Outcome.PASS, "No exclusivity clash",
                          f"{len(creator.deals)} deal(s), {len(creator.negotiations)} proposal(s) "
                          f"checked for {_dates(start, end)}")


# ---- R13 workload -------------------------------------------------------------------------


def rule_workload(pair: PairFacts, cfg: RuleConfig) -> RuleOutcome:
    creator, campaign = pair.creator, pair.campaign
    code = cfg.code
    limit = creator.max_campaigns_month
    if limit is None or limit <= 0:
        return _out(code, Outcome.SKIPPED, "The creator set no monthly limit")
    month_start = (campaign.starts_on or campaign.today).replace(day=1)
    busy = active_in_month(creator, campaign, load_signed_statuses(cfg))
    snapshot = f"{busy} collaboration(s) in {month_start:%b %Y}; the creator's limit {limit} a month"
    if busy >= limit:
        return _out(code, Outcome.REVIEW, "At the creator's monthly limit", snapshot, 0.5,
                    [Evidence("PREFERENCE", "Campaigns a month", "creator_preferences",
                              creator.creator_id, value_numeric=Decimal(limit),
                              source="creator")])
    return _out(code, Outcome.PASS, "Has room this month", snapshot)


SIGNED_STATUSES = ("ACTIVE", "IN_PRODUCTION", "IN_REVIEW", "COMPLETED")


def active_in_month(creator: CreatorFacts, campaign: CampaignFacts,
                    signed: Sequence[str] = SIGNED_STATUSES) -> int:
    """Her signed collaborations that overlap the campaign's posting month (R13, workload_fit)."""
    month_start = (campaign.starts_on or campaign.today).replace(day=1)
    month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return sum(
        1 for d in creator.deals
        if str(getattr(d.status, "value", d.status)) in set(signed)
        and (d.starts_on or date.min) <= month_end and (d.ends_on or date.max) >= month_start
    )


def load_signed_statuses(cfg: RuleConfig) -> Sequence[str]:
    """R13 counts the same signed statuses as R12 unless its own list is configured."""
    return cfg.settings.get("signed_statuses") or SIGNED_STATUSES


# ---- evaluation ---------------------------------------------------------------------------

RuleFn = Callable[[PairFacts, RuleConfig], RuleOutcome]
RULES: tuple[tuple[str, RuleFn], ...] = (
    ("R1_GEOGRAPHY", rule_geography),
    ("R2_PLATFORM", rule_platform),
    ("R3_CONTENT_TYPE", rule_content_type),
    ("R4_LANGUAGE", rule_language),
    ("R5_BUDGET", rule_budget),
    ("R6_CREATOR_BLOCK", rule_creator_block),
    ("R7_AVAILABILITY", rule_availability),
    ("R8_FOLLOWERS", rule_followers),
    ("R9_COMPETITOR", rule_competitor),
    ("R10_DEAL_MODEL", rule_deal_model),
    ("R11_CONTENT_RULES", rule_content_rules),
    ("R12_EXCLUSIVITY", rule_exclusivity),
    ("R13_WORKLOAD", rule_workload),
)


@dataclass(frozen=True)
class PairResult:
    campaign_id: UUID
    creator_id: UUID
    outcomes: tuple[RuleOutcome, ...]  # one per rule, in rule order
    status: PairStatus

    def by_outcome(self) -> dict[str, list[str]]:
        """{"PASS": [codes], "REVIEW": [...], "FAIL": [...], "SKIPPED": [...]} (components.rules)."""
        groups: dict[str, list[str]] = {o.value: [] for o in Outcome}
        for outcome in self.outcomes:
            groups[outcome.outcome.value].append(outcome.code)
        return groups

    def flagged(self) -> list[RuleOutcome]:
        return [o for o in self.outcomes if o.outcome in (Outcome.FAIL, Outcome.REVIEW)]


def evaluate(pair: PairFacts, config: EligibilityConfig | None = None) -> PairResult:
    """Every rule for one pair, and the status from all the outcomes together."""
    config = config or load_matching_config().eligibility
    outcomes: list[RuleOutcome] = []
    hard_fail = False
    for key, rule in RULES:
        cfg = config.rules[key]
        outcome = rule(pair, cfg)
        if outcome.outcome == Outcome.FAIL:
            if cfg.mode == "soft":  # a soft rule can only flag
                outcome = replace(outcome, outcome=Outcome.REVIEW)
            else:
                hard_fail = True
        outcomes.append(outcome)
    if hard_fail:
        status = PairStatus.EXCLUDED
    elif any(o.outcome == Outcome.REVIEW for o in outcomes):
        status = PairStatus.REVIEW
    else:
        status = PairStatus.ELIGIBLE
    return PairResult(pair.campaign.campaign_id, pair.creator.creator_id, tuple(outcomes), status)


@dataclass
class EligibilityRun:
    campaign_id: UUID
    rule_version: str
    config_sha256: str  # of eligibility-v4.yaml; goes into components.versions
    pairs: dict[UUID, PairResult]  # creator_id -> result

    def status_of(self, creator_id: UUID) -> PairStatus:
        return self.pairs[creator_id].status

    def creators(self, status: PairStatus) -> set[UUID]:
        return {c for c, r in self.pairs.items() if r.status == status}

    @property
    def scorable(self) -> set[UUID]:
        """Eligible and review pairs go on to scoring; only a FAIL removes a creator."""
        return {c for c, r in self.pairs.items() if r.status != PairStatus.EXCLUDED}

    def counts(self) -> dict[str, dict[str, int]]:
        """rule code -> outcome -> creators."""
        table: dict[str, dict[str, int]] = {}
        for result in self.pairs.values():
            for outcome in result.outcomes:
                row = table.setdefault(outcome.code, {o.value: 0 for o in Outcome})
                row[outcome.outcome.value] += 1
        return table

    def status_counts(self) -> dict[str, int]:
        totals = {s.value: 0 for s in PairStatus}
        for result in self.pairs.values():
            totals[result.status.value] += 1
        return totals


def evaluate_all(creators: Iterable[CreatorFacts], campaign: CampaignFacts,
                 config: EligibilityConfig | None = None, config_sha256: str = "") -> EligibilityRun:
    if config is None:
        loaded = load_matching_config()
        config, config_sha256 = loaded.eligibility, loaded.files["eligibility"].sha256
    return EligibilityRun(
        campaign_id=campaign.campaign_id,
        rule_version=config.version,
        config_sha256=config_sha256,
        pairs={c.creator_id: evaluate(PairFacts(c, campaign), config) for c in creators},
    )


def exclusion_rows(run: EligibilityRun) -> list[EligibilityExclusion]:
    """One row per FAIL and per REVIEW, with ``outcome`` and the threshold snapshot in detail."""
    rows = []
    for creator_id, result in run.pairs.items():
        for outcome in result.flagged():
            rows.append(EligibilityExclusion(
                campaign_id=run.campaign_id,
                creator_id=creator_id,
                rule_code=outcome.code,
                rule_version=run.rule_version,
                detail=outcome.detail,
                confidence=Decimal(str(round(outcome.confidence, 3))),
                outcome=outcome.outcome.value,
            ))
    return rows


# ---- service: load the facts, run, write ---------------------------------------------------


class EligibilityV4Error(Exception):
    """A campaign that cannot be filtered yet (shown to the user in plain language)."""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _paid_flag(metrics: Mapping[str, Any] | None) -> bool | None:
    """The platform's own paid-partnership tag, when the adapter stored one."""
    for key in ("is_paid_partnership", "paid_partnership", "has_paid_product_placement"):
        if metrics and isinstance(metrics.get(key), bool):
            return metrics[key]
    return None


def account_fact(row: Any) -> Account:
    """A loaded account (MatchRepository.AccountFact) as the plain fact the rules and the scoring
    pool read. One function, so a pair's pool is built from the same numbers in both directions."""
    snapshot = row.snapshot
    return Account(
        _upper([row.account.platform])[0],
        snapshot.followers if snapshot else None, row.verified, row.account.id,
        snapshot.id if snapshot else None,
        float(snapshot.engagement_rate)
        if snapshot is not None and snapshot.engagement_rate is not None else None,
    )


def _bundle_items(items: Sequence[Mapping[str, Any]] | None) -> tuple:
    """rate_card_bundles.items ([{rate_key: 'INSTAGRAM_REEL', quantity: 2}]) as rate keys. A custom
    line ('CUSTOM:...') is kept under its own key, so it never covers a deliverable."""
    out: dict[tuple[str, str], int] = {}
    for item in items or ():
        key = str(item.get("rate_key") or "")
        head, _, tail = key.upper().partition("_")
        pair = (head, tail) if head in PLATFORMS and tail else ("CUSTOM", key)
        out[pair] = out.get(pair, 0) + int(item.get("quantity") or item.get("count") or 1)
    return tuple(out.items())


def _post_facts(rows: Iterable[Any]) -> list[Post]:
    """Loaded content items as the rules' Post facts (R9); posts without a date are skipped."""
    return [
        Post(_aware(p.published_at), p.brand_entity, p.caption,
             str(p.organic_or_sponsored or "UNKNOWN").upper(),
             float(p.detection_confidence) if p.detection_confidence is not None else None,
             _paid_flag(p.metrics_json), p.id)
        for p in rows if p.published_at is not None
    ]


def _deal_facts(rows: Iterable[Any]) -> list[Deal]:
    """Signed collaborations as the rules' Deal facts (R12, R13)."""
    return [
        Deal(d.collaboration.brand_id,
             str(getattr(d.collaboration.status, "value", d.collaboration.status)),
             d.collaboration.starts_on, d.collaboration.ends_on, d.campaign_category,
             d.exclusivity_days, d.exclusivity_scope, d.brand_name,
             d.collaboration.campaign_id, d.collaboration.id)
        for d in rows
    ]


def _negotiation_facts(rows: Iterable[Any]) -> list[Negotiation]:
    """Open negotiations as the rules' Negotiation facts (R12, R13)."""
    return [
        Negotiation(t.brand_id, t.proposal.campaign_id, t.starts_on, t.ends_on,
                    t.campaign_category, t.exclusivity_days, t.exclusivity_scope,
                    t.brand_name, t.proposal.id)
        for t in rows
    ]


@dataclass(frozen=True)
class CampaignParts:
    """One campaign's creator facts that are not in the run cache (T5_FACTS_ONCE): signed
    deals and competitor posts per creator, as the rules' facts. Picklable (M2 prefetch)."""

    deals: dict[UUID, tuple[Deal, ...]]
    posts: dict[UUID, tuple[Post, ...]]


def facts_from_parts(cache: CreatorFactsCache, parts: CampaignParts) -> list[CreatorFacts]:
    """creator_facts from the run cache and one campaign's parts, without the database; every
    list is new, so a reader never touches the cache or the parts."""
    facts = []
    for c in cache.creators:
        summary = json.loads(c.summary_json) if c.summary_json else {}
        facts.append(CreatorFacts(
            creator_id=c.creator_id, country_code=c.country_code, city=c.city,
            languages=list(c.languages), travel_willingness=c.travel_willingness,
            rates=list(c.rates), bundles=list(c.bundles), accounts=list(c.accounts),
            preferred_models=list(c.preferred_models),
            excluded_categories=list(c.excluded_categories),
            excluded_brand_ids=list(c.excluded_brand_ids),
            content_restrictions=list(c.content_restrictions),
            min_rate_inr=c.min_rate_inr, max_campaigns_month=c.max_campaigns_month,
            is_paused=c.is_paused, availability=list(c.availability),
            posts=list(parts.posts.get(c.creator_id, ())),
            deals=list(parts.deals.get(c.creator_id, ())),
            negotiations=list(c.negotiations),
            language_shares=summary.get("language_shares"),
            categories=list(c.categories), accepted_categories=list(c.accepted_categories),
            content_summary=summary or None,
        ))
    return facts


class EligibilityV4Service:
    """Loads the facts with a fixed number of queries, runs the rules, writes
    eligibility_exclusions. Owns the transaction when it persists."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._campaigns = CampaignRepository(db)
        self._creators = CreatorRepository(db)
        self._matches = MatchRepository(db)
        self._content = ContentIntelligenceRepository(db)
        self._config = load_matching_config()
        self._run_cache_enabled = False
        self._run_cache: CreatorFactsCache | None = None

    # ---- T5_FACTS_ONCE: campaign-independent creator facts once per generate-all run ----------

    def enable_run_cache(self) -> None:
        """generate-all only (scripts/discovery.py, T5_FACTS_ONCE): the discoverable creators'
        campaign-independent facts are loaded on the first campaign and reused for the others
        of the same run. Never enabled for a request (confirm, exclusions): no cross-request
        cache, so no stale facts there."""
        self._run_cache_enabled = True
        self._run_cache = None

    @property
    def run_cache(self) -> CreatorFactsCache | None:
        return self._run_cache

    def prime_run_cache(self) -> CreatorFactsCache:
        """The run cache, built now if it is not yet (generate-all with T5_FACTS_ONCE)."""
        if not self._run_cache_enabled:
            raise RuntimeError("the run cache is enabled only by generate-all (T5_FACTS_ONCE)")
        if self._run_cache is None:
            self._run_cache = self.build_facts_cache()
        return self._run_cache

    def adopt_run_cache(self, cache: CreatorFactsCache) -> None:
        """T5_WORKERS: a worker uses the main process's cache (the same values) as its own."""
        self._run_cache_enabled, self._run_cache = True, cache

    def build_facts_cache(self) -> CreatorFactsCache:
        """The campaign-independent part of creator_facts for every discoverable creator, in the
        same order and with the same values, as immutable data."""
        profiles = self._creators.list_discoverable()
        ids = [p.id for p in profiles]
        now = datetime.now(UTC)
        preferences = self._creators.preferences_for(ids)
        rates = self._creators.active_rates_for(ids)
        bundles = self._matches.active_bundles_for(ids)
        accounts = self._matches.accounts_for(ids, now=now)
        availability = self._creators.availability_for(ids)
        talks = self._matches.negotiations_for(ids)
        today = now.date()
        creators = []
        for profile in profiles:
            prefs = preferences.get(profile.id)
            summary = (profile.content_analysis or {}).get("output01") or {}
            creators.append(CachedCreator(
                creator_id=profile.id,
                country_code=profile.country_code,
                city=profile.city,
                languages=tuple(profile.languages or ()),
                travel_willingness=bool(profile.travel_willingness),
                rates=tuple(
                    Rate(_upper([r.platform])[0], _upper([r.content_type])[0],
                         Decimal(r.rate_amount), r.currency or "INR", r.id)
                    for r in rates.get(profile.id, [])
                    if r.effective_from is None or r.effective_from <= today
                    if r.effective_to is None or r.effective_to >= today),
                bundles=tuple(Bundle(_bundle_items(b.items), Decimal(b.price_inr), b.id)
                              for b in bundles.get(profile.id, [])),
                accounts=tuple(account_fact(a) for a in accounts.get(profile.id, [])),
                preferred_models=tuple(prefs.preferred_models or ()) if prefs else (),
                excluded_categories=tuple(prefs.excluded_categories or ()) if prefs else (),
                excluded_brand_ids=tuple(str(b) for b in (prefs.excluded_brand_ids or ()))
                if prefs else (),
                content_restrictions=tuple(prefs.content_restrictions or ()) if prefs else (),
                min_rate_inr=Decimal(prefs.min_rate_inr)
                if prefs and prefs.min_rate_inr is not None else None,
                max_campaigns_month=prefs.max_campaigns_month if prefs else None,
                is_paused=bool(prefs.is_paused) if prefs else False,
                availability=tuple(Block(a.start_date, a.end_date, str(a.status), a.id)
                                   for a in availability.get(profile.id, [])),
                negotiations=tuple(_negotiation_facts(talks.get(profile.id, []))),
                categories=tuple(profile.categories or ()),
                accepted_categories=tuple(prefs.accepted_categories or ()) if prefs else (),
                summary_json=json.dumps(summary) if summary else None,
            ))
        return CreatorFactsCache(now_iso=now.isoformat(), creators=tuple(creators))

    def _facts_from_cache(self, cache: CreatorFactsCache,
                          campaigns: Sequence[CampaignFacts]) -> list[CreatorFacts]:
        """creator_facts from the run cache: the campaign-dependent deals and competitor posts
        are loaded for these campaigns; every list is new, so a reader never touches the cache."""
        return facts_from_parts(cache, self.campaign_parts(cache, campaigns))

    def campaign_parts(self, cache: CreatorFactsCache,
                       campaigns: Sequence[CampaignFacts]) -> CampaignParts:
        """The campaign-dependent facts of the cached creators (two queries): signed deals
        since a year before the earliest campaign window, and competitor posts (R9). Plain
        values, so a generate-all worker can receive them instead of reading the database."""
        ids = cache.ids
        earliest = min((c.starts_on or c.today for c in campaigns), default=cache.now.date())
        deals = self._matches.signed_deals_for(ids, since=earliest - timedelta(days=366))
        posts = self._competitor_posts(ids, campaigns)
        return CampaignParts(
            deals={i: tuple(_deal_facts(rows)) for i, rows in deals.items() if rows},
            posts={i: tuple(_post_facts(rows)) for i, rows in posts.items() if rows})

    def _competitor_posts(self, ids: Sequence[UUID],
                          campaigns: Sequence[CampaignFacts]) -> dict[UUID, list]:
        """Posts naming a competitor of these campaigns, over the longest lookback (R9)."""
        rules = [(c, r) for c in campaigns for r in c.competitors]
        if not rules:
            return {}
        since = min((c.confirmed_at.date() if c.confirmed_at else c.today)
                    - timedelta(days=r.lookback_days) for c, r in rules)
        return self._matches.competitor_posts(
            ids, since=datetime.combine(since, datetime.min.time(), UTC),
            handles=sorted({n for _, r in rules for n in r.names}))

    @property
    def config(self) -> EligibilityConfig:
        return self._config.eligibility

    @property
    def config_sha256(self) -> str:
        return self._config.files["eligibility"].sha256

    def campaign_facts(self, campaign_ids: Sequence[UUID], *, today: date | None = None,
                       require_confirmed: bool = True) -> dict[UUID, CampaignFacts]:
        contexts = self._matches.campaign_context(campaign_ids)
        policies = self._campaigns.competitor_policies_for(list(campaign_ids))
        models_active = bool(self._content.active_models())
        facts: dict[UUID, CampaignFacts] = {}
        for campaign_id, context in contexts.items():
            requirements = context.requirements
            if requirements is None or (require_confirmed and requirements.confirmed_at is None):
                raise EligibilityV4Error(
                    "The brief hasn't been checked yet. Confirm the requirements before matching."
                )
            campaign = context.campaign
            competitors = [
                Competitor(
                    label=entry.brand,
                    names=frozenset(
                        n for n in map(normalise_brand, [entry.brand, entry.parent_entity,
                                                         *(entry.aliases or []),
                                                         *(entry.handles or [])]) if n),
                    association=str(policy.association_type or PAID_ONLY).upper(),
                    lookback_days=int(policy.lookback_days or 180),
                    action=str(policy.action or "FLAG").upper(),
                    id=entry.id,
                )
                for policy, entry in policies.get(campaign_id, [])
            ]
            facts[campaign_id] = CampaignFacts(
                campaign_id=campaign.id,
                brand_id=campaign.brand_profile_id,
                brand_name=context.brand.brand_name,
                title=campaign.title,
                objective=current_objective(campaign.objective),
                category=requirements.category,
                product_category=context.product.category if context.product else None,
                product_name=context.product.name if context.product else None,
                brand_industry=context.brand.industry,
                brand_vertical=context.brand.vertical,
                brief=campaign.raw_brief,
                geographies=[g for g in (requirements.geographies or []) if g],
                languages=[lang for lang in (requirements.languages or []) if lang],
                platforms=_upper(requirements.platforms or []),
                content_types=current_content_types(requirements.content_types),
                deliverables=[(current_content_type(line["content_type"]), int(line["count"]))
                              for line in (requirements.deliverables or [])],
                max_rate_inr=Decimal(requirements.max_rate_inr)
                if requirements.max_rate_inr is not None else None,
                strict_budget=bool(requirements.strict_budget),
                min_followers=requirements.min_followers,
                collaboration_model=requirements.collaboration_model,
                mandatory_constraints=[c for c in (requirements.mandatory_constraints or []) if c],
                physical_attendance=bool(requirements.physical_attendance),
                attendance_city=requirements.attendance_city,
                starts_on=campaign.starts_on,
                ends_on=campaign.ends_on,
                competitors=competitors,
                confirmed_at=_aware(requirements.confirmed_at)
                if requirements.confirmed_at else None,
                content_models_active=models_active,
                preferred_categories=list(requirements.preferred_categories or []),
                **({"today": today} if today else {}),
            )
        return facts

    def creator_facts(self, campaigns: Sequence[CampaignFacts], *,
                      creator_ids: Sequence[UUID] | None = None) -> list[CreatorFacts]:
        """Facts of the discoverable creators (or of ``creator_ids``), wide enough for every
        campaign given: the longest competitor lookback and the earliest campaign window."""
        if creator_ids is None and self._run_cache_enabled:  # generate-all, T5_FACTS_ONCE
            if self._run_cache is None:
                self._run_cache = self.build_facts_cache()
            return self._facts_from_cache(self._run_cache, campaigns)
        if creator_ids is None:
            profiles = self._creators.list_discoverable()
        else:
            profiles = list(self._matches.creators(creator_ids).values())
        ids = [p.id for p in profiles]
        now = datetime.now(UTC)
        preferences = self._creators.preferences_for(ids)
        rates = self._creators.active_rates_for(ids)
        bundles = self._matches.active_bundles_for(ids)
        accounts = self._matches.accounts_for(ids, now=now)
        availability = self._creators.availability_for(ids)
        earliest = min((c.starts_on or c.today for c in campaigns), default=now.date())
        deals = self._matches.signed_deals_for(ids, since=earliest - timedelta(days=366))
        talks = self._matches.negotiations_for(ids)
        posts = self._competitor_posts(ids, campaigns)
        today = now.date()
        facts = []
        for profile in profiles:
            prefs = preferences.get(profile.id)
            # The model summary with the creator's own category / topic edits applied.
            summary = effective_summary(profile.content_analysis) or {}
            facts.append(CreatorFacts(
                creator_id=profile.id,
                country_code=profile.country_code,
                city=profile.city,
                languages=list(profile.languages or []),
                travel_willingness=bool(profile.travel_willingness),
                rates=[
                    Rate(_upper([r.platform])[0], _upper([r.content_type])[0],
                         Decimal(r.rate_amount), r.currency or "INR", r.id)
                    for r in rates.get(profile.id, [])
                    if r.effective_from is None or r.effective_from <= today
                    if r.effective_to is None or r.effective_to >= today
                ],
                bundles=[Bundle(_bundle_items(b.items), Decimal(b.price_inr), b.id)
                         for b in bundles.get(profile.id, [])],
                accounts=[account_fact(a) for a in accounts.get(profile.id, [])],
                preferred_models=list(prefs.preferred_models or []) if prefs else [],
                excluded_categories=list(prefs.excluded_categories or []) if prefs else [],
                excluded_brand_ids=[str(b) for b in (prefs.excluded_brand_ids or [])]
                if prefs else [],
                content_restrictions=list(prefs.content_restrictions or []) if prefs else [],
                min_rate_inr=Decimal(prefs.min_rate_inr)
                if prefs and prefs.min_rate_inr is not None else None,
                max_campaigns_month=prefs.max_campaigns_month if prefs else None,
                is_paused=bool(prefs.is_paused) if prefs else False,
                availability=[Block(a.start_date, a.end_date, str(a.status), a.id)
                              for a in availability.get(profile.id, [])],
                posts=_post_facts(posts.get(profile.id, [])),
                deals=_deal_facts(deals.get(profile.id, [])),
                negotiations=_negotiation_facts(talks.get(profile.id, [])),
                language_shares=summary.get("language_shares"),
                categories=list(profile.categories or []),
                accepted_categories=list(prefs.accepted_categories or []) if prefs else [],
                content_summary=summary or None,
            ))
        return facts

    def run_for_campaign(self, campaign_id: UUID, *, persist: bool = True,
                         creator_ids: Sequence[UUID] | None = None,
                         today: date | None = None,
                         config: EligibilityConfig | None = None) -> EligibilityRun:
        """Evaluate the discoverable creators (or ``creator_ids``) against the campaign. With
        ``persist`` the campaign's eligibility_exclusions rows are replaced by the FAIL and
        REVIEW rows of this run."""
        facts = self.campaign_facts([campaign_id], today=today)
        if campaign_id not in facts:
            raise EligibilityV4Error("Campaign not found.")
        campaign = facts[campaign_id]
        run = evaluate_all(self.creator_facts([campaign], creator_ids=creator_ids), campaign,
                           config or self.config, self.config_sha256)
        if persist:
            self._matches.replace_exclusions(campaign_id, exclusion_rows(run))
            self._db.commit()
        logger.info("eligibility-v4 %s: %s", campaign_id, run.status_counts())
        return run
