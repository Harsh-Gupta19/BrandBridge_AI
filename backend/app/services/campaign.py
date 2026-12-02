"""Campaign service (D06 campaigns list, D07 describe, D08 check the brief, D09 shortlist).

Each new-campaign screen saves its own part through ``create`` / ``update``:

- DESCRIBE stores the brief verbatim; "Read my brief" runs the deterministic reader
  (app/services/brief_reader.py) and leaves a PARSED draft. The reading is never the
  requirements on its own.
- CHECK_BRIEF is the human approval (AGENTS.md rule 17): the brand's confirmed values become
  campaign_requirements, with who confirmed them and when (PARSED -> READY).
- SHORTLIST stores the discovery preset; publishing needs a confirmed brief (-> PUBLISHED).

A brand can only create campaigns once its profile is complete (company details and a product).

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI
imports.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_competitor_policy import CampaignCompetitorPolicy
from app.models.campaign_discovery_policy import CampaignDiscoveryPolicy
from app.models.campaign_requirement import CampaignRequirement
from app.models.competitor_registry import CompetitorRegistry
from app.models.enums import BrandProductStatus, CampaignStatus, DiscoveryMode
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.campaign_repo import CampaignRepository, Funnel
from app.schemas.brand import BrandProfileStatus
from app.schemas.campaign import (
    MIN_BRIEF_WORDS,
    TITLE_MAX,
    CampaignCheck,
    CampaignDescribe,
    CampaignOut,
    CampaignStatusApi,
    CampaignStep,
    CampaignSummaryOut,
    CampaignWrite,
    CategoryReadingOut,
    CompetitorAction,
    CompetitorAssociation,
    CompetitorEntryOut,
    CompetitorPolicyOut,
    CompetitorPolicyWrite,
    DeliverableCount,
    DiscoveryModeApi,
    DiscoveryPolicyOut,
    DiscoveryWrite,
    ExtractionOut,
    IntentReading,
    IntentShare,
    ModelSuggestion,
    RequirementsOut,
)
from app.services import brief_reader
from app.services.brand import BrandService

# The weights each D09 preset stands for; the ranking reads them from campaign_discovery_policy.
DISCOVERY_WEIGHTS: dict[DiscoveryModeApi, tuple[Decimal, Decimal]] = {
    # mode: (novelty_weight, diversity_lambda)
    DiscoveryModeApi.CONVENTIONAL: (Decimal("0.05"), Decimal("0.10")),
    DiscoveryModeApi.ADJACENT: (Decimal("0.20"), Decimal("0.25")),
    DiscoveryModeApi.FRESH_TO_VERTICAL: (Decimal("0.40"), Decimal("0.30")),
    DiscoveryModeApi.NO_PREFERENCE: (Decimal("0.15"), Decimal("0.20")),
}
# D09 opens on "Adjacent" with fair visibility on.
DEFAULT_DISCOVERY = DiscoveryWrite(mode=DiscoveryModeApi.ADJACENT, enable_fairness_rerank=True)

# campaign_competitor_policies.association_type in the database.
_ASSOCIATION_TO_DB = {
    CompetitorAssociation.PAID_PARTNERSHIP: "PAID_ONLY",
    CompetitorAssociation.ANY_MENTION: "ANY_MENTION",
}
_ASSOCIATION_FROM_DB = {value: key for key, value in _ASSOCIATION_TO_DB.items()}
# What a competitor named in the brief starts as on D08.
DEFAULT_LOOKBACK_DAYS = 180

# Creators may already have seen these: the brief, the requirements the brand confirmed and the
# competitor rules are fixed. Only the shortlist preset can still change.
_LIVE = {
    CampaignStatus.PUBLISHED,
    CampaignStatus.PAUSED,
    CampaignStatus.CLOSED,
    CampaignStatus.ARCHIVED,
}
_STEP_ORDER = [CampaignStep.DESCRIBE, CampaignStep.CHECK_BRIEF, CampaignStep.SHORTLIST]
# A duplicate's requirements are read, never confirmed: these are not copied.
_NOT_COPIED = {"campaign_id", "confirmed_by_user_id", "confirmed_at", "created_at", "updated_at"}


logger = logging.getLogger(__name__)

class CampaignError(Exception):
    """Base class for campaign errors."""


class CampaignNotFoundError(CampaignError):
    pass


class CampaignForbiddenError(CampaignError):
    pass


class BrandSetupNeededError(CampaignError):
    """The brand hasn't finished its profile (company details and a product)."""


