"""The reciprocal discovery pipeline, both directions (Matching v3.1, Phase 7).

Layer rule (Build Manual §3.1): the only service that touches ML, AI and repositories at once.

- ``generate_for_campaign``: score every discoverable creator for one campaign and replace the
  campaign's BRAND_TO_CREATOR set (its top eligible creators with their evidence, and the
  summary: counts, best scores, the compact FAIL / REVIEW list) in one transaction (0020).
- ``refresh_for_creator``: score one creator against every live campaign and replace her
  CREATOR_TO_BRAND set (her top campaigns).
- Reads: the recommendation page (totals over the full set), exclusions with a recovery
  suggestion, the role-shaped match detail, the shortlist check, the Opportunities feed and the
  public brand page.

Every run has a fresh ``run_id``; the versions (both config SHA-256s, the encoder revision, ...)
are in match_runs once per run (older rows: in each row's components). A stored set is *stale* when an input it was computed from is newer
(design §8); reads report it and never recompute on their own.

INFO notes are information, never flags. OAuth is a "verified" badge only. Brand-only numbers
(budget, stretch limit, the brand's weighting) are not shown in the creator's view.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.content_types import current_content_types, rate_card_key
from app.core.matching.config import MatchingConfig
from app.core.profiling import span
from app.core.taxonomy.normalise import display_name, normalise_category
from app.models.enums import CampaignStatus, DataProvenance
from app.models.match_evidence import MatchEvidence
from app.models.match_run import MatchCampaignSummary
from app.models.match_score import MatchScore
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import BRAND_TO_CREATOR, CREATOR_TO_BRAND, MatchRepository
from app.schemas.discovery import (
    BrandCampaign,
    BrandPublic,
    CampaignSummary,
    CreatorBrandView,
    CreatorSnapshot,
    EvidenceOut,
    ExclusionPage,
    ExclusionRow,
    GateBadge,
    GenerateCounts,
    GenerateResult,
    MatchDetail,
    MatchTerms,
    Neighbour,
    OpportunitiesV2,
    PriceLine,
    PriceSummary,
    RecommendationPage,
    RecommendationRow,
    RecoverySuggestion,
    RefreshResult,
    ReviewReason,
    ShortlistCheckOut,
    Staleness,
    SuggestionsOut,
)
from app.schemas.matching import PairResult
from app.schemas.search import OpportunityDecision, OpportunityHit, OpportunitySideScore
from app.services import eligibility_v4 as rules
from app.services import match_storage as storage
from app.services.budget_policy import shortlist_total
from app.services.matching_config import active_matching_config
from app.services.pair_engine import EVIDENCE_NAMESPACE
from app.services.pair_scoring import PairScoringService, ScoringTimeout

logger = logging.getLogger(__name__)

# Live answers for pairs that are not stored (E02 / E04 / B11 "why not", E03 details), reused for
# MATCHING_LIVE_CACHE_SECONDS in this process. Keyed by the config SHA-256s, so a new config is
# never answered from an old entry.
_LIVE: dict[tuple, tuple[float, Any]] = {}
LIVE_ENTRIES = 512


def _live_cached(key: tuple, compute, ttl: int | None = None):
    ttl = settings.matching_live_cache_seconds if ttl is None else ttl
    now = time.monotonic()
    hit = _LIVE.get(key)
    if ttl > 0 and hit is not None and now - hit[0] < ttl:
        return hit[1]
    value = compute()
    if ttl > 0:
        if len(_LIVE) >= LIVE_ENTRIES:
            _LIVE.clear()
        _LIVE[key] = (now, value)
    return value


def clear_live_cache() -> None:
    _LIVE.clear()


@dataclass
class LivePair:
    """A pair scored on request (not stored): the attributes readers use from a stored row."""

    campaign_id: UUID
    creator_id: UUID
    direction: str
    eligibility_status: str
    brand_side_score: Decimal | None
    creator_side_score: Decimal | None
    reciprocal_score: Decimal | None
    components: dict[str, Any]
    computed_at: datetime
    final_rank: int | None = None
    id: UUID | None = None
    run_id: UUID | None = None



@dataclass(frozen=True)
class ExclusionEntry:
    """One FAIL / REVIEW of a campaign's stored exclusion list (detail filled in for a page)."""

    creator_id: UUID
    rule_code: str
    outcome: str
    detail: str | None = None


TOP_N = 20  # the recovery suggestion counts creators who would reach the top 20
# Rules a brand can relax for the recovery suggestion. A creator's own blocks (R6) and a signed
# exclusivity (R12) are hers, not the brand's to change.
RELAXABLE = ("BUDGET", "FOLLOWERS", "GEOGRAPHY", "CONTENT_TYPE", "PLATFORM", "LANGUAGE",
             "AVAILABILITY", "COMPETITOR")
PROVENANCE = {"oauth": DataProvenance.AUTHORIZED_API, "public": DataProvenance.PUBLIC_OBSERVABLE,
              "creator": DataProvenance.CREATOR_PROVIDED}
SOURCE = {v.value: k for k, v in PROVENANCE.items()}
STATUS = {"PASS": "eligible", "REVIEW_REQUIRED": "review"}
STORED = {"eligible": "PASS", "review": "REVIEW_REQUIRED"}
BUDGET_EVIDENCE = "Ask against the budget"  # brand-only: hidden in the creator's view


class DiscoveryError(Exception):
    pass


class DiscoveryNotFound(DiscoveryError):
    """Not found, or not the caller's: the API answers 404 either way, so nothing leaks."""


class DiscoveryRejected(DiscoveryError):
    """A campaign that cannot be matched yet (409, plain words)."""


# ---- helpers -------------------------------------------------------------------------------


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _score(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value)).quantize(Decimal("0.00001"))


def _number(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value)).quantize(Decimal("0.0001"))


def _float(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def _status(value: Any) -> str:
    return str(getattr(value, "value", value))


def opportunity_order(reciprocal: Decimal | float | None, coverage: Mapping[str, Any] | None,
                      campaign_id: UUID) -> tuple:
    """The one order of a creator's Opportunities (her Refresh and the batch alike): Sr
    descending (as stored, 5 places), then coverage descending, then campaign id."""
    sr = _score(float(reciprocal)) if reciprocal is not None else Decimal(0)
    cover = coverage or {}
    total = round(float(cover.get("brand") or 0.0) + float(cover.get("creator") or 0.0), 9)
    return (-sr, -total, str(campaign_id))


def evidence_db_id(direction: str, engine_id: str) -> UUID:
    """Stored evidence id: the engine's id is per pair, a stored row is per pair and direction."""
    return uuid.uuid5(EVIDENCE_NAMESPACE, f"{direction}:{engine_id}")


def components_for_storage(result: PairResult, direction: str) -> dict[str, Any]:
    """The components as JSON, with evidence ids pointing at the stored evidence rows."""
    data = result.components.model_dump(mode="json")
    for side in ("brand", "creator"):
        for feature in data.get(side) or []:
            feature["evidence_ids"] = [str(evidence_db_id(direction, i))
                                       for i in feature.get("evidence_ids") or []]
    for note in data.get("info") or []:
        if note.get("evidence_id"):
            note["evidence_id"] = str(evidence_db_id(direction, note["evidence_id"]))
    return data


def score_row(result: PairResult, direction: str, rank: int, computed_at: datetime) -> MatchScore:
    versions = result.components.versions
    return MatchScore(
        campaign_id=result.campaign_id, creator_id=result.creator_id, direction=direction,
        eligibility_status=result.eligibility_status,
        semantic_score=_score(result.semantic_score),
        brand_side_score=_score(result.brand_side_score),
        creator_side_score=_score(result.creator_side_score),
        reciprocal_score=_score(result.reciprocal_score),
        final_rank=rank,
        feature_version=versions.feature,
        model_version=versions.scoring,
        representation_version=versions.campaign_representation_version or None,
        scoring_profile=result.objective or "AWARENESS",
        components=components_for_storage(result, direction),
        computed_at=computed_at,
    )


def evidence_rows(result: PairResult, direction: str) -> list[MatchEvidence]:
    return [
        MatchEvidence(
            id=evidence_db_id(direction, item.id), kind=item.kind[:32], label=item.label[:120],
            value_text=item.value_text[:240] if item.value_text else None,
            value_numeric=_number(item.value_numeric),
            provenance=PROVENANCE.get(item.source or ""),
            source_table=item.source_table, source_id=item.source_id,
        )
        for item in result.evidence
    ]


NIL_UUID = "00000000-0000-0000-0000-000000000000"
LIVE_BUSY = "This match is taking too long to work out right now. Try again in a moment."


def _run_id_of(row: Any) -> str | None:
    """The run of a stored row: its run_id column (0020), else the versions in components."""
    run_id = getattr(row, "run_id", None)
    if run_id is not None:
        return str(run_id)
    return ((row.components or {}).get("versions") or {}).get("run_id")


def review_of(run: Any, creator_id: UUID) -> list[dict[str, Any]]:
    """The pair's REVIEW reasons as the old exclusion rows held them."""
    result = run.pairs.get(creator_id) if run is not None else None
    return [{"rule": o.code, "detail": o.detail} for o in (result.outcomes if result else ())
            if o.outcome == rules.Outcome.REVIEW]


def versions_of(scored: Any, config: MatchingConfig) -> dict[str, Any]:
    """The run's versions (match_runs): those of the first ranked pair, else the configs'."""
    ranked = scored.ranked
    if ranked:
        first = scored.full(ranked[0]) if getattr(scored, "lazy", False) else ranked[0]
        return first.components.versions.model_dump(mode="json")
    return {"rule_config_sha256": config.files["eligibility"].sha256,
            "scoring_config_sha256": config.files["scoring"].sha256,
            "run_id": scored.run_id}


@dataclass(frozen=True)
class CampaignPayload:
    """What a campaign's stored set needs besides the database (T5_WORKERS: a worker builds it,
    the main process writes it): the picks as (rank, full result, REVIEW reasons), the summary
    counts and top scores, and, unless a dry run, the exclusion list and the run's versions."""

    run_id: str
    picks: list[tuple[int, Any, list[dict[str, Any]]]]
    counts: dict[str, Any]
    top: Any
    exclusions: Any = None
    versions: dict[str, Any] | None = None


def campaign_payload(scored: Any, config: MatchingConfig, *, dry_run: bool) -> CampaignPayload:
    """The database-free part of writing one campaign's stored set."""
    picks = storage.campaign_selection(scored.ranked)
    if getattr(scored, "lazy", False):  # the stored rows need the full results
        picks = [(rank, scored.full(result)) for rank, result in picks]
    counts, top = storage.summary_counts(scored.run, scored.ranked, len(picks),
                                         fail=rules.Outcome.FAIL, review=rules.Outcome.REVIEW)
    exclusions = versions = None
    if not dry_run:
        flagged = {creator_id: [(o.code, o.outcome.value) for o in result.flagged()]
                   for creator_id, result in scored.run.pairs.items()}
        exclusions = storage.exclusion_list(flagged)
        versions = versions_of(scored, config)
    return CampaignPayload(str(scored.run_id),
                           [(rank, r, review_of(scored.run, r.creator_id)) for rank, r in picks],
                           counts, top, exclusions, versions)


def creator_top_key(item: tuple) -> tuple:
    """Opportunities order for a CreatorTops item: ("new", PairResult, review) or ("old", row)."""
    if item[0] == "new":
        result = item[1]
        coverage = result.components.coverage
        return opportunity_order(result.reciprocal_score,
                                 coverage.model_dump() if coverage else None, result.campaign_id)
    row = item[1]
    return opportunity_order(row.reciprocal_score, (row.components or {}).get("coverage"),
                             row.campaign_id)


def verified_from(evidence: Iterable[Any]) -> bool:
    """An OAuth-connected account is behind the numbers (a badge, never a score)."""
    for item in evidence:
        source = getattr(item, "source", None)
        if source is None:
            source = SOURCE.get(_status(getattr(item, "provenance", None) or ""))
        if item.kind in ("ACCOUNT", "REACH") and source == "oauth":
            return True
    return False


# Plain words for a strong score feature, per reader: E01 (brand) and B11 (creator).
REASON_PHRASES: dict[str, dict[str, str]] = {
    "brand": {
        "content_fit": "posts close to your brief",
        "category_fit": "works in your campaign's categories",
        "reach_fit": "audience size suits the campaign",
        "engagement": "strong engagement",
        "cluster_engagement": "strong engagement on matching posts",
        "authenticity": "mostly organic posts",
        "budget_fit": "rate within your budget",
    },
    "creator": {
        "category_pref": "in a category you prefer",
        "pay_fit": "pays your rate or more",
        "deal_model_fit": "a deal type you accept",
        "rules_fit": "content rules you can follow",
        "values_fit": "a brand that fits your values",
        "workload_fit": "fits your current workload",
    },
}
STRONG_FEATURE = 0.6  # a feature at or above this, with evidence, counts as a reason
MAX_REASONS = 2


def short_reason(components: Mapping[str, Any], review: Sequence[ReviewReason],
                 side: str = "brand") -> str:
    """One plain line for the list, for the reader's side ("brand": E01, "creator": B11): the
    first thing to check, else the strongest scored features that had evidence."""
    if review:
        first = review[0]
        return f"Check {first.rule.lower().replace('_', ' ')}: {first.detail or 'review'}"[:200]
    phrases = REASON_PHRASES[side]
    strong = sorted(
        (f for f in components.get(side) or []
         if f.get("confidence") and f.get("name") in phrases
         and (f.get("value") or 0.0) >= STRONG_FEATURE),
        key=lambda f: f.get("contribution") or 0.0, reverse=True)
    if not strong:
        return "Scored mostly on neutral values (little evidence yet)"
    line = " and ".join(phrases[f["name"]] for f in strong[:MAX_REASONS])
    return line[0].upper() + line[1:]


def recommendation_row(*, campaign_id: UUID, creator_id: UUID, creator_name: str | None,
                       rank: int | None, eligibility_status: str, sb: float, sc: float,
                       sr: float, components: Mapping[str, Any], review: list[ReviewReason],
                       verified: bool, creator: CreatorSnapshot | None = None,
                       position: int | None = None,
                       reason_side: str = "brand") -> RecommendationRow:
    gate = components.get("gate") or {}
    price = components.get("price") or {}
    below = gate.get("state") == "BELOW"
    return RecommendationRow(
        campaign_id=campaign_id, creator_id=creator_id, creator_name=creator_name, rank=rank,
        position=position, status=STATUS[eligibility_status], brand_side_score=sb, creator_side_score=sc,
        reciprocal_score=sr,
        gate=GateBadge(state=gate.get("state", "PASS"),
                       badge="Unlikely to accept" if below else None),
        price=PriceSummary(band=price.get("band"), ask=price.get("ask"),
                           budget=price.get("budget"), limit=price.get("limit"),
                           overrun_inr=price.get("overrun_inr"),
                           overrun_pct=price.get("overrun_pct")),
        coverage=dict(components.get("coverage") or {}),
        reason=short_reason(components, review, reason_side),
        review_reasons=review, info=list(components.get("info") or []), verified=verified,
        creator=creator,
    )


def review_reasons_from(result: rules.PairResult | None) -> list[ReviewReason]:
    if result is None:
        return []
    return [ReviewReason(rule=o.code, detail=o.detail) for o in result.outcomes
            if o.outcome == rules.Outcome.REVIEW]


def features(components: Mapping[str, Any], sides: Sequence[str]) -> dict[str, float]:
    return {f"{side}.{f['name']}": float(f["value"])
            for side in sides for f in components.get(side) or []}


# ---- the service ---------------------------------------------------------------------------


class DiscoveryService:
    def __init__(self, db: Session, config: MatchingConfig | None = None) -> None:
        self._db = db
        # The active match_ranker weights (else scoring-v1); a given config wins (tests, eval).
        self._config = config or active_matching_config(db)
        self._scoring = PairScoringService(db, self._config)
        self._matches = MatchRepository(db)
        self._campaigns = CampaignRepository(db)
        self._creators = CreatorRepository(db)
        self._brands = BrandRepository(db)

    # ---- ownership ------------------------------------------------------------------------

    def _own_campaign(self, campaign_id: UUID, actor: User | None):
        campaign = self._campaigns.get(campaign_id)
        brand = self._brands.get_by_user(actor.id) if actor is not None else None
        if campaign is None or brand is None or campaign.brand_profile_id != brand.id:
            raise DiscoveryNotFound("Campaign not found.")
        return campaign

    def _creator_of(self, actor: User):
        profile = self._creators.get_by_user(actor.id)
        if profile is None:
            raise DiscoveryNotFound("Create your creator profile to see opportunities.")
        return profile

    def _snapshots(self, creator_ids: Sequence[UUID], platforms: Sequence[str] | None
                   ) -> dict[UUID, CreatorSnapshot]:
        """City, languages, platforms and the best account's numbers on the campaign's
        platforms (any platform when it names none), for the E01 evidence line."""
        ids = list(creator_ids)
        profiles = self._matches.creators(ids)
        accounts = self._matches.accounts_for(ids, now=datetime.now(UTC))
        wanted = {str(p).upper() for p in platforms or []}
        out = {}
        for creator_id, profile in profiles.items():
            facts = accounts.get(creator_id, [])
            best = None
            for fact in facts:
                platform = _status(fact.account.platform).upper()
                followers = fact.snapshot.followers if fact.snapshot else None
                if followers is None or (wanted and platform not in wanted):
                    continue
                if best is None or followers > best.snapshot.followers:
                    best = fact
            rate = best.snapshot.engagement_rate if best else None
            out[creator_id] = CreatorSnapshot(
                city=profile.city, languages=list(profile.languages or []),
                platforms=sorted({_status(f.account.platform).upper() for f in facts}),
                followers=best.snapshot.followers if best else None,
                engagement_rate=float(rate) if rate is not None else None,
                as_of=best.snapshot.captured_at if best else None)
        return out

    def creator_brand_view(self, campaign_id: UUID, creator_id: UUID, actor: User
                           ) -> CreatorBrandView:
        """E04 for the campaign's owner: a creator in the campaign's stored set (ranked or left
        out), with public facts only."""
        campaign = self._own_campaign(campaign_id, actor)
        rows = self._matches.scores_for(direction=BRAND_TO_CREATOR, campaign_id=campaign_id,
                                        creator_ids=[creator_id])
        live = None
        if self._summary(campaign_id) is not None:
            # 0020: a creator outside the stored top is checked live by the same rules and, when
            # they let her through, scored live (never stored, no rank).
            fails = [] if rows else [
                r for r in self._live_exclusions_for(campaign_id, creator_id)
                if r.outcome == "FAIL"]
            if not rows and not fails:
                found = self._live_pair(campaign_id, creator_id, BRAND_TO_CREATOR,
                                        deadline=self._deadline())
                live = found[0] if found else None
        else:
            fails, _ = self._matches.exclusions_for(campaign_id=campaign_id,
                                                    creator_ids=[creator_id], outcome="FAIL")
        profile = self._matches.creators([creator_id]).get(creator_id)
        if profile is None or (not rows and not fails and live is None):
            raise DiscoveryNotFound("This creator is not in the campaign's list.")
        row = rows[0] if rows else live
        components = (row.components or {}) if row else {}
        price = components.get("price") or {}
        accounts = self._matches.accounts_for([creator_id], now=datetime.now(UTC)).get(
            creator_id, [])
        prefs = self._creators.preferences_for([creator_id]).get(creator_id)
        start, end = campaign.starts_on, campaign.ends_on
        blocked = [
            {"starts_on": b.start_date.isoformat(), "ends_on": b.end_date.isoformat(),
             "status": _status(b.status)}
            for b in self._creators.availability_for([creator_id]).get(creator_id, [])
            if _status(b.status) != "AVAILABLE" and start and end
            and b.start_date <= end and b.end_date >= start]
        requirements = self._campaigns.get_requirements(campaign_id)
        refs = [normalise_category(c) for c in profile.categories or []]
        return CreatorBrandView(
            creator_id=creator_id, campaign_id=campaign_id, campaign_title=campaign.title,
            display_name=profile.display_name, headline=profile.headline, city=profile.city,
            languages=list(profile.languages or []),
            categories=[display_name(r.subcategory_id or r.category_id) for r in refs
                        if r is not None and not r.needs_confirmation],
            content_topics=list(profile.content_topics or []),
            content_formats=[_status(f) for f in profile.content_formats or []],
            verified=any(f.verified for f in accounts),
            accounts=[{
                "platform": _status(f.account.platform), "handle": f.account.handle,
                "verified": bool(f.verified),
                "followers": f.snapshot.followers if f.snapshot else None,
                "median_views": float(f.snapshot.median_views)
                if f.snapshot and f.snapshot.median_views is not None else None,
                "engagement_rate": float(f.snapshot.engagement_rate)
                if f.snapshot and f.snapshot.engagement_rate is not None else None,
                "posts_sampled": f.snapshot.sample_size if f.snapshot else None,
                "as_of": f.snapshot.captured_at if f.snapshot else None}
                for f in accounts],
            rates=[{"platform": _status(r.platform), "content_type": _status(r.content_type),
                    "label": r.label, "amount": float(r.rate_amount),
                    "negotiable": bool(r.is_negotiable)}
                   for r in self._creators.active_rates_for([creator_id]).get(creator_id, [])],
            deliverables=_deliverable_lines(requirements),
            price=PriceSummary(band=price.get("band"), ask=price.get("ask"),
                               budget=price.get("budget"), limit=price.get("limit"),
                               overrun_inr=price.get("overrun_inr"),
                               overrun_pct=price.get("overrun_pct")),
            starts_on=start, ends_on=end, blocked=blocked,
            max_campaigns_month=prefs.max_campaigns_month if prefs else None,
            responds_within_hours=prefs.responds_within_hours if prefs else None,
            content_restrictions=list(prefs.content_restrictions or []) if prefs else [],
            values_statement=prefs.values_statement if prefs else None,
            recent_posts=[{
                "published_at": p.published_at, "media_type": _status(p.media_type)
                if p.media_type else None, "caption": (p.caption or "")[:140],
                "views": p.view_count, "likes": p.like_count,
                "sponsored": _status(p.organic_or_sponsored).upper() != "ORGANIC",
                "brand": p.brand_entity}
                for p in self._matches.recent_posts(creator_id)],
            rank=row.final_rank if row else None,
            status=STATUS[_status(row.eligibility_status)] if row else None,
            reciprocal_score=float(row.reciprocal_score) if row else None,
            review_reasons=self._review_rows(campaign_id, [creator_id], rows=rows).get(
                creator_id, []),
            excluded_by=sorted({f.rule_code for f in fails}))

    def _campaign_summary(self, campaign) -> CampaignSummary:
        requirements = self._campaigns.get_requirements(campaign.id)
        return CampaignSummary(
            id=campaign.id, title=campaign.title, status=_status(campaign.status),
            deliverables=list(requirements.deliverables or []) if requirements else [],
            budget_min=float(campaign.budget_min) if campaign.budget_min is not None else None,
            budget_max=float(campaign.budget_max) if campaign.budget_max is not None else None,
            confirmed_at=requirements.confirmed_at if requirements else None)

    def _price_lines(self, creator_id: UUID, deliverables: Sequence[Mapping[str, Any]]
                     ) -> list[PriceLine]:
        """Each deliverable at the creator's own active rate (the lowest when several)."""
        rates: dict[tuple[str, str], float] = {}  # (platform, content type) -> lowest rate
        for item in self._creators.active_rates_for([creator_id]).get(creator_id, []):
            key = (_status(item.platform).upper(), _status(item.content_type).upper())
            amount = float(item.rate_amount)
            rates[key] = min(amount, rates.get(key, amount))
        lines = []
        for line in deliverables:
            kind = str(line.get("content_type", "")).upper()  # e.g. INSTAGRAM_REEL
            count = int(line.get("count") or 1)
            rate = rates.get(rate_card_key(kind))
            lines.append(PriceLine(content_type=kind, count=count, rate=rate,
                                   total=rate * count if rate is not None else None))
        return lines

    def _names(self, creator_ids: Sequence[UUID]) -> dict[UUID, str]:
        return {i: p.display_name for i, p in self._matches.creators(list(creator_ids)).items()}

    # ---- the stored set (0020_match_storage_slim) -----------------------------------------

    def _shas(self) -> tuple[str, str]:
        return (self._config.files["eligibility"].sha256, self._config.files["scoring"].sha256)

    @staticmethod
    def _review_of(run: Any, creator_id: UUID) -> list[dict[str, Any]]:
        """The pair's REVIEW reasons as the old exclusion rows held them."""
        return review_of(run, creator_id)

    def _versions(self, scored: Any) -> dict[str, Any]:
        return versions_of(scored, self._config)

    def _stored_rows(self, picks: Sequence[tuple[Any, str, int | None, list[dict[str, Any]]]],
                     computed_at: datetime, run_id: UUID) -> list[MatchScore]:
        """Rows in the 0020 format for (result, direction, rank, review) picks: the evidence as
        one compact list and the REVIEW reasons in components, both in the order the database
        returned them before (kind, label, id / rule code, under its collation)."""
        evidence = [evidence_rows(result, direction) for result, direction, _, _ in picks]
        keys = [(i, e.kind, e.label, str(e.id)) for i, items in enumerate(evidence) for e in items]
        flat = [e for items in evidence for e in items]
        ordered: list[list[Any]] = [[] for _ in picks]
        for pos in self._matches.db_order(keys):
            ordered[keys[pos][0]].append(flat[pos])
        rkeys = [(i, r["rule"], "", NIL_UUID) for i, pick in enumerate(picks) for r in pick[3]]
        rflat = [r for pick in picks for r in pick[3]]
        reviews: list[list[dict[str, Any]]] = [[] for _ in picks]
        for pos in self._matches.db_order(rkeys):
            reviews[rkeys[pos][0]].append(rflat[pos])
        rows = []
        for i, (result, direction, rank, _) in enumerate(picks):
            row = score_row(result, direction, rank, computed_at)
            row.components = storage.slim_components(row.components, reviews[i])
            row.evidence = storage.evidence_json(ordered[i])
            row.run_id = run_id
            rows.append(row)
        return rows

    def _write_campaign(self, campaign_id: UUID, scored: Any, computed_at: datetime, *,
                        dry_run: bool) -> tuple[list[tuple[int, Any]], dict[str, int]]:
        """The campaign's stored set: its top ELIGIBLE creators (BRAND_TO_CREATOR, with their
        full-ranking ranks), the run's versions once and the campaign summary. Old evidence and
        exclusion rows of the campaign are deleted. Never commits."""
        return self.put_campaign(campaign_id, campaign_payload(scored, self._config,
                                                               dry_run=dry_run),
                                 computed_at, dry_run=dry_run)

    def put_campaign(self, campaign_id: UUID, payload: CampaignPayload, computed_at: datetime,
                     *, dry_run: bool) -> tuple[list[tuple[int, Any]], dict[str, int]]:
        """The database part of _write_campaign (T5_WORKERS: run by the one writer, the main
        process, for a payload a worker built): the stored rows in the database's order, then,
        unless a dry run, the run's versions, the scores and the summary. Never commits."""
        run_id = UUID(payload.run_id)
        rows = self._stored_rows([(r, BRAND_TO_CREATOR, rank, review)
                                  for rank, r, review in payload.picks], computed_at, run_id)
        written = {"scores": len(rows), "evidence": sum(len(r.evidence) for r in rows),
                   "exclusions": 0, "summaries": 1}
        if not dry_run:
            self._matches.put_run(run_id, payload.versions)
            self._matches.replace_scores(campaign_id=campaign_id, direction=BRAND_TO_CREATOR,
                                         scores=rows)
            self._matches.replace_summary(MatchCampaignSummary(
                campaign_id=campaign_id, run_id=run_id, computed_at=computed_at,
                counts=payload.counts, top_scores=payload.top, exclusions=payload.exclusions))
        return [(rank, r) for rank, r, _ in payload.picks], written

    def write_creator_tops(self, tops: storage.CreatorTops, campaign_ids: Sequence[UUID], *,
                           run_id: str, dry_run: bool = False,
                           today: date | None = None) -> dict[str, int]:
        """Each creator's top campaigns (CREATOR_TO_BRAND, ranks 1..N in Opportunities order)
        from a batch over ``campaign_ids``. Her stored rows on other LIVE campaigns (the
        generate-all rule as of ``today``) compete for the same places, so she never has more
        than MATCHING_STORE_PER_CREATOR rows. Rows on campaigns that are no longer live (ended,
        paused, hidden) never keep a place: they are deleted for every creator, and a creator who
        loses one has her remaining rows ranked again, so B11 does not empty as campaigns end
        (A1, 30 Nov 2026). BRAND_TO_CREATOR rows are never touched."""
        computed_at = datetime.now(UTC)
        today = today or computed_at.date()
        live = {c.id for c in self._campaigns.list_opportunity_candidates(today)}
        stale = self._matches.creator_rows_outside(live | set(campaign_ids))
        creators = list(dict.fromkeys([*tops.creators(), *(c for _, c in stale)]))
        existing = [row for row in self._matches.creator_rows_elsewhere(creators, campaign_ids)
                    if row.campaign_id in live]
        for row in existing:
            tops.add(row.creator_id, ("old", row))
        picks, ranks = [], {}
        for creator_id in tops.creators():
            for rank, item in enumerate(tops.top(creator_id), 1):
                if item[0] == "new":
                    picks.append((item[1], CREATOR_TO_BRAND, rank, item[2]))
                else:
                    ranks[item[1].id] = rank
        dropped = [r.id for r in existing if r.id not in ranks]
        not_live = [row_id for row_id, _ in stale]
        rows = self._stored_rows(picks, computed_at, UUID(str(run_id)))
        if not dry_run:
            try:
                self._matches.replace_creator_tops(campaign_ids=list(campaign_ids),
                                                   drop_ids=[*dropped, *not_live], scores=rows,
                                                   ranks=ranks)
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return {"creator_rows": len(rows) + len(ranks), "written": len(rows),
                "kept": len(ranks), "dropped": len(dropped), "not_live_dropped": len(not_live),
                "evidence": sum(len(r.evidence) for r in rows)}

    def use_run_facts_cache(self) -> None:
        """generate-all only (T5_FACTS_ONCE): this service's runs reuse the campaign-independent
        creator facts across campaigns. A request-scoped service never calls this."""
        self._scoring.use_run_facts_cache()

    def use_run_inputs_cache(self) -> None:
        """generate-all only (T5_INPUTS_ONCE): creator vectors, content signals and pools once
        per run. A request-scoped service never calls this."""
        self._scoring.use_run_inputs_cache()

    def purge_ended(self, *, days: int, today: date | None = None,
                    dry_run: bool = False) -> dict[str, int]:
        """Remove stored rows of campaigns that ended more than ``days`` days ago
        (MATCHING_KEEP_ENDED_DAYS; 0 = keep forever, nothing happens)."""
        if days <= 0:
            return {"scores": 0, "summaries": 0}
        today = today or datetime.now(UTC).date()
        try:
            counts = self._matches.purge_ended_campaigns(today - timedelta(days=days),
                                                         dry_run=dry_run)
            if not dry_run:
                self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return counts

    def new_creator_tops(self) -> storage.CreatorTops:
        return storage.CreatorTops(creator_top_key)

    # ---- live answers for pairs that are not stored ---------------------------------------

    def _summary(self, campaign_id: UUID) -> MatchCampaignSummary | None:
        return self._matches.summary_for(campaign_id)

    def _live_run(self, campaign_id: UUID, creator_ids: Sequence[UUID] | None = None):
        """The rules alone for the campaign (or these creators), or None if it can't be matched."""
        key = ("run", campaign_id, tuple(sorted(creator_ids)) if creator_ids is not None
               else None, self._shas())

        def compute():
            try:
                return self._scoring.eligibility_run(campaign_id, creator_ids=creator_ids)
            except (rules.EligibilityV4Error, KeyError):
                return None
        return _live_cached(key, compute)

    def _live_creator_runs(self, creator_id: UUID, campaign_ids: Sequence[UUID]) -> dict:
        key = ("creator", creator_id, tuple(sorted(campaign_ids)), self._shas())
        return _live_cached(key, lambda: self._scoring.creator_eligibility(creator_id,
                                                                           campaign_ids))

    def _campaign_exclusions(self, campaign_id: UUID,
                             summary: MatchCampaignSummary) -> list[ExclusionEntry]:
        """The campaign's FAIL / REVIEW pairs from its summary (no detail text), in the old
        eligibility_exclusions order (rule_code, outcome, creator_id). A summary without the
        list falls back to the live rules."""
        if summary.exclusions is None:
            return [ExclusionEntry(r.creator_id, r.rule_code, r.outcome, r.detail)
                    for r in self._live_exclusions(campaign_id)]
        key = ("excl", campaign_id, summary.run_id, summary.computed_at)

        def compute():
            entries = storage.exclusion_entries(summary.exclusions)
            order = self._matches.db_order([(0, code, outcome, str(creator_id))
                                            for creator_id, code, outcome in entries])
            return [ExclusionEntry(*entries[i]) for i in order]
        return _live_cached(key, compute)

    def _with_details(self, campaign_id: UUID,
                      rows: Sequence[ExclusionEntry]) -> list[ExclusionEntry]:
        """The detail text (the rule's reason and threshold) of the rows on one page, live from
        the same rules for those creators only."""
        missing = list(dict.fromkeys(r.creator_id for r in rows if r.detail is None))
        if not missing:
            return list(rows)
        run = self._live_run(campaign_id, missing)
        details = ({(r.creator_id, r.rule_code, r.outcome): r.detail
                    for r in rules.exclusion_rows(run)} if run is not None else {})
        return [r if r.detail is not None
                else replace(r, detail=details.get((r.creator_id, r.rule_code, r.outcome)))
                for r in rows]

    def _live_exclusions(self, campaign_id: UUID) -> list[Any]:
        """The campaign's FAIL / REVIEW rows as the old eligibility_exclusions held them, in its
        (rule_code, outcome, creator_id) order."""
        run = self._live_run(campaign_id)
        rows = rules.exclusion_rows(run) if run is not None else []
        order = self._matches.db_order([(0, r.rule_code, r.outcome, str(r.creator_id))
                                        for r in rows])
        return [rows[i] for i in order]

    def _live_pair(self, campaign_id: UUID, creator_id: UUID, direction: str, *,
                   deadline: float | None = None) -> tuple[LivePair, list[Any]] | None:
        """One pair scored on request with the same code as a run (never stored), or None when
        the rules exclude it. Raises ScoringTimeout past ``deadline``."""
        summary = self._summary(campaign_id)
        key = ("pair", campaign_id, creator_id, direction, self._shas(),
               summary.run_id if summary is not None else None)

        def compute():
            try:
                scored = self._scoring.score_campaign(campaign_id, creator_ids=[creator_id],
                                                      deadline=deadline)
            except (rules.EligibilityV4Error, KeyError):
                return None
            except ScoringTimeout as exc:
                raise DiscoveryRejected(LIVE_BUSY) from exc
            result = next((r for r in scored.ranked if r.creator_id == creator_id), None)
            if result is None:
                return None
            items = evidence_rows(result, direction)
            order = self._matches.db_order([(0, e.kind, e.label, str(e.id)) for e in items])
            pair = LivePair(
                campaign_id=campaign_id, creator_id=creator_id, direction=direction,
                eligibility_status=result.eligibility_status,
                brand_side_score=_score(result.brand_side_score),
                creator_side_score=_score(result.creator_side_score),
                reciprocal_score=_score(result.reciprocal_score),
                components=components_for_storage(result, direction),
                computed_at=datetime.now(UTC))
            return pair, [items[i] for i in order], self._review_of(scored.run, creator_id)
        found = _live_cached(key, compute, ttl=settings.matching_pair_cache_seconds)
        return None if found is None else (found[0], found[1])

    @staticmethod
    def _deadline() -> float:
        return time.monotonic() + float(settings.matching_generate_timeout_seconds)

    def _live_exclusions_for(self, campaign_id: UUID, creator_id: UUID) -> list[Any]:
        run = self._live_run(campaign_id, [creator_id])
        return rules.exclusion_rows(run) if run is not None else []

    def _live_review(self, campaign_id: UUID, creator_id: UUID) -> list[ReviewReason]:
        run = self._live_run(campaign_id, [creator_id])
        reasons = self._review_of(run, creator_id)
        order = self._matches.db_order([(0, r["rule"], "", NIL_UUID) for r in reasons])
        return [ReviewReason(rule=reasons[i]["rule"], detail=reasons[i]["detail"])
                for i in order]

    def _components(self, row: Any) -> dict[str, Any]:
        """A row's components as readers knew them (versions back in from match_runs)."""
        components = row.components or {}
        if "versions" in components or getattr(row, "run_id", None) is None:
            return storage.full_components(components, None)
        versions = self._matches.runs_for([row.run_id]).get(row.run_id)
        return storage.full_components(components, versions)

    # ---- generate (Discover) --------------------------------------------------------------

    def generate_for_campaign(self, campaign_id: UUID, actor: User | None, *,
                              dry_run: bool = False, today: date | None = None,
                              check_owner: bool = True,
                              deadline: float | None = None) -> GenerateResult:
        """S0-S6 for one campaign. With ``dry_run`` nothing is written: the counts say what
        would be written. Past ``deadline`` (time.monotonic) it raises ScoringTimeout before
        writing anything."""
        if check_owner:
            self._own_campaign(campaign_id, actor)
        try:
            scored = self._scoring.score_campaign(campaign_id, today=today, deadline=deadline)
        except rules.EligibilityV4Error as exc:
            raise DiscoveryRejected(str(exc)) from exc
        if deadline is not None and time.monotonic() > deadline:
            raise ScoringTimeout("scoring finished after the deadline; nothing written")
        computed_at = datetime.now(UTC)
        ranked = scored.ranked
        # The same rule as the batch: only the top MATCHING_STORE_PER_CAMPAIGN ELIGIBLE creators
        # are stored, so publishing or regenerating a campaign never grows the set.
        try:
            picks, written = self._write_campaign(campaign_id, scored, computed_at,
                                                  dry_run=dry_run)
            if not dry_run:
                self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        status = scored.run.status_counts()
        outcomes = [o for r in scored.run.pairs.values() for o in r.outcomes]
        first = picks[:TOP_N]
        names = self._names([r.creator_id for _, r in first])
        items = [
            recommendation_row(
                campaign_id=campaign_id, creator_id=r.creator_id,
                creator_name=names.get(r.creator_id), rank=rank,
                eligibility_status=r.eligibility_status, sb=r.brand_side_score,
                sc=r.creator_side_score, sr=r.reciprocal_score,
                components=r.components.model_dump(mode="json"),
                review=review_reasons_from(scored.run.pairs.get(r.creator_id)),
                verified=verified_from(r.evidence), position=i + 1)
            for i, (rank, r) in enumerate(first)
        ]
        return GenerateResult(
            campaign_id=campaign_id, run_id=scored.run_id, dry_run=dry_run,
            counts=GenerateCounts(
                candidates=len(scored.run.pairs), eligible=status["ELIGIBLE"],
                review=status["REVIEW"], excluded=status["EXCLUDED"],
                excluded_by_rule=dict(Counter(o.code for o in outcomes
                                              if o.outcome == rules.Outcome.FAIL)),
                review_by_rule=dict(Counter(o.code for o in outcomes
                                            if o.outcome == rules.Outcome.REVIEW)),
                written=written),
            versions=(ranked[0].components.versions.model_dump(mode="json") if ranked else {
                "rule_config_sha256": self._config.files["eligibility"].sha256,
                "scoring_config_sha256": self._config.files["scoring"].sha256,
                "run_id": scored.run_id}),
            first_page=RecommendationPage(
                campaign_id=campaign_id, status="all", total=len(picks),
                totals={"eligible": status["ELIGIBLE"], "review": status["REVIEW"],
                        "excluded": status["EXCLUDED"]},
                listed={"eligible": len(picks), "review": 0},
                limit=TOP_N, offset=0, items=items,
                staleness=Staleness(stale=dry_run, reasons=["dry_run"] if dry_run else [],
                                    computed_at=None if dry_run else computed_at),
                run_id=scored.run_id),
        )

    def clear_campaign_set(self, campaign_id: UUID) -> None:
        """Remove the campaign's stored set (scores, evidence, exclusions): reads then report
        "not_generated" instead of an out-of-date ranking."""
        self._matches.replace_scores(campaign_id=campaign_id, direction=BRAND_TO_CREATOR,
                                     scores=[])
        self._matches.delete_summary(campaign_id)
        self._db.commit()

    # ---- batch: both directions -----------------------------------------------------------

    def generate_both(self, campaign_id: UUID, *, run_id: str, today: date | None = None,
                      dry_run: bool = True,
                      tops: storage.CreatorTops | None = None) -> dict[str, Any]:
        """Score every pair of one campaign once: write the campaign's stored set (its top
        ELIGIBLE creators and the summary) in one transaction, and offer every scored pair to
        ``tops``, from which ``write_creator_tops`` writes each creator's top campaigns after the
        batch (CREATOR_TO_BRAND)."""
        try:
            # lazy: with T5_EVIDENCE_LAZY on, every pair's status and scores, and the full
            # result (components, evidence) only for the pairs this run may store.
            scored = self._scoring.score_campaign(campaign_id, today=today, run_id=run_id,
                                                  lazy=True)
        except rules.EligibilityV4Error as exc:
            raise DiscoveryRejected(str(exc)) from exc
        computed_at = datetime.now(UTC)
        try:
            _, written = self._write_campaign(campaign_id, scored, computed_at, dry_run=dry_run)
            if not dry_run:
                self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        if tops is not None:
            # timed (PIPELINE_TIMERS only): the offer to the creator tops, including the full
            # results that T5_EVIDENCE_LAZY builds here for the entries that enter a top
            with span("match.offer_tops") as sp:
                full = 0
                for result in scored.ranked:
                    item = ("new", result, self._review_of(scored.run, result.creator_id))
                    if getattr(scored, "lazy", False):
                        # a pair outside the creator's current top can never reach the final
                        # top (keys only get better); the full result is made for the others
                        if not tops.would_enter(result.creator_id, item):
                            continue
                        item = ("new", scored.full(result), item[2])
                        full += 1
                    tops.add(result.creator_id, item)
                if sp is not None:
                    sp.set(offered=len(scored.ranked), full_results=full)
        status = scored.run.status_counts()
        return {
            "candidates": len(scored.run.pairs), "eligible": status["ELIGIBLE"],
            "review": status["REVIEW"], "excluded": status["EXCLUDED"],
            "scores": written["scores"], "evidence": written["evidence"], "exclusions": 0,
        }

    def rerank_creators(self, campaign_ids: Sequence[UUID]) -> int:
        """Each creator's CREATOR_TO_BRAND ranks on these campaigns, in opportunity_order."""
        by_creator: dict[UUID, list[tuple]] = defaultdict(list)
        for row in self._matches.opportunity_rows(campaign_ids):
            by_creator[row[1]].append(row)
        ranks = {}
        for rows in by_creator.values():
            rows.sort(key=lambda r: opportunity_order(r[3], (r[4] or {}).get("coverage"), r[2]))
            ranks.update({r[0]: i for i, r in enumerate(rows, 1)})
        count = self._matches.set_final_ranks(ranks)
        self._db.commit()
        return count

    # ---- recommendations ------------------------------------------------------------------

    def _review_rows(self, campaign_id: UUID, creator_ids: Sequence[UUID],
                     rows: Sequence[Any] | None = None) -> dict[UUID, list[ReviewReason]]:
        """REVIEW reasons per creator: from the stored row (0020), else live from the rules
        when the campaign is in the 0020 format, else from the old exclusion rows."""
        out: dict[UUID, list[ReviewReason]] = defaultdict(list)
        stored = {r.creator_id: r for r in rows or []}
        new_format = self._summary(campaign_id) is not None
        legacy = []
        for creator_id in creator_ids:
            row = stored.get(creator_id)
            components = (row.components or {}) if row is not None else {}
            if "review" in components:
                out[creator_id] = [ReviewReason(rule=r["rule"], detail=r.get("detail"))
                                   for r in components["review"]]
            elif new_format and (row is None or getattr(row, "run_id", None) is not None):
                out[creator_id] = self._live_review(campaign_id, creator_id)
            else:
                legacy.append(creator_id)
        if legacy:
            found, _ = self._matches.exclusions_for(campaign_id=campaign_id, creator_ids=legacy,
                                                    outcome="REVIEW")
            for row in found:
                out[row.creator_id].append(ReviewReason(rule=row.rule_code, detail=row.detail))
        return out

    def _staleness(self, rows: Sequence[MatchScore],
                   changes: Mapping[str, datetime | None]) -> Staleness:
        if not rows:
            return Staleness(stale=True, reasons=["not_generated"])
        computed = min(_aware(r.computed_at) for r in rows)
        reasons = [name for name, when in changes.items()
                   if when is not None and _aware(when) > computed]
        versions = ((rows[0].components or {}).get("versions")
                    or self._matches.runs_for([getattr(rows[0], "run_id", None)]).get(
                        getattr(rows[0], "run_id", None)) or {})
        if (versions.get("rule_config_sha256") != self._config.files["eligibility"].sha256
                or versions.get("scoring_config_sha256")
                != self._config.files["scoring"].sha256):
            reasons.append("config")
        return Staleness(stale=bool(reasons), reasons=reasons, computed_at=computed)

    def staleness_for_campaign(self, campaign_id: UUID,
                               rows: Sequence[MatchScore] | None = None) -> Staleness:
        if rows is None:
            rows = self._matches.scores_for(direction=BRAND_TO_CREATOR, campaign_id=campaign_id)
        return self._staleness(rows, self._matches.latest_changes(campaign_ids=[campaign_id]))

    def recommendations(self, campaign_id: UUID, actor: User, *, status: str = "all",
                        limit: int = 20, offset: int = 0, price_band: str | None = None,
                        platform: str | None = None) -> RecommendationPage:
        """Filter (status, price band, platform), then page; totals over the full set."""
        self._own_campaign(campaign_id, actor)
        stored = STORED.get(status)
        page = self._matches.page_scores(campaign_id, BRAND_TO_CREATOR, stored, limit=limit,
                                         offset=offset)
        filtered_total = None
        if price_band or platform:
            rows = [r for r in self._matches.scores_for(direction=BRAND_TO_CREATOR,
                                                        campaign_id=campaign_id)
                    if stored is None or _status(r.eligibility_status) == stored]
            if price_band:
                rows = [r for r in rows
                        if ((r.components or {}).get("price") or {}).get("band") == price_band]
            if platform:
                on = self._matches.creators_on_platform([r.creator_id for r in rows], platform)
                rows = [r for r in rows if r.creator_id in on]
            filtered_total = len(rows)
            page = replace(page, rows=rows[offset:offset + limit])
        summary = self._summary(campaign_id)
        if summary is not None:  # 0020: the full run's counts (only the top creators are stored)
            totals = {"eligible": int(summary.counts.get("eligible", 0)),
                      "review": int(summary.counts.get("review", 0)),
                      "excluded": int(summary.counts.get("excluded", 0))}
        else:
            failed, _ = self._matches.exclusions_for(campaign_id=campaign_id, outcome="FAIL")
            totals = {"eligible": page.totals.get("PASS", 0),
                      "review": page.totals.get("REVIEW_REQUIRED", 0),
                      "excluded": len({row.creator_id for row in failed})}
        ids = [r.creator_id for r in page.rows]
        names = self._names(ids)
        campaign = self._campaigns.get(campaign_id)
        snapshots = self._snapshots(ids, campaign.preferred_platforms if campaign else None)
        review = self._review_rows(campaign_id, ids, rows=page.rows)
        evidence = self._matches.evidence_for([r.id for r in page.rows], rows=page.rows)
        items = [
            recommendation_row(
                campaign_id=campaign_id, creator_id=r.creator_id,
                creator_name=names.get(r.creator_id), rank=r.final_rank,
                eligibility_status=_status(r.eligibility_status),
                sb=float(r.brand_side_score), sc=float(r.creator_side_score),
                sr=float(r.reciprocal_score), components=r.components or {},
                review=review.get(r.creator_id, []),
                verified=verified_from(evidence.get(r.id, [])),
                creator=snapshots.get(r.creator_id), position=offset + i + 1)
            for i, r in enumerate(page.rows)
        ]
        all_rows = self._matches.scores_for(direction=BRAND_TO_CREATOR, campaign_id=campaign_id)
        run_id = _run_id_of(all_rows[0]) if all_rows else None
        return RecommendationPage(
            campaign_id=campaign_id, status=status, price_band=price_band, platform=platform,
            total=(filtered_total if filtered_total is not None
                   else page.totals.get(stored, 0) if stored else page.total),
            totals=totals,
            listed={"eligible": page.totals.get("PASS", 0),
                    "review": page.totals.get("REVIEW_REQUIRED", 0)},
            limit=limit, offset=offset, items=items,
            staleness=self.staleness_for_campaign(campaign_id, all_rows), run_id=run_id,
            campaign=self._campaign_summary(campaign) if campaign else None)

    # ---- exclusions (E03) -----------------------------------------------------------------

    def exclusions(self, campaign_id: UUID, actor: User, *, rule: str | None = None,
                   outcome: str | None = None, limit: int = 50, offset: int = 0,
                   suggest: bool = True) -> ExclusionPage:
        self._own_campaign(campaign_id, actor)
        summary = self._summary(campaign_id)
        if summary is not None:
            # 0020: who was left out by which rules, from the summary; the detail text of this
            # page's rows from the same rules.
            stored = self._campaign_exclusions(campaign_id, summary)
            chosen = [r for r in stored if (not rule or r.rule_code == rule)
                      and (not outcome or r.outcome == outcome)]
            rows = self._with_details(campaign_id, chosen[offset:offset + limit])
            total = len(chosen)
            counts: dict[str, dict[str, int]] = {}
            for row in stored:
                by = counts.setdefault(row.rule_code, {})
                by[row.outcome] = by.get(row.outcome, 0) + 1
        else:
            rows, total = self._matches.exclusions_for(campaign_id=campaign_id, rule=rule,
                                                       outcome=outcome, limit=limit,
                                                       offset=offset)
            counts = self._matches.exclusion_counts_by_outcome(campaign_id)
        names = self._names([r.creator_id for r in rows])
        suggestions = self.cached_recovery_suggestions(campaign_id) if suggest else []
        return ExclusionPage(
            campaign_id=campaign_id,
            counts=counts,
            total=total, limit=limit, offset=offset,
            items=[ExclusionRow(creator_id=r.creator_id, creator_name=names.get(r.creator_id),
                                rule=r.rule_code, outcome=r.outcome, detail=r.detail)
                   for r in rows],
            suggestion=suggestions[0] if suggestions else None, suggestions=suggestions)

    def suggestions(self, campaign_id: UUID, actor: User) -> SuggestionsOut:
        """E03's "what would one change recover" panel, split from the page so the counts and
        the list don't wait for the shadow scoring (A3)."""
        self._own_campaign(campaign_id, actor)
        return SuggestionsOut(campaign_id=campaign_id,
                              suggestions=self.cached_recovery_suggestions(campaign_id))

    def cached_recovery_suggestions(self, campaign_id: UUID) -> list[RecoverySuggestion]:
        """recovery_suggestions, computed once per stored run (MATCHING_SUGGESTIONS_CACHE_SECONDS);
        a new run (or a new config) has a new key, so an old answer is never reused for it. A
        campaign without a stored summary is not cached."""
        summary = self._summary(campaign_id)
        if summary is None:
            return self.recovery_suggestions(campaign_id)
        key = ("suggest", campaign_id, summary.run_id, summary.computed_at, self._shas())
        return _live_cached(key, lambda: self.recovery_suggestions(campaign_id),
                            ttl=settings.matching_suggestions_cache_seconds)

    def recovery_suggestions(self, campaign_id: UUID) -> list[RecoverySuggestion]:
        """For each hard rule a brand can relax: the creators excluded only by that rule, their
        shadow Sr computed in memory (never stored), and how many would reach the top 20."""
        summary = self._summary(campaign_id)
        if summary is not None:
            failed = [r for r in self._campaign_exclusions(campaign_id, summary)
                      if r.outcome == "FAIL"]
        else:
            failed, _ = self._matches.exclusions_for(campaign_id=campaign_id, outcome="FAIL")
        by_creator: dict[UUID, set[str]] = defaultdict(set)
        for row in failed:
            by_creator[row.creator_id].add(row.rule_code)
        only: dict[str, list[UUID]] = defaultdict(list)
        for creator_id, codes in by_creator.items():
            if len(codes) == 1 and next(iter(codes)) in RELAXABLE:
                only[next(iter(codes))].append(creator_id)
        if summary is not None:  # the full ranking's best scores (not only the stored ones)
            top = [float(s) for s in summary.top_scores or []]
        else:
            stored = self._matches.scores_for(direction=BRAND_TO_CREATOR,
                                              campaign_id=campaign_id)
            top = sorted((float(r.reciprocal_score) for r in stored
                          if r.reciprocal_score is not None), reverse=True)
        threshold = top[TOP_N - 1] if len(top) >= TOP_N else None
        room = TOP_N - len(top) if threshold is None else TOP_N
        shadows = self._shadow_rankings(campaign_id, only)
        suggestions = []
        for code, creator_ids in only.items():
            shadow = shadows[code]
            reaching = [r for r in shadow
                        if threshold is None or (r.reciprocal_score or 0.0) > threshold][:room]
            if not reaching:
                continue
            suggestions.append(RecoverySuggestion(
                rule=code, change=self._change_text(code, reaching),
                recovered_in_top=len(reaching), top_n=TOP_N,
                creators_excluded_only_by_rule=len(creator_ids)))
        suggestions.sort(key=lambda s: (-s.recovered_in_top, -s.creators_excluded_only_by_rule,
                                        s.rule))
        return suggestions

    def _shadow_rankings(self, campaign_id: UUID,
                         only: Mapping[str, list[UUID]]) -> dict[str, list[PairResult]]:
        """Each rule's creators (those excluded only by it) scored as if it did not exclude,
        in ranking order. PERF_EXCL_ONCE (Topic 8 E8): one score_campaign call for every rule;
        the groups are disjoint and a pair scores on its own, so each rule's list is the same
        as its own call gave, which reloaded the campaign and creator facts once per rule."""
        if not settings.perf_excl_once:
            return {code: self._scoring.score_campaign(campaign_id, creator_ids=ids,
                                                       relax_rule=code).ranked
                    for code, ids in only.items()}
        rule_of = {creator_id: code for code, ids in only.items() for creator_id in ids}
        shadows: dict[str, list[PairResult]] = {code: [] for code in only}
        if rule_of:
            ranked = self._scoring.score_campaign(campaign_id, creator_ids=list(rule_of),
                                                  relax_rule=set(only)).ranked
            for result in ranked:
                shadows[rule_of[result.creator_id]].append(result)
        return shadows

    @staticmethod
    def _change_text(code: str, reaching: Sequence[PairResult]) -> str:
        n = len(reaching)
        plus = f"+{n} creator{'s' if n != 1 else ''} in the top {TOP_N}"
        if code == "BUDGET":
            asks = [r.components.price.ask for r in reaching
                    if r.components.price is not None and r.components.price.ask is not None]
            if asks:
                return f"Allow budget stretch to ₹{max(asks):,.0f} → {plus}"
        if code == "FOLLOWERS":
            counts = [f.raw for r in reaching for f in r.components.brand
                      if f.name == "reach_fit" and isinstance(f.raw, float)]
            if counts:
                return f"Lower the follower floor to {int(min(counts)):,} → {plus}"
        text = {
            "GEOGRAPHY": "Accept creators based outside the target area",
            "CONTENT_TYPE": "Accept creators without a rate for every deliverable",
            "PLATFORM": "Accept creators without an account or rate on the platform",
            "LANGUAGE": "Accept creators without a required language",
            "AVAILABILITY": "Move the campaign dates",
            "COMPETITOR": "Flag competitor posts instead of excluding",
        }.get(code, f"Relax {code.lower()}")
        return f"{text} → {plus}"

    # ---- match detail (E02 / B12) ---------------------------------------------------------

    def match_detail(self, campaign_id: UUID, creator_id: UUID, actor: User) -> MatchDetail:
        campaign = self._campaigns.get(campaign_id)
        brand = self._brands.get_by_user(actor.id)
        mine = self._creators.get_by_user(actor.id)
        if campaign is not None and brand is not None and campaign.brand_profile_id == brand.id:
            view, directions = "brand", (BRAND_TO_CREATOR,)
        elif campaign is not None and mine is not None and mine.id == creator_id:
            view, directions = "creator", (CREATOR_TO_BRAND, BRAND_TO_CREATOR)
        else:
            raise DiscoveryNotFound("Match not found.")
        row, evidence = None, []
        for direction in directions:
            found = self._matches.get_pair(campaign_id, creator_id, direction)
            if found is not None:
                row, evidence = found
                break
        if row is None and self._summary(campaign_id) is not None:
            # 0020: a pair outside the stored top is scored live with the same code (never
            # stored); within MATCHING_GENERATE_TIMEOUT_SECONDS, else a plain "try again".
            live = self._live_pair(campaign_id, creator_id, directions[0],
                                   deadline=self._deadline())
            if live is not None:
                row, evidence = live
        if row is None:
            raise DiscoveryNotFound("No stored match for this pair yet.")
        components = self._components(row)
        review = self._review_rows(campaign_id, [creator_id],
                                   rows=[row] if row.id is not None else None
                                   ).get(creator_id, [])
        items = [EvidenceOut(id=e.id, kind=e.kind, label=e.label, value_text=e.value_text,
                             value_numeric=_float(e.value_numeric),
                             source=SOURCE.get(_status(e.provenance or "")),
                             source_table=e.source_table, source_id=e.source_id)
                 for e in evidence]
        sides: tuple[str, ...] = ("brand", "creator")
        if view == "creator":
            components["brand"] = []  # the brand's own weighting is not the creator's to see
            price = components.get("price") or {}
            components["price"] = {"band": price.get("band"), "ask": price.get("ask")}
            components["coverage"] = {"creator": (components.get("coverage") or {}).get("creator")}
            items = [e for e in items if e.label != BUDGET_EVIDENCE]
            sides = ("creator",)
        content = components.get("content") or {}
        requirements = self._campaigns.get_requirements(campaign_id)
        owner_brand = self._brands.get(campaign.brand_profile_id)
        terms = MatchTerms(
            campaign_title=campaign.title, brand_id=campaign.brand_profile_id,
            brand_name=owner_brand.brand_name if owner_brand else None,
            collaboration_model=requirements.collaboration_model if requirements else None,
            deliverables=list(requirements.deliverables or []) if requirements else [],
            content_types=current_content_types(requirements.content_types)
            if requirements else [],
            starts_on=campaign.starts_on, ends_on=campaign.ends_on,
            payment_terms_days=owner_brand.default_payment_terms_days if owner_brand else None,
            brand_page_published=self._brand_page_open(owner_brand),
            brief=campaign.raw_brief or campaign.brief,
            brand_city=owner_brand.city if owner_brand else None,
            languages=list(requirements.languages or []) if requirements else [],
            rules=[str(r) for r in (requirements.mandatory_constraints or [])]
            if requirements else [],
            budget_per_creator=float(requirements.max_rate_inr)
            if requirements is not None and requirements.max_rate_inr is not None else None,
            price_lines=self._price_lines(creator_id, _deliverable_lines(requirements)))
        return MatchDetail(
            view=view, campaign_id=campaign_id, creator_id=creator_id, direction=row.direction,
            rank=row.final_rank, status=STATUS[_status(row.eligibility_status)],
            # The overall brand-side fit is shown to both sides (B11 / B12 "For them"); only the
            # brand's per-feature weighting stays hidden from the creator (components.brand).
            brand_side_score=_float(row.brand_side_score),
            creator_side_score=float(row.creator_side_score),
            reciprocal_score=float(row.reciprocal_score), components=components,
            evidence=items, review_reasons=review,
            content=content if content.get("used") else "not_used_yet",
            neighbours=self._neighbours(row, sides), verified=verified_from(evidence),
            computed_at=_aware(row.computed_at),
            creator_name=self._names([creator_id]).get(creator_id), terms=terms,
            match_score_id=row.id)

    def _neighbours(self, row: MatchScore, sides: Sequence[str]) -> list[Neighbour]:
        if row.final_rank is None:
            return []
        scope = ({"campaign_id": row.campaign_id} if row.direction == BRAND_TO_CREATOR
                 else {"creator_id": row.creator_id})
        mine = features(row.components or {}, sides)
        out = []
        for other in self._matches.scores_for(direction=row.direction, **scope):
            if other.final_rank in (row.final_rank - 1, row.final_rank + 1):
                theirs = features(other.components or {}, sides)
                out.append(Neighbour(
                    rank=other.final_rank, campaign_id=other.campaign_id,
                    creator_id=other.creator_id, reciprocal_score=_float(other.reciprocal_score),
                    deltas={k: round(v - theirs[k], 6) for k, v in mine.items() if k in theirs}))
        return sorted(out, key=lambda n: n.rank)

    # ---- shortlist (E05) ------------------------------------------------------------------

    def shortlist_check(self, campaign_id: UUID, actor: User,
                        creator_ids: Sequence[UUID]) -> ShortlistCheckOut:
        campaign = self._own_campaign(campaign_id, actor)
        requirements = self._campaigns.get_requirements(campaign_id)
        rows: dict[UUID, Any] = {r.creator_id: r for r in self._matches.scores_for(
            direction=BRAND_TO_CREATOR, campaign_id=campaign_id, creator_ids=creator_ids)}
        missing = [c for c in dict.fromkeys(creator_ids) if c not in rows]
        if missing and self._summary(campaign_id) is not None:
            # 0020: shortlisted creators outside the stored top get their ask from a live score.
            try:
                ranked = self._scoring.score_campaign(campaign_id, creator_ids=missing,
                                                      deadline=self._deadline()).ranked
            except ScoringTimeout:
                ranked = []  # their asks are reported unknown, as for a creator without a rate
            for result in ranked:
                rows[result.creator_id] = LivePair(
                    campaign_id=campaign_id, creator_id=result.creator_id,
                    direction=BRAND_TO_CREATOR, eligibility_status=result.eligibility_status,
                    brand_side_score=None, creator_side_score=None, reciprocal_score=None,
                    components=result.components.model_dump(mode="json"),
                    computed_at=datetime.now(UTC))
        asks, unknown = [], []
        for creator_id in dict.fromkeys(creator_ids):
            row = rows.get(creator_id)
            ask = ((row.components or {}).get("price") or {}).get("ask") if row else None
            if ask is None:
                unknown.append(creator_id)
            asks.append(None if ask is None else Decimal(str(ask)))
        strict = bool(requirements.strict_budget) if requirements is not None else False
        check = shortlist_total(asks, campaign.budget_max, strict=strict)
        return ShortlistCheckOut(
            campaign_id=campaign_id, band=check.band.value, total_ask=_float(check.ask),
            budget=_float(check.budget), limit=_float(check.limit),
            overrun_inr=_float(check.overrun_inr), overrun_pct=_float(check.overrun_pct),
            strict=check.strict, unknown_creator_ids=unknown)

    # ---- Opportunities (B11) --------------------------------------------------------------

    def refresh_for_creator(self, creator_id: UUID, *, dry_run: bool = False,
                            today: date | None = None) -> RefreshResult:
        """Score her against every live campaign and replace her CREATOR_TO_BRAND set."""
        today = today or datetime.now(UTC).date()
        campaign_ids = [c.id for c in self._campaigns.list_opportunity_candidates(today)]
        scored = self._scoring.score_creator(creator_id, campaign_ids, today=today)
        computed_at = datetime.now(UTC)
        ranked = sorted(scored.ranked, key=lambda r: opportunity_order(
            r.reciprocal_score, r.components.coverage.model_dump()
            if r.components.coverage else None, r.campaign_id))
        # The same rule as the batch: only her top MATCHING_STORE_PER_CREATOR campaigns.
        top = ranked[:storage.per_creator()]
        scores = self._stored_rows(
            [(r, CREATOR_TO_BRAND, rank, self._review_of(scored.runs.get(r.campaign_id),
                                                         creator_id))
             for rank, r in enumerate(top, 1)], computed_at, UUID(str(scored.run_id)))
        written = {"scores": len(scores), "evidence": sum(len(r.evidence) for r in scores),
                   "exclusions": 0}
        if not dry_run:
            try:
                if top:
                    self._matches.put_run(UUID(str(scored.run_id)),
                                          top[0].components.versions.model_dump(mode="json"))
                self._matches.replace_scores(
                    creator_id=creator_id, direction=CREATOR_TO_BRAND, scores=scores,
                    exclusion_campaign_ids=list(scored.runs))
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return RefreshResult(creator_id=creator_id, run_id=scored.run_id,
                             campaigns=len(scored.runs), scored=len(ranked),
                             excluded=len(scored.results) - len(ranked), written=written)

    def refresh_for_user(self, actor: User) -> RefreshResult:
        return self.refresh_for_creator(self._creator_of(actor).id)

    def opportunities_for_user(self, actor: User, *, limit: int = 10,
                               offset: int = 0) -> OpportunitiesV2:
        """B11 from her stored CREATOR_TO_BRAND rows (nothing is computed on read): Recommended,
        Worth a look (below the gate) and the campaigns not shown, by rule."""
        profile = self._creator_of(actor)
        today = datetime.now(UTC).date()
        live = self._campaigns.list_opportunity_candidates(today)
        by_id = {c.id: c for c in live}
        rows = self._matches.scores_for(direction=CREATOR_TO_BRAND, creator_id=profile.id,
                                        campaign_ids=list(by_id))
        review: dict[UUID, list[ReviewReason]] = defaultdict(list)
        fails: dict[UUID, list[str]] = defaultdict(list)
        scorable = len(rows)
        if all(getattr(r, "run_id", None) is not None for r in rows):
            # 0020: only her top campaigns are stored; the rules' reasons for every live
            # campaign come live (cached briefly), the same decisions a run stores.
            runs = self._live_creator_runs(profile.id, list(by_id))
            flagged = [row for run in runs.values() for row in rules.exclusion_rows(run)]
            order = self._matches.db_order([(0, r.rule_code, r.outcome, str(r.campaign_id))
                                            for r in flagged])
            flagged = [flagged[i] for i in order]
            scorable = sum(1 for run in runs.values() if profile.id in run.scorable)
        else:
            flagged, _ = self._matches.exclusions_for(creator_id=profile.id,
                                                      campaign_ids=list(by_id))
        for row in flagged:
            if row.outcome == "REVIEW":
                review[row.campaign_id].append(ReviewReason(rule=row.rule_code,
                                                            detail=row.detail))
            else:
                fails[row.campaign_id].append(f"{row.rule_code}: {row.detail}")
        evidence = self._matches.evidence_for([r.id for r in rows], rows=rows)
        recommended = [r for r in rows
                       if ((r.components or {}).get("gate") or {}).get("state") != "BELOW"]
        worth = [r for r in rows if r not in recommended]

        def hit(row: MatchScore) -> OpportunityHit:
            campaign = by_id[row.campaign_id]
            components = row.components or {}
            sides = {}
            for side in ("brand", "creator"):
                feats = components.get(side) or []
                sides[side] = OpportunitySideScore(
                    score=float(row.brand_side_score if side == "brand"
                                else row.creator_side_score),
                    components={f["name"]: f["value"] for f in feats},
                    effective_weights={f["name"]: f["weight"] for f in feats},
                    observed_weight=min(1.0, (components.get("coverage") or {}).get(side, 0.0)))
            reasons = review.get(row.campaign_id, [])
            sim = ((components.get("content") or {}).get("profile_sim") or {}).get("raw")
            return OpportunityHit(
                campaign_id=row.campaign_id, title=campaign.title,
                brand_id=campaign.brand_profile_id,
                semantic_similarity=float(sim) if isinstance(sim, (int, float)) else 0.0,
                eligibility=_status(row.eligibility_status),
                review_flags=[f"{r.rule}: {r.detail}" for r in reasons],
                brand_side_score=float(row.brand_side_score),
                creator_side_score=float(row.creator_side_score),
                reciprocal_score=float(row.reciprocal_score),
                brand_components=sides["brand"], creator_components=sides["creator"],
                brief_excerpt=(campaign.brief or campaign.raw_brief or "")[:360],
                reasons=[short_reason(components, reasons, "creator")],
            )

        if settings.perf_opportunities_batch:  # Topic 8 E5: two queries instead of 2 x campaigns
            requirements = self._campaigns.requirements_for([c.id for c in live])
            brands = self._brands.get_many([c.brand_profile_id for c in live])
        else:
            requirements = {c.id: self._campaigns.get_requirements(c.id) for c in live}
            brands = {c.brand_profile_id: self._brands.get(c.brand_profile_id) for c in live}

        def card(campaign_id: UUID) -> dict[str, Any]:
            """What the B11 card shows besides the scores: brand, window, brief, terms."""
            campaign = by_id[campaign_id]
            req = requirements.get(campaign_id)
            brand = brands.get(campaign.brand_profile_id)
            return {"brand_id": str(campaign.brand_profile_id),
                    "brand_name": brand.brand_name if brand else None,
                    "starts_on": campaign.starts_on.isoformat() if campaign.starts_on else None,
                    "ends_on": campaign.ends_on.isoformat() if campaign.ends_on else None,
                    "budget_per_creator": float(req.max_rate_inr)
                    if req is not None and req.max_rate_inr is not None else None,
                    "brief_excerpt": (campaign.brief or campaign.raw_brief or "")[:280],
                    "deliverables": list(req.deliverables or []) if req else [],
                    "languages": list(req.languages or []) if req else []}

        def section(row: MatchScore) -> dict[str, Any]:
            return recommendation_row(
                campaign_id=row.campaign_id, creator_id=row.creator_id, creator_name=None,
                rank=row.final_rank, eligibility_status=_status(row.eligibility_status),
                sb=float(row.brand_side_score), sc=float(row.creator_side_score),
                sr=float(row.reciprocal_score), components=row.components or {},
                review=review.get(row.campaign_id, []),
                verified=verified_from(evidence.get(row.id, [])), reason_side="creator",
            ).model_dump(mode="json") | {"title": by_id[row.campaign_id].title} | card(
                row.campaign_id)

        not_shown: Counter[str] = Counter()
        for reasons in fails.values():
            for code in {r.split(":", 1)[0] for r in reasons}:
                not_shown[code] += 1
        scored_ids = {r.campaign_id for r in rows}
        staleness = self._staleness(rows, self._matches.latest_changes(
            creator_ids=[profile.id], campaign_ids=list(by_id)))
        run_id = _run_id_of(rows[0]) if rows else None
        return OpportunitiesV2(
            creator_id=profile.id, creator_name=profile.display_name,
            categories=profile.categories or [], topics=profile.content_topics or [],
            as_of=today, candidates_evaluated=len(live), eligible_count=scorable,
            below_similarity_count=0, below_creator_score_count=len(worth),
            min_creator_score=self._config.gate.creator_side_gate,
            creator_gate_excluded=[OpportunityDecision(
                campaign_id=r.campaign_id, title=by_id[r.campaign_id].title,
                reasons=["Worth a look: below your side's fit threshold."]) for r in worth],
            total=len(recommended), items=[hit(r) for r in recommended[offset:offset + limit]],
            excluded=[OpportunityDecision(campaign_id=cid, title=by_id[cid].title, reasons=rs)
                      for cid, rs in fails.items() if cid not in scored_ids],
            ranking_version=f"matching-v3.1-{self._config.scoring.version}",
            scoring_note=("Rule-based fit scores from stored matches (not probabilities): the "
                          "harmonic mean of brand-side and creator-side fit. Campaigns below "
                          "your side's threshold are listed as worth a look. Missing signals "
                          "take a neutral value and are marked."),
            recommended=[section(r) for r in recommended[offset:offset + limit]],
            worth_a_look=[section(r) for r in worth], not_shown=dict(not_shown),
            staleness=staleness, run_id=run_id,
        )

    # ---- public brand page ----------------------------------------------------------------

    def _live_campaigns(self, brand_id: UUID) -> list:
        return [c for c in self._campaigns.list_for_brand(brand_id, CampaignStatus.PUBLISHED)
                if c.is_discoverable]

    def _brand_page_open(self, brand) -> bool:
        return brand is not None and brand_page_published(
            brand, has_live_campaign=bool(self._live_campaigns(brand.id)))

    def brand_public(self, brand_id: UUID, actor: User | None = None) -> BrandPublic:
        brand = self._brands.get(brand_id)
        live = self._live_campaigns(brand.id) if brand is not None else []
        if not brand_page_published(brand, has_live_campaign=bool(live)):
            raise DiscoveryNotFound("Brand not found.")
        viewer = self._creators.get_by_user(actor.id) if actor is not None else None
        ref = normalise_category(brand.vertical) if brand.vertical else None
        return BrandPublic(
            id=brand.id, brand_name=brand.brand_name, industry=brand.industry,
            vertical=brand.vertical,
            vertical_name=display_name(ref.subcategory_id or ref.category_id)
            if ref is not None and not ref.needs_confirmation else None,
            description=brand.description, website_url=brand.website_url,
            logo_uri=brand.logo_uri, city=brand.city, country_code=brand.country_code,
            live_campaigns=len(live),
            open_campaigns=self._brand_campaigns(live, actor),
            viewer_creator_id=viewer.id if viewer is not None else None,
            products=[{"name": p.name, "price_inr": float(p.price_inr)
                       if p.price_inr is not None else None}
                      for p in self._brands.list_products(brand.id)
                      if _status(p.status) == "ACTIVE"],
            accounts=self._brand_accounts(brand.id))

    def _brand_campaigns(self, live, actor: User | None) -> list[BrandCampaign]:
        """The brand's open campaigns, with the signed-in creator's stored match or the rules
        that left them out (nothing is computed on read)."""
        profile = self._creators.get_by_user(actor.id) if actor is not None else None
        ids = [c.id for c in live]
        scores = ({r.campaign_id: r for r in self._matches.scores_for(
            direction=CREATOR_TO_BRAND, creator_id=profile.id, campaign_ids=ids)}
            if profile is not None and ids else {})
        fails: dict[UUID, set[str]] = defaultdict(set)
        if profile is not None and ids:
            rows, _ = self._matches.exclusions_for(creator_id=profile.id, campaign_ids=ids,
                                                   outcome="FAIL")
            if not rows:  # 0020 writes none: the rules' answer live (cached briefly)
                rows = [row for run in self._live_creator_runs(profile.id, ids).values()
                        for row in rules.exclusion_rows(run) if row.outcome == "FAIL"]
            for row in rows:
                fails[row.campaign_id].add(row.rule_code)
        products = self._campaigns.product_names([c.product_id for c in live if c.product_id])
        out = []
        for c in live:
            req = self._campaigns.get_requirements(c.id)
            score = scores.get(c.id)
            out.append(BrandCampaign(
                id=c.id, title=c.title, product=products.get(c.product_id),
                starts_on=c.starts_on, ends_on=c.ends_on,
                deliverables=list(req.deliverables or []) if req else [],
                budget_per_creator=float(req.max_rate_inr)
                if req is not None and req.max_rate_inr is not None else None,
                your_match=float(score.reciprocal_score) if score is not None else None,
                not_eligible=sorted(fails.get(c.id, set()))))
        return out

    def _brand_accounts(self, brand_id: UUID) -> list[dict[str, Any]]:
        accounts = self._brands.list_accounts(brand_id)
        snapshots = self._brands.latest_snapshots([a.id for a in accounts])
        return [{"platform": _status(a.platform), "handle": a.handle,
                 "verified": bool(a.verified_by_oauth),
                 "followers": snapshots[a.id].followers if a.id in snapshots else None}
                for a in accounts]


def brand_page_published(brand, has_live_campaign: bool = False) -> bool:
    """B16 shows a discoverable brand once its profile is PUBLISHED, or while it runs a live
    (published, discoverable) campaign: creators already see that brand on B11 / B12, and
    brands that never finished brand setup (e.g. seeded ones) would otherwise have no page.
    A brand that switched discovery off never has one."""
    return brand is not None and bool(brand.is_discoverable) and (
        _status(brand.status) == "PUBLISHED" or has_live_campaign)


def _deliverable_lines(requirements) -> list[dict[str, Any]]:
    """The confirmed deliverables with counts; a campaign confirmed before counts existed has only
    content types, read as one of each."""
    if requirements is None:
        return []
    if requirements.deliverables:
        return list(requirements.deliverables)
    return [{"content_type": t, "count": 1} for t in current_content_types(requirements.content_types)]


def generate_after_confirm(db: Session, campaign_id: UUID, actor: User,
                           timeout: float | None = None) -> str:
    """D08 confirm runs generate (flag on), within ``timeout`` seconds (config). The confirmed
    brief always stays. Past the timeout the campaign's old set is cleared, so reads say
    "not_generated" until the brand generates. Returns "generated", "timeout" or "failed"."""
    from app.core.config import settings

    seconds = settings.matching_generate_timeout_seconds if timeout is None else timeout
    service = DiscoveryService(db)
    try:
        service.generate_for_campaign(campaign_id, actor, deadline=time.monotonic() + seconds)
        return "generated"
    except ScoringTimeout:
        db.rollback()
        logger.warning("generate after D08 confirm passed %.1fs for campaign %s; cleared",
                       seconds, campaign_id)
        try:
            service.clear_campaign_set(campaign_id)
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("clearing the set of campaign %s failed", campaign_id)
        return "timeout"
    except Exception:  # noqa: BLE001 - never undo the brand's confirmation
        db.rollback()
        logger.exception("generate after D08 confirm failed for campaign %s", campaign_id)
        return "failed"