class CampaignRejectedError(CampaignError):
    """A save that breaks a campaign rule; the message is shown to the brand."""


def _now() -> datetime:
    return datetime.now(UTC)


def _decimal(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _step(value: str | None) -> CampaignStep:
    try:
        return CampaignStep(value)
    except ValueError:
        return CampaignStep.DESCRIBE


def _later(current: str | None, reached: CampaignStep) -> str:
    """Campaign steps only move forwards."""
    return max(_step(current), reached, key=_STEP_ORDER.index).value


class CampaignService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._campaigns = CampaignRepository(db)
        self._brands = BrandRepository(db)

    # ---- Queries ------------------------------------------------------------

    def list_mine(self, user: User, status: CampaignStatusApi | None) -> list[CampaignSummaryOut]:
        """D06: the brand's campaigns, most recently changed first."""
        profile = self._brands.get_by_user(user.id)
        if profile is None:
            return []
        campaigns = self._campaigns.list_for_brand(
            profile.id, CampaignStatus(status.value) if status else None
        )
        ids = [campaign.id for campaign in campaigns]
        funnels = self._campaigns.funnels(ids)
        names = self._campaigns.product_names(
            [campaign.product_id for campaign in campaigns if campaign.product_id]
        )
        return [
            _present_summary(
                campaign,
                funnels.get(campaign.id, Funnel()),
                names.get(campaign.product_id) if campaign.product_id else None,
            )
            for campaign in campaigns
        ]

    def get(self, user: User, campaign_id: UUID) -> CampaignOut:
        return self._present(self._owned(user, campaign_id))

    def search_competitors(self, query: str) -> list[CompetitorEntryOut]:
        return [_present_competitor(entry) for entry in self._campaigns.search_competitors(query)]

    # ---- Saving a step --------------------------------------------------------

    def create(self, user: User, body: CampaignWrite) -> CampaignOut:
        """D07, first save: a DRAFT with the brief stored as written."""
        profile = self._brands.get_by_user(user.id)
        if (
            profile is None
            or profile.status == BrandProfileStatus.NOT_STARTED
            or not BrandService(self._db).completeness(profile).is_complete
        ):
            raise BrandSetupNeededError(str(user.id))
        if body.describe is None:
            raise CampaignRejectedError("A new campaign needs a name and a brief.")
        campaign = Campaign(
            brand_profile_id=profile.id,
            title=body.describe.title.strip(),
            status=CampaignStatus.DRAFT,
            setup_step=CampaignStep.DESCRIBE.value,
            currency="INR",
        )
        return self._save(user, profile, campaign, body, new=True)

    def update(self, user: User, campaign_id: UUID, body: CampaignWrite) -> CampaignOut:
        campaign = self._owned(user, campaign_id)
        profile = self._brands.get(campaign.brand_profile_id)
        assert profile is not None  # campaigns.brand_profile_id is a foreign key
        out = self._save(user, profile, campaign, body, new=False)
        if (body.check is not None and out.confirmed_at is not None
                and settings.campaign_content_requirements_enabled):
            self._content_requirements(user, campaign, profile)
        if body.check is not None and out.confirmed_at is not None and settings.matching_v2_enabled:
            # Matching v3.1: confirming D08 generates the campaign's matches. A failure there is
            # logged and never undoes the confirmation.
            from app.services.discovery import generate_after_confirm

            generate_after_confirm(self._db, campaign_id, user)
        return out

    def _content_requirements(self, user: User, campaign: Campaign,
                              profile: BrandProfile) -> None:
        """HY matching: the confirmed campaign's content requirements (campaign_parser_v2) and
        requirement vector, before matches are generated. Logged; never undoes the confirmation."""
        from app.services.campaign_content_requirements import CampaignContentRequirements

        try:
            requirements = self._requirements(campaign.id)
            reader = CampaignContentRequirements(self._db)
            outcome = reader.derive(
                campaign, requirements, profile, actor_user_id=user.id,
                timeout=settings.campaign_content_requirements_timeout_seconds)
            self._db.commit()
            reader.saved()  # a background finish writes only after this commit
            logger.info("content requirements for campaign %s: %s", campaign.id, outcome)
        except Exception:  # noqa: BLE001 - the confirmation stands
            self._db.rollback()
            logger.warning("content requirements failed for campaign %s", campaign.id,
                           exc_info=True)

    # ---- D06 row actions: duplicate, close, archive ----------------------------------

    def duplicate(self, user: User, campaign_id: UUID) -> CampaignOut:
        """A new draft copied from one of the brand's campaigns: the way to change a live one.

        The brief, the deliverables and every requirement are copied but nothing is confirmed:
        the copy opens on D08 for a person to check and confirm again (AGENTS.md rule 17).
        Matches, proposals and collaborations are never copied."""
        source = self._owned(user, campaign_id)
        title = f"{source.title} (copy)"
        if len(title) > TITLE_MAX:
            title = f"{source.title[: TITLE_MAX - 7].rstrip()} (copy)"
        copy = Campaign(
            brand_profile_id=source.brand_profile_id,
            product_id=source.product_id,
            title=title,
            raw_brief=source.raw_brief,
            brief=source.brief,
            objective=source.objective,
            budget_min=source.budget_min,
            budget_max=source.budget_max,
            currency=source.currency,
            starts_on=source.starts_on,
            ends_on=source.ends_on,
            target_country=source.target_country,
            target_audience=deepcopy(source.target_audience or {}),
            preferred_platforms=list(source.preferred_platforms or []),
            creator_categories=list(source.creator_categories or []),
            content_formats=list(source.content_formats or []),
            status=CampaignStatus.DRAFT,
            setup_step=CampaignStep.DESCRIBE.value,
        )
        try:
            self._campaigns.add(copy)
            requirements = self._campaigns.get_requirements(source.id)
            if requirements is not None:
                copied = CampaignRequirement(campaign_id=copy.id)
                for column in CampaignRequirement.__table__.columns:
                    if column.key not in _NOT_COPIED:
                        setattr(copied, column.key, deepcopy(getattr(requirements, column.key)))
                self._campaigns.add_part(copied)
                # Read, not confirmed: D08 shows the copied values for the brand to confirm.
                copy.status = CampaignStatus.PARSED
                copy.setup_step = CampaignStep.CHECK_BRIEF.value
                copy.parser_version = source.parser_version
                copy.parsed_at = _now()
            policies = self._campaigns.list_competitor_policies(source.id)
            if policies:
                self._campaigns.replace_competitor_policies(
                    copy.id,
                    [
                        CampaignCompetitorPolicy(
                            campaign_id=copy.id,
                            competitor_id=policy.competitor_id,
                            association_type=policy.association_type,
                            lookback_days=policy.lookback_days,
                            action=policy.action,
                        )
                        for policy, _ in policies
                    ],
                )
            discovery = self._campaigns.get_discovery_policy(source.id)
            if discovery is not None:
                copied_policy = CampaignDiscoveryPolicy(campaign_id=copy.id)
                for column in CampaignDiscoveryPolicy.__table__.columns:
                    if column.key not in _NOT_COPIED:
                        setattr(copied_policy, column.key, getattr(discovery, column.key))
                self._campaigns.add_part(copied_policy)
            copy.updated_at = _now()
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        self._db.refresh(copy)
        return self._present(copy)

    def close(self, user: User, campaign_id: UUID) -> CampaignOut:
        """A live campaign stops taking new creators: it leaves Discover, Opportunities and
        search, and takes no new applications or invitations (those already require PUBLISHED).
        Proposals and collaborations already under way carry on. Closing twice is a no-op."""
        campaign = self._owned(user, campaign_id)
        if campaign.status == CampaignStatus.CLOSED:
            return self._present(campaign)
        if campaign.status == CampaignStatus.ARCHIVED:
            raise CampaignRejectedError("This campaign is already archived.")
        if campaign.status not in {CampaignStatus.PUBLISHED, CampaignStatus.PAUSED}:
            raise CampaignRejectedError(
                "Only a live campaign can be closed. Archive a draft you no longer need instead."
            )
        return self._set_status(campaign, CampaignStatus.CLOSED)

    def archive(self, user: User, campaign_id: UUID) -> CampaignOut:
        """A closed campaign or a draft put away: off D06's All tab, still under Closed. A live
        campaign must be closed first. Archiving twice is a no-op."""
        campaign = self._owned(user, campaign_id)
        if campaign.status == CampaignStatus.ARCHIVED:
            return self._present(campaign)
        if campaign.status in {CampaignStatus.PUBLISHED, CampaignStatus.PAUSED}:
            raise CampaignRejectedError("Close this campaign before archiving it.")
        return self._set_status(campaign, CampaignStatus.ARCHIVED)

    def _set_status(self, campaign: Campaign, new_status: CampaignStatus) -> CampaignOut:
        campaign.status = new_status
        campaign.updated_at = _now()
        self._db.commit()
        self._db.refresh(campaign)
        return self._present(campaign)

    def _owned(self, user: User, campaign_id: UUID) -> Campaign:
        campaign = self._campaigns.get(campaign_id)
        if campaign is None:
            raise CampaignNotFoundError(str(campaign_id))
        profile = self._brands.get_by_user(user.id)
        if profile is None or campaign.brand_profile_id != profile.id:
            raise CampaignForbiddenError(str(campaign_id))
        return campaign

    def _save(
        self,
        user: User,
        profile: BrandProfile,
        campaign: Campaign,
        body: CampaignWrite,
        *,
        new: bool,
    ) -> CampaignOut:
        try:
            if new:
                self._campaigns.add(campaign)
            if campaign.status in _LIVE and (
                body.describe is not None or body.check is not None or body.competitors is not None
            ):
                raise CampaignRejectedError(
                    "This campaign is already live, so its brief and requirements can't be "
                    "changed. Create a new campaign instead."
                )
            if body.describe is not None:
                self._apply_describe(profile, campaign, body.describe, read=body.read_brief)
            if body.check is not None:
                self._apply_check(user, campaign, body.check)
            if body.discovery is not None:
                if campaign.confirmed_at is None:
                    raise CampaignRejectedError("Confirm the brief before shaping the shortlist.")
                self._apply_discovery(campaign.id, body.discovery)
            if body.competitors is not None:
                self._apply_competitors(campaign.id, body.competitors)
            if body.publish:
                if campaign.confirmed_at is None:
                    raise CampaignRejectedError("Confirm the brief before publishing.")
                # READY -> PUBLISHED; publishing again is a no-op. A paused, closed or archived
                # campaign is not brought back by publishing.
                if campaign.status not in {CampaignStatus.READY, CampaignStatus.PUBLISHED}:
                    raise CampaignRejectedError(
                        "This campaign has ended, so it can't be published again."
                    )
                campaign.status = CampaignStatus.PUBLISHED
                campaign.published_at = campaign.published_at or _now()
            # Saving only a policy doesn't touch the campaigns row; D06 still sorts it first.
            campaign.updated_at = _now()
            self._db.commit()
        except CampaignError:
            self._db.rollback()
            raise
        self._db.refresh(campaign)
        return self._present(campaign)

    def _apply_describe(
        self, profile: BrandProfile, campaign: Campaign, describe: CampaignDescribe, *, read: bool
    ) -> None:
        product = None
        if describe.product_id is not None:
            product = next(
                (
                    p
                    for p in self._brands.list_products(profile.id)
                    if p.id == describe.product_id and p.status == BrandProductStatus.ACTIVE
                ),
                None,
            )
            if product is None:
                raise CampaignRejectedError("That product isn't one of your active products.")
        campaign.title = describe.title.strip()
        campaign.product_id = describe.product_id
        campaign.raw_brief = describe.raw_brief
        campaign.preferred_platforms = [p.value for p in describe.preferred_platforms]
        bundle = [line.model_dump(mode="json") for line in describe.deliverables]
        if bundle:
            # The bundle the brand built on D07 decides the formats and their counts.
            campaign.content_formats = list(dict.fromkeys(line["content_type"] for line in bundle))
            self._requirements(campaign.id).deliverables = bundle
        else:
            campaign.content_formats = [d.value for d in describe.content_formats]
        if not read:
            return

        if len(describe.raw_brief.split()) < MIN_BRIEF_WORDS:
            raise CampaignRejectedError(
                f"Write at least {MIN_BRIEF_WORDS} words so we can read the brief."
            )
        registry = self._campaigns.list_competitors()
        reading = brief_reader.read_brief(
            describe.raw_brief,
            platforms=campaign.preferred_platforms,
            deliverables=campaign.content_formats,
            product_category=product.category if product else None,
            competitors=[
                brief_reader.KnownCompetitor(entry.id, entry.brand, entry.aliases or [])
                for entry in registry
            ],
        )
        campaign.objective = reading.objective
        campaign.budget_min = _decimal(reading.budget_min)
        campaign.budget_max = _decimal(reading.budget_max)
        campaign.budget_amount = campaign.budget_max
        campaign.starts_on = reading.starts_on
        campaign.ends_on = reading.ends_on
        campaign.creator_categories = list(reading.requirements["preferred_categories"])
        campaign.parser_version = brief_reader.PARSER_VERSION
        campaign.parsed_at = _now()
        campaign.confirmed_at = None
        campaign.status = CampaignStatus.PARSED
        campaign.setup_step = CampaignStep.CHECK_BRIEF.value

        values = dict(reading.requirements)
        values["max_rate_inr"] = _decimal(values["max_rate_inr"])
        requirements = self._requirements(campaign.id)
        for name, value in values.items():
            setattr(requirements, name, value)
        # A new reading has new content types: the counts are confirmed again on D08, starting
        # from the bundle built on D07 (the brand's own choice, never a guess). The deal model
        # and strict_budget are the person's own choices and stay.
        requirements.deliverables = bundle
        requirements.extraction_confidence = {
            "parser_version": brief_reader.PARSER_VERSION,
            "fields": [
                {"field": e.field, "confidence": e.confidence, "source_span": e.source_span}
                for e in reading.extraction
            ],
            "category_readings": [
                {"words": m.words, "term_id": m.id, "name": m.label,
                 "subject_tags": m.subject_tag_ids}
                for m in reading.category_matches
            ],
            "deliverable_suggestions": reading.deliverable_suggestions,
            "collaboration_model_suggestion": reading.collaboration_model_suggestion,
        }
        requirements.confirmed_at = None
        requirements.confirmed_by_user_id = None

        # Competitors the brief names start as "flag paid partnerships in the last 180 days".
        self._campaigns.replace_competitor_policies(
            campaign.id,
            [
                CampaignCompetitorPolicy(
                    campaign_id=campaign.id,
                    competitor_id=competitor_id,
                    association_type=_ASSOCIATION_TO_DB[CompetitorAssociation.PAID_PARTNERSHIP],
                    lookback_days=DEFAULT_LOOKBACK_DAYS,
                    action=CompetitorAction.FLAG.value,
                )
                for competitor_id in dict.fromkeys(reading.competitor_ids)
            ],
        )

    def _apply_check(self, user: User, campaign: Campaign, check: CampaignCheck) -> None:
        if campaign.status == CampaignStatus.DRAFT:
            raise CampaignRejectedError("Read the brief first, then check it.")
        if (
            check.budget_min is not None
            and check.budget_max is not None
            and check.budget_min > check.budget_max
        ):
            raise CampaignRejectedError("The lowest budget is above the highest.")
        if check.starts_on and check.ends_on and check.starts_on > check.ends_on:
            raise CampaignRejectedError("The campaign ends before it starts.")
        fields = check.requirements
        if (
            fields.target_age_min is not None
            and fields.target_age_max is not None
            and fields.target_age_min > fields.target_age_max
        ):
            raise CampaignRejectedError("The youngest audience age is above the oldest.")

        confirmed_at = _now()
        campaign.title = check.title.strip()
        campaign.objective = check.objective.value if check.objective else None
        campaign.budget_min = _decimal(check.budget_min)
        campaign.budget_max = _decimal(check.budget_max)
        campaign.budget_amount = campaign.budget_max
        campaign.starts_on = check.starts_on
        campaign.ends_on = check.ends_on
        requirements = self._requirements(campaign.id)
        content_types, deliverables = settle_deliverables(
            [d.value for d in fields.content_types],
            [line.model_dump(mode="json") for line in fields.deliverables],
            list(requirements.deliverables or []),
        )
        campaign.preferred_platforms = [p.value for p in fields.platforms]
        campaign.content_formats = content_types
        campaign.creator_categories = list(fields.preferred_categories)
        campaign.is_discoverable = check.is_discoverable
        campaign.confirmed_at = confirmed_at
        if campaign.status == CampaignStatus.PARSED:
            campaign.status = CampaignStatus.READY
        campaign.setup_step = _later(campaign.setup_step, CampaignStep.SHORTLIST)

        values = fields.model_dump(mode="json")
        values["max_rate_inr"] = _decimal(fields.max_rate_inr)
        values["content_types"] = content_types
        values["deliverables"] = deliverables
        for name, value in values.items():
            setattr(requirements, name, value)
        requirements.confirmed_at = confirmed_at
        requirements.confirmed_by_user_id = user.id

        if self._campaigns.get_discovery_policy(campaign.id) is None:
            self._apply_discovery(campaign.id, DEFAULT_DISCOVERY)

    def _apply_discovery(self, campaign_id: UUID, discovery: DiscoveryWrite) -> None:
        policy = self._campaigns.get_discovery_policy(campaign_id)
        if policy is None:
            policy = CampaignDiscoveryPolicy(campaign_id=campaign_id)
            self._campaigns.add_part(policy)
        novelty, diversity = DISCOVERY_WEIGHTS[discovery.mode]
        policy.mode = DiscoveryMode(discovery.mode.value)
        policy.enable_fairness_rerank = discovery.enable_fairness_rerank
        policy.novelty_weight = novelty
        policy.diversity_lambda = diversity

    def _apply_competitors(self, campaign_id: UUID, writes: list[CompetitorPolicyWrite]) -> None:
        unique = {write.competitor_id: write for write in writes}
        known = self._campaigns.get_competitors(list(unique))
        if len(known) != len(unique):
            raise CampaignRejectedError("We don't know that competitor yet.")
        self._campaigns.replace_competitor_policies(
            campaign_id,
            [
                CampaignCompetitorPolicy(
                    campaign_id=campaign_id,
                    competitor_id=write.competitor_id,
                    association_type=_ASSOCIATION_TO_DB[write.association_type],
                    lookback_days=write.lookback_days,
                    action=write.action.value,
                )
                for write in unique.values()
            ],
        )

    def _requirements(self, campaign_id: UUID) -> CampaignRequirement:
        requirements = self._campaigns.get_requirements(campaign_id)
        if requirements is None:
            requirements = CampaignRequirement(campaign_id=campaign_id)
            self._campaigns.add_part(requirements)
        return requirements

    # ---- Presenting -------------------------------------------------------------

    def _present(self, campaign: Campaign) -> CampaignOut:
        requirements = self._campaigns.get_requirements(campaign.id)
        policy = self._campaigns.get_discovery_policy(campaign.id)
        funnel = self._campaigns.funnels([campaign.id]).get(campaign.id, Funnel())
        extraction = (
            (requirements.extraction_confidence or {}).get("fields", []) if requirements else []
        )
        readings = (
            (requirements.extraction_confidence or {}).get("category_readings", [])
            if requirements else []
        )
        return CampaignOut(
            id=campaign.id,
            brand_profile_id=campaign.brand_profile_id,
            status=CampaignStatusApi(campaign.status),
            step=_step(campaign.setup_step),
            title=campaign.title,
            product_id=campaign.product_id,
            raw_brief=campaign.raw_brief or "",
            objective=campaign.objective,
            budget_min=_float(campaign.budget_min),
            budget_max=_float(campaign.budget_max),
            currency=campaign.currency or "INR",
            starts_on=campaign.starts_on,
            ends_on=campaign.ends_on,
            preferred_platforms=campaign.preferred_platforms or [],
            content_formats=campaign.content_formats or [],
            requirements=_present_requirements(requirements),
            extraction=[ExtractionOut(**entry) for entry in extraction],
            category_readings=[CategoryReadingOut(**entry) for entry in readings],
            deliverable_suggestions=_suggestions(requirements),
            collaboration_model_suggestion=_model_suggestion(requirements),
            intent_reading=_intent_reading(campaign),
            parser_version=campaign.parser_version,
            parsed_at=campaign.parsed_at,
            confirmed_at=campaign.confirmed_at,
            is_discoverable=campaign.is_discoverable,
            discovery_policy=(
                DiscoveryPolicyOut(
                    mode=DiscoveryModeApi(policy.mode),
                    enable_fairness_rerank=policy.enable_fairness_rerank,
                    novelty_weight=float(policy.novelty_weight),
                    diversity_lambda=float(policy.diversity_lambda),
                )
                if policy
                else None
            ),
            competitor_policies=[
                CompetitorPolicyOut(
                    competitor=_present_competitor(entry),
                    association_type=_ASSOCIATION_FROM_DB.get(
                        row.association_type, CompetitorAssociation.PAID_PARTNERSHIP
                    ),
                    lookback_days=row.lookback_days,
                    action=CompetitorAction(row.action),
                )
                for row, entry in self._campaigns.list_competitor_policies(campaign.id)
            ],
            discovery_running=_discovery_running(campaign, funnel),
            published_at=campaign.published_at,
            updated_at=campaign.updated_at,
        )


def settle_deliverables(
    content_types: list[str], deliverables: list[dict], stored: list[dict]
) -> tuple[list[str], list[dict]]:
    """Keep `content_types` and `deliverables` in step when D08 is saved.

    - No deliverables (an older client): content_types as sent, deliverables stay [].
    - Deliverables sent: content_types become their distinct types.
    - The page echoes the requirements it was shown. A client that does not know deliverables
      sends them back unchanged while the person edits content_types; then content_types win:
      lines for removed types are dropped, a new type gets a count of 1.
    """
    if not deliverables:
        return content_types, []
    types = list(dict.fromkeys(line["content_type"] for line in deliverables))
    echoed = deliverables == stored and bool(content_types) and set(content_types) != set(types)
    if not echoed:
        return types, deliverables
    counts = {line["content_type"]: line["count"] for line in deliverables}
    wanted = list(dict.fromkeys(content_types))
    return wanted, [{"content_type": t, "count": counts.get(t, 1)} for t in wanted]


def _model_suggestion(requirements: CampaignRequirement | None) -> ModelSuggestion | None:
    stored = ((requirements.extraction_confidence or {}).get("collaboration_model_suggestion")
              if requirements else None)
    try:
        return ModelSuggestion(**stored) if stored else None
    except ValueError:  # a value the schema no longer accepts is not suggested
        return None


def _suggestions(requirements: CampaignRequirement | None) -> list[DeliverableCount]:
    stored = ((requirements.extraction_confidence or {}).get("deliverable_suggestions") or []
              if requirements else [])
    out = []
    for line in stored:
        try:
            out.append(DeliverableCount(**line))
        except ValueError:  # a value the schema no longer accepts is not suggested
            continue
    return out


def _intent_reading(campaign: Campaign) -> IntentReading | None:
    """The intents the matching reads this campaign as wanting (objective + brief words)."""
    from app.core import taxonomy
    from app.core.content_types import current_objective
    from app.core.matching.config import load_matching_config
    from app.services.pair_engine import wanted_intents

    settings = load_matching_config().scoring.intent
    wanted, words = wanted_intents(current_objective(campaign.objective),
                                   campaign.raw_brief or campaign.brief, settings)
    names = {t["id"]: t["name"] for t in taxonomy.load()["terms"] if t.get("kind") == "intent"}
    return IntentReading(
        wanted=[IntentShare(id=k, name=names.get(k, k), share=round(v, 4))
                for k, v in sorted(wanted.items(), key=lambda kv: (-kv[1], kv[0]))],
        words_found=words)


def _discovery_running(campaign: Campaign, funnel: Funnel) -> bool:
    """Published, but discovery hasn't written a score yet."""
    return campaign.status == CampaignStatus.PUBLISHED and not funnel.scored


def _present_requirements(requirements: CampaignRequirement | None) -> RequirementsOut:
    if requirements is None:
        return RequirementsOut()
    return RequirementsOut(
        category=requirements.category,
        target_age_min=requirements.target_age_min,
        target_age_max=requirements.target_age_max,
        geographies=requirements.geographies or [],
        languages=requirements.languages or [],
        platforms=requirements.platforms or [],
        content_types=requirements.content_types or [],
        min_followers=requirements.min_followers,
        max_rate_inr=_float(requirements.max_rate_inr),
        preferred_categories=requirements.preferred_categories or [],
        mandatory_constraints=requirements.mandatory_constraints or [],
        exclusivity_days=requirements.exclusivity_days,
        exclusivity_scope=requirements.exclusivity_scope,
        physical_attendance=requirements.physical_attendance,
        attendance_city=requirements.attendance_city,
        collaboration_model=requirements.collaboration_model,
        deliverables=requirements.deliverables or [],
        strict_budget=bool(requirements.strict_budget),
        confirmed_at=requirements.confirmed_at,
    )


def _present_summary(
    campaign: Campaign, funnel: Funnel, product_name: str | None
) -> CampaignSummaryOut:
    return CampaignSummaryOut(
        id=campaign.id,
        title=campaign.title,
        product_name=product_name,
        product_id=campaign.product_id,
        status=CampaignStatusApi(campaign.status),
        step=_step(campaign.setup_step),
        starts_on=campaign.starts_on,
        ends_on=campaign.ends_on,
        budget_max=_float(campaign.budget_max),
        matched=funnel.matched,
        invited=funnel.invited,
        signed=funnel.signed,
        committed_spend_inr=float(funnel.committed_spend_inr),
        discovery_running=_discovery_running(campaign, funnel),
        updated_at=campaign.updated_at,
    )


def _present_competitor(entry: CompetitorRegistry) -> CompetitorEntryOut:
    return CompetitorEntryOut(
        id=entry.id,
        parent_entity=entry.parent_entity,
        brand=entry.brand,
        product_line=entry.product_line,
        aliases=entry.aliases or [],
    )
