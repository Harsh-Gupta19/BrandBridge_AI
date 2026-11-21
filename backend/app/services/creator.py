"""Creator service: the creator profile and its setup flow (A03 -> B09).

GET /creators/me, POST /creators and PUT /creators/{id} all land here. A save applies only
the sections the step sent, each to its own table:

    social_accounts  -> social_accounts, social_metric_snapshots, creator_content_items
                        (through the platform adapters, from a finished connection)
    profile          -> creator_profiles
    preferences      -> creator_preferences
    rate_card        -> rate_card_items, rate_card_bundles
    availability     -> creator_availability

then records the step, moves ``setup_step`` on and recomputes completeness.

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI
imports.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import vocab
from app.models.collaboration import Collaboration
from app.models.creator_availability import CreatorAvailability
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_preference import CreatorPreference
from app.models.creator_profile import CreatorProfile
from app.models.enums import CollaborationStatus, ContentType, Platform
from app.models.rate_card_bundle import RateCardBundle
from app.models.rate_card_item import RateCardItem
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.models.user import User
from app.repositories.creator_repo import CreatorRepository
from app.repositories.match_repo import MatchRepository
from app.repositories.representation_repo import RepresentationRepository
from app.repositories.social_repo import SocialRepository
from app.schemas.creator import (
    ApiPlatform,
    AvailabilityRangeModel,
    AvailabilityStatus,
    CollaborationType,
    CompletenessOut,
    ContentAnalysisOut,
    ContentAnalysisStatus,
    ContentFormat,
    ContentItemOut,
    ContentItemPage,
    CreatorClusterOut,
    CreatorCollaborationsOut,
    CreatorGender,
    CreatorMatchOut,
    CreatorPreferencesOut,
    CreatorPreferencesWrite,
    CreatorProfileFields,
    CreatorProfileOut,
    CreatorProfileStatus,
    CreatorProfileWrite,
    CreatorPublicOut,
    CreatorSetupStep,
    RateBundleModel,
    RateCardItemModel,
    RateCardWrite,
    RateFormat,
    SectionCompletenessOut,
    SocialAccountOut,
    SocialAccountStatus,
    SocialMetricsOut,
    TravelScope,
)
from app.services.content_analysis import analyse_content, language_code, sample_from_item
from app.services.creator_setup import (
    PUBLISH_THRESHOLD,
    SECTION_WEIGHTS,
    CompletenessFacts,
    advance,
    compute_completeness,
)
from app.services.social_connection import SocialConnectionService

# Profile fields that show where they came from (the "from Instagram" badges on B03).
SOURCED_FIELDS = ("display_name", "headline", "bio", "profile_image_url", "city")
CREATOR_SOURCE = "CREATOR"

# Rows written before rate_format existed: the B06 row each (platform, content_type) is.
_LEGACY_RATE_FORMATS: dict[tuple[Platform, ContentType], RateFormat] = {
    (Platform.YOUTUBE, ContentType.VIDEO): RateFormat.YOUTUBE_LONG_FORM,
    (Platform.YOUTUBE, ContentType.SHORT): RateFormat.YOUTUBE_SHORTS,
    (Platform.YOUTUBE, ContentType.OTHER): RateFormat.YOUTUBE_LIVE,
    (Platform.INSTAGRAM, ContentType.REEL): RateFormat.INSTAGRAM_REEL,
    (Platform.INSTAGRAM, ContentType.POST): RateFormat.INSTAGRAM_POST_AND_STORY,
    (Platform.INSTAGRAM, ContentType.STORY): RateFormat.INSTAGRAM_POST_AND_STORY,
    (Platform.INSTAGRAM, ContentType.CAROUSEL): RateFormat.INSTAGRAM_CAROUSEL,
    (Platform.INSTAGRAM, ContentType.OTHER): RateFormat.INSTAGRAM_LIVE,
    (Platform.BLUESKY, ContentType.POST): RateFormat.BLUESKY_POST,
}

# Category ids the YouTube adapter writes that the app spells differently.

_VALID_STEPS = {step.value for step in CreatorSetupStep}
_VALID_FORMATS = {fmt.value for fmt in ContentFormat}
# Stored values this API does not know (older seeds wrote e.g. BARTER_PLUS_FEE) are left out
# of the answer instead of failing the whole profile read.
_VALID_COLLABORATION_TYPES = {kind.value for kind in CollaborationType}
_API_PLATFORMS = {platform.value for platform in ApiPlatform}


# ---- Errors -------------------------------------------------------------------


class CreatorError(Exception):
    """Base class for creator failures the router knows how to translate."""


class CreatorNotFoundError(CreatorError):
    pass


class CreatorForbiddenError(CreatorError):
    pass


class ProfileIncompleteError(CreatorError):
    """Publishing below the completeness threshold."""


class InvalidRateCardError(CreatorError):
    """The message is safe to show the creator."""


class AccountRequiredError(CreatorError):
    """Setup can't move on until at least one social account is connected."""


# ---- Helpers ------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _float(value: Decimal | float | int | None) -> float | None:
    return None if value is None else float(value)


def rate_key(rate_format: str, label: str | None) -> str:
    """Stable id of a rate row; bundles point at rows with it (rateKey() in the frontend)."""
    return f"CUSTOM:{label or ''}" if rate_format == RateFormat.CUSTOM else rate_format


def _rate_format(item: RateCardItem) -> RateFormat:
    if item.rate_format in RateFormat.__members__.values():
        return RateFormat(item.rate_format)
    return _LEGACY_RATE_FORMATS.get(
        (Platform(item.platform), ContentType(item.content_type)), RateFormat.CUSTOM
    )


class CreatorService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._creators = CreatorRepository(db)
        self._social = SocialRepository(db)
        self._connections = SocialConnectionService(db)

    # ---- Queries ------------------------------------------------------------

    def get_profile_for(self, user: User) -> CreatorProfile | None:
        return self._creators.get_by_user(user.id)

    def get_mine(self, user: User) -> CreatorProfileOut | None:
        profile = self._creators.get_by_user(user.id)
        return None if profile is None else self._present(profile)

    def content_page(
        self,
        user: User,
        creator_id: UUID,
        *,
        platform: ApiPlatform | None,
        limit: int,
        offset: int,
    ) -> ContentItemPage:
        self._owned(user, creator_id)
        rows, total = self._social.content_page(
            creator_id,
            platform=Platform(platform.value) if platform else None,
            limit=limit,
            offset=offset,
        )
        return ContentItemPage(
            items=[_present_content_item(item, item_platform) for item, item_platform in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def public_view(
        self, viewer: User, creator_id: UUID, *, campaign_id: UUID | None = None
    ) -> CreatorPublicOut:
        """E04: the creator as a brand sees them. Discoverable profiles are visible to others;
        the owner always sees their own. The rule is the one discovery ranks by
        (``CreatorRepository.list_discoverable``), so every creator on a ranked list opens."""
        profile = self._creators.get(creator_id)
        if profile is None:
            raise CreatorNotFoundError(creator_id)
        is_me = profile.user_id == viewer.id
        if not is_me and not profile.is_discoverable:
            raise CreatorNotFoundError(creator_id)
        full = self._present(profile)
        rows, _total = self._social.content_page(creator_id, platform=None, limit=8, offset=0)
        active, total = (
            MatchRepository(self._db).collaboration_counts([creator_id]).get(creator_id, (0, 0))
        )
        completed = self._db.execute(
            select(func.count()).where(
                Collaboration.creator_id == creator_id,
                Collaboration.status == CollaborationStatus.COMPLETED,
            )
        ).scalar_one()
        clusters = [
            CreatorClusterOut(label=c.label, share=float(c.share), item_count=c.item_count)
            for c in RepresentationRepository(self._db).list_clusters(creator_id)
        ]
        match = None
        if campaign_id is not None:
            for row in MatchRepository(self._db).pair_scores(campaign_id, creator_id):
                if row.direction == "BRAND_TO_CREATOR":
                    match = CreatorMatchOut(
                        campaign_id=campaign_id,
                        match_score_id=row.id,
                        rank=row.final_rank,
                        reciprocal=_float(row.reciprocal_score),
                        brand_side=_float(row.brand_side_score),
                        creator_side=_float(row.creator_side_score),
                        semantic=_float(row.semantic_score),
                        eligibility_status=str(
                            getattr(row.eligibility_status, "value", row.eligibility_status)
                        ),
                    )
        return CreatorPublicOut(
            id=full.id,
            display_name=full.display_name,
            headline=full.headline,
            bio=full.bio,
            profile_image_url=full.profile_image_url,
            gender=full.gender if (full.gender_visible or is_me) else None,
            country_code=full.country_code,
            city=full.city,
            travel_scope=full.travel_scope,
            languages=full.languages,
            categories=full.categories,
            content_topics=full.content_topics,
            content_formats=full.content_formats,
            completeness_score=float(full.completeness.score),
            is_discoverable=full.is_discoverable,
            published_at=full.published_at,
            values_statement=full.preferences.values_statement,
            collaboration_types=full.preferences.collaboration_types,
            responds_within_hours=full.preferences.responds_within_hours,
            social_accounts=[
                a.model_copy(update={"permissions": [], "token_expires_at": None})
                for a in full.social_accounts
            ],
            rate_card=full.rate_card,
            bundles=full.bundles,
            availability=full.availability,
            collaborations=CreatorCollaborationsOut(active=int(active), completed=int(completed)),
            clusters=clusters,
            max_campaigns_month=full.preferences.max_campaigns_month,
            match=match,
            recent_content=[_present_content_item(item, platform) for item, platform in rows],
            is_me=is_me,
        )

    # ---- Commands -----------------------------------------------------------

    def create(self, user: User, body: CreatorProfileWrite) -> tuple[CreatorProfileOut, bool]:
        """First save. Creators who registered already have a profile; for them this is the
        same as an update, so a retried request never fails with "already exists"."""
        profile = self._creators.get_by_user(user.id)
        created = profile is None
        if profile is None:
            display_name = (body.profile.display_name if body.profile else None) or ""
            profile = self._creators.add(CreatorProfile(user_id=user.id, display_name=display_name))
            self._creators.ensure_preferences(profile.id)
            self._db.commit()
        return self._save(user, profile, body), created

    def update(self, user: User, creator_id: UUID, body: CreatorProfileWrite) -> CreatorProfileOut:
        return self._save(user, self._owned(user, creator_id), body)

    def _owned(self, user: User, creator_id: UUID) -> CreatorProfile:
        profile = self._creators.get(creator_id)
        if profile is None:
            raise CreatorNotFoundError(str(creator_id))
        if profile.user_id != user.id:
            raise CreatorForbiddenError(str(creator_id))
        return profile

    def _save(
        self, user: User, profile: CreatorProfile, body: CreatorProfileWrite
    ) -> CreatorProfileOut:
        creator_id = profile.id

        # 1. Connected accounts first: the adapters commit on their own and pre-fill the
        #    profile fields that later sections may overwrite.
        if body.social_accounts:
            for account in body.social_accounts:
                self._connections.import_connection(user, profile, account.connection_id)
            self._db.commit()
            profile = self._owned(user, creator_id)
            self._after_import(profile)

        # Every step after "Connect accounts", and leaving it, needs a connected account.
        if not self._social.list_connected_accounts(creator_id):
            self._db.rollback()
            raise AccountRequiredError(str(creator_id))

        # 2. The step's own sections.
        if body.profile is not None:
            self._apply_profile(profile, body.profile)
        if body.preferences is not None:
            self._apply_preferences(creator_id, body.preferences)
        if body.rate_card is not None:
            self._apply_rate_card(creator_id, body.rate_card)
        if body.availability is not None:
            self._apply_availability(creator_id, body.availability)

        # 3. Progress, completeness and publishing.
        accounts = self._social.list_connected_accounts(creator_id)
        if not profile.display_name.strip():
            profile.display_name = _fallback_name(accounts, user)
        completed = [step for step in profile.completed_steps or [] if step in _VALID_STEPS]
        if body.setup_step.value not in completed:
            completed.append(body.setup_step.value)
        profile.completed_steps = completed
        profile.setup_step = advance(
            CreatorSetupStep(profile.setup_step)
            if profile.setup_step in _VALID_STEPS
            else CreatorSetupStep.CONNECT_ACCOUNTS,
            body.setup_step,
            has_accounts=bool(accounts),
        ).value

        completeness = compute_completeness(self._facts(profile, accounts))
        profile.completeness_score = Decimal(str(completeness.score))
        if body.publish:
            if not completeness.can_publish:
                self._db.rollback()
                raise ProfileIncompleteError(str(completeness.score))
            profile.status = CreatorProfileStatus.PUBLISHED.value
            profile.published_at = profile.published_at or _now()
            if body.profile is None or "is_discoverable" not in body.profile.model_fields_set:
                profile.is_discoverable = True
        profile.profile_version = (profile.profile_version or 1) + 1
        self._db.commit()
        self._db.refresh(profile)
        return self._present(profile)

    # ---- Section writers ----------------------------------------------------

    def _after_import(self, profile: CreatorProfile) -> None:
        """Tidy what the adapters pre-filled and re-read the creator's posts."""
        accounts = self._social.list_connected_accounts(profile.id)
        steps = set(profile.completed_steps or [])

        profile.languages = list(
            dict.fromkeys(
                code for value in profile.languages or [] if (code := language_code(value))
            )
        )
        # The 20 shared categories; aliases ("technology", "health") are mapped, anything we
        # cannot place is kept as typed so a creator's own words are never thrown away.
        profile.categories = vocab.normalise_categories(profile.categories, keep_unknown=True)

        # Analysis of every post of every connected account.
        rows = self._social.content_for_analysis(profile.id, [account.id for account in accounts])
        samples = [
            sample_from_item(
                platform.value if platform else None,
                item.media_type.value if item.media_type else None,
                item.caption,
                item.transcript,
                item.metrics_json,
            )
            for item, platform in rows
        ]
        analysis = analyse_content(samples, analysed_at=_now())
        analysis["decision"] = (profile.content_analysis or {}).get("decision")
        profile.content_analysis = analysis

        # Until the creator picks formats on B04, show the formats their posts are in.
        detected = [entry["format"] for entry in analysis.get("detected_formats", [])]
        if CreatorSetupStep.CONTENT.value not in steps:
            profile.content_formats = detected
        else:
            profile.content_formats = [
                f for f in profile.content_formats or [] if f in _VALID_FORMATS
            ]

        # Badge each pre-filled field with the platform it came from.
        sources = dict(profile.field_sources or {})
        summary = profile.audience_summary or {}
        for account in accounts:
            suggested = (summary.get(account.platform.value.lower()) or {}).get(
                "suggested_profile"
            ) or {}
            for field in SOURCED_FIELDS:
                value = getattr(profile, field)
                if sources.get(field) == CREATOR_SOURCE or not value:
                    continue
                if suggested.get(field) == value:
                    sources[field] = account.platform.value
        profile.field_sources = sources
        self._db.flush()

    def _apply_profile(self, profile: CreatorProfile, fields: CreatorProfileFields) -> None:
        data = fields.model_dump(exclude_unset=True, mode="json")
        decision = data.pop("suggestion_decision", None)
        sources = dict(profile.field_sources or {})
        for name, value in data.items():
            if name == "display_name" and not value:
                continue  # NOT NULL; an empty name is rejected by the schema anyway
            if name in {
                "languages",
                "categories",
                "content_topics",
                "custom_formats",
                "content_formats",
            }:
                value = value or []
            if name == "gender_visible":
                value = bool(value)
            if name == "travel_scope":
                value = value or TravelScope.NONE.value
                profile.travel_willingness = value != TravelScope.NONE.value
            if name in SOURCED_FIELDS and getattr(profile, name) != value:
                sources[name] = CREATOR_SOURCE
            setattr(profile, name, value)
        profile.field_sources = sources
        if "suggestion_decision" in fields.model_fields_set:
            profile.content_analysis = {**(profile.content_analysis or {}), "decision": decision}

    def _apply_preferences(self, creator_id: UUID, preferences: CreatorPreferencesWrite) -> None:
        row = self._creators.ensure_preferences(creator_id)
        data = preferences.model_dump(exclude_unset=True, mode="json")
        if "collaboration_types" in data:
            row.preferred_models = data.pop("collaboration_types") or []
        if "excluded_categories" in data:
            # Canonical sensitive tags ("alcohol" -> "Alcohol") so R6 compares like with like.
            row.excluded_categories = vocab.normalise_sensitive_list(
                data.pop("excluded_categories") or []
            )
        if "min_rate_inr" in data:
            value = data.pop("min_rate_inr")
            row.min_rate_inr = None if value is None else Decimal(str(value))
        if data.get("is_paused") is None:
            data.pop("is_paused", None)
        for name, value in data.items():
            setattr(row, name, value)

    def _apply_rate_card(self, creator_id: UUID, rate_card: RateCardWrite) -> None:
        rows: list[RateCardItem] = []
        keys: set[str] = set()
        for item in rate_card.items:
            if not item.offered or item.rate_amount is None:
                continue  # only priced formats are stored; the rest come from the catalogue
            label = item.label.strip() if item.format == RateFormat.CUSTOM and item.label else None
            key = rate_key(item.format.value, label)
            if key in keys:
                raise InvalidRateCardError(f"{label or item.format.value} is listed twice.")
            keys.add(key)
            rows.append(
                RateCardItem(
                    platform=Platform(item.platform.value) if item.platform else Platform.MANUAL,
                    content_type=item.content_type,
                    rate_format=item.format.value,
                    label=label,
                    rate_amount=Decimal(str(item.rate_amount)),
                    is_negotiable=item.is_negotiable,
                    usage_days=item.usage_days,
                    currency="INR",
                    active=True,
                )
            )
        for bundle in rate_card.bundles:
            missing = [entry.rate_key for entry in bundle.items if entry.rate_key not in keys]
            if missing:
                raise InvalidRateCardError(
                    f'The bundle "{bundle.name}" includes a format you no longer offer.'
                )
        self._creators.replace_active_rates(creator_id, rows)
        self._creators.replace_bundles(
            creator_id,
            [
                RateCardBundle(
                    name=bundle.name.strip(),
                    items=[entry.model_dump() for entry in bundle.items],
                    price_inr=Decimal(str(bundle.price_inr)),
                    active=bundle.active,
                )
                for bundle in rate_card.bundles
            ],
        )

    def _apply_availability(self, creator_id: UUID, ranges: list[AvailabilityRangeModel]) -> None:
        self._creators.replace_availability(
            creator_id,
            [
                CreatorAvailability(
                    start_date=entry.start_date,
                    end_date=entry.end_date,
                    status=entry.status.value,
                    notes=(entry.notes or "").strip() or None,
                )
                for entry in ranges
            ],
        )

    # ---- Completeness -------------------------------------------------------

    def _facts(self, profile: CreatorProfile, accounts: list[SocialAccount]) -> CompletenessFacts:
        preferences = self._creators.get_preferences(profile.id) or CreatorPreference()
        rates = self._creators.list_active_rates(profile.id)
        return CompletenessFacts(
            completed_steps=frozenset(
                CreatorSetupStep(step)
                for step in profile.completed_steps or []
                if step in _VALID_STEPS
            ),
            has_accounts=bool(accounts),
            display_name=profile.display_name or "",
            headline=profile.headline,
            city=profile.city,
            languages=tuple(profile.languages or []),
            categories=tuple(profile.categories or []),
            content_formats=tuple(f for f in profile.content_formats or [] if f in _VALID_FORMATS),
            custom_formats=tuple(profile.custom_formats or []),
            has_priced_rate=any(rate.rate_amount and rate.rate_amount > 0 for rate in rates),
            min_rate_inr=_float(preferences.min_rate_inr),
            max_campaigns_month=preferences.max_campaigns_month,
            responds_within_hours=preferences.responds_within_hours,
            collaboration_types=tuple(preferences.preferred_models or []),
            excluded_categories=tuple(preferences.excluded_categories or []),
            values_statement=preferences.values_statement,
        )

    # ---- Presentation -------------------------------------------------------

    def _present(self, profile: CreatorProfile) -> CreatorProfileOut:
        accounts = self._social.list_connected_accounts(profile.id)
        account_ids = [account.id for account in accounts]
        snapshots = self._social.latest_snapshots(account_ids)
        counts = self._social.content_counts(account_ids)
        preferences = self._creators.get_preferences(profile.id) or CreatorPreference(
            preferred_models=[], excluded_categories=[], is_paused=False
        )
        completeness = compute_completeness(self._facts(profile, accounts))
        completed = [step for step in profile.completed_steps or [] if step in _VALID_STEPS]

        if profile.status == CreatorProfileStatus.PUBLISHED.value:
            status = CreatorProfileStatus.PUBLISHED
        elif completed or accounts:
            status = CreatorProfileStatus.DRAFT
        else:
            status = CreatorProfileStatus.NOT_STARTED

        analysis = dict(profile.content_analysis or {})
        if "status" not in analysis:
            analysis = {
                "status": (
                    ContentAnalysisStatus.NOT_AVAILABLE.value
                    if not accounts
                    else ContentAnalysisStatus.RUNNING.value
                )
            }

        return CreatorProfileOut(
            id=profile.id,
            user_id=profile.user_id,
            status=status,
            setup_step=(
                profile.setup_step
                if profile.setup_step in _VALID_STEPS
                else CreatorSetupStep.CONNECT_ACCOUNTS
            ),
            completed_steps=completed,
            completeness=CompletenessOut(
                score=completeness.score,
                publish_threshold=PUBLISH_THRESHOLD,
                sections=[
                    SectionCompletenessOut(
                        section=section, status=section_status, weight=SECTION_WEIGHTS[section]
                    )
                    for section, section_status in completeness.sections.items()
                ],
            ),
            display_name=profile.display_name,
            headline=profile.headline,
            gender=_gender(profile.gender),
            gender_visible=bool(profile.gender_visible),
            bio=profile.bio,
            profile_image_url=profile.profile_image_url,
            country_code=profile.country_code,
            city=profile.city,
            travel_scope=(
                profile.travel_scope
                if profile.travel_scope in TravelScope.__members__.values()
                else TravelScope.NONE
            ),
            languages=list(profile.languages or []),
            field_sources={
                field: source
                for field, source in (profile.field_sources or {}).items()
                if field in SOURCED_FIELDS and source in _API_PLATFORMS | {CREATOR_SOURCE}
            },
            categories=list(profile.categories or []),
            content_topics=list(profile.content_topics or [])[:50],
            content_formats=[f for f in profile.content_formats or [] if f in _VALID_FORMATS],
            custom_formats=list(profile.custom_formats or []),
            content_analysis=ContentAnalysisOut.model_validate(analysis),
            preferences=CreatorPreferencesOut(
                min_rate_inr=_float(preferences.min_rate_inr),
                max_campaigns_month=preferences.max_campaigns_month,
                responds_within_hours=preferences.responds_within_hours,
                collaboration_types=[
                    m for m in preferences.preferred_models or []
                    if m in _VALID_COLLABORATION_TYPES
                ],
                excluded_categories=list(preferences.excluded_categories or []),
                values_statement=preferences.values_statement,
                is_paused=bool(preferences.is_paused),
            ),
            rate_card=[
                _present_rate(rate) for rate in self._creators.list_active_rates(profile.id)
            ],
            bundles=[
                RateBundleModel(
                    id=str(bundle.id),
                    name=bundle.name,
                    items=bundle.items,
                    price_inr=float(bundle.price_inr),
                    active=bundle.active,
                )
                for bundle in self._creators.list_bundles(profile.id)
            ],
            availability=[
                AvailabilityRangeModel(
                    start_date=entry.start_date,
                    end_date=entry.end_date,
                    status=_availability_status(entry.status),
                    notes=entry.notes,
                )
                for entry in self._creators.list_availability(profile.id)
            ],
            social_accounts=[
                _present_account(
                    profile, account, snapshots.get(account.id), counts.get(account.id, 0)
                )
                for account in accounts
            ],
            is_discoverable=profile.is_discoverable,
            published_at=profile.published_at,
            updated_at=profile.updated_at,
        )


def _availability_status(value: object) -> AvailabilityStatus:
    """Stored rows may say BUSY or AWAY (seed data); the API has two states."""
    text = str(getattr(value, "value", value) or "").upper()
    return AvailabilityStatus.AVAILABLE if text == "AVAILABLE" else AvailabilityStatus.UNAVAILABLE


def _gender(value: str | None) -> CreatorGender | None:
    """A stored value this version knows, else None (the UI shows it as not set)."""
    return CreatorGender(value) if value in CreatorGender.__members__.values() else None


def _fallback_name(accounts: list[SocialAccount], user: User) -> str:
    for account in accounts:
        if account.handle:
            return account.handle
    local = user.email.split("@")[0]
    return (
        " ".join(
            part.capitalize()
            for part in local.replace("_", ".").replace("-", ".").split(".")
            if part
        )
        or local
    )


def _present_rate(rate: RateCardItem) -> RateCardItemModel:
    platform = Platform(rate.platform)
    return RateCardItemModel(
        format=_rate_format(rate),
        platform=ApiPlatform(platform.value) if platform.value in _API_PLATFORMS else None,
        content_type=rate.content_type,
        label=rate.label,
        offered=True,
        rate_amount=float(rate.rate_amount),
        is_negotiable=rate.is_negotiable,
        usage_days=rate.usage_days,
    )


def _present_account(
    profile: CreatorProfile,
    account: SocialAccount,
    snapshot: SocialMetricSnapshot | None,
    content_count: int,
) -> SocialAccountOut:
    platform = Platform(account.platform)
    summary = (profile.audience_summary or {}).get(platform.value.lower()) or {}
    suggested = summary.get("suggested_profile") or {}
    expires = account.token_expires_at
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if account.sync_status == "ERROR":
        status = SocialAccountStatus.FAILED
    elif not account.verified_by_oauth:
        status = SocialAccountStatus.PUBLIC
    elif expires is not None and expires < _now():
        status = SocialAccountStatus.EXPIRED
    else:
        status = SocialAccountStatus.VERIFIED
    return SocialAccountOut(
        id=account.id,
        platform=ApiPlatform(platform.value),
        handle=account.handle or account.external_account_id,
        display_name=suggested.get("display_name"),
        profile_url=account.profile_url,
        account_type=account.account_type,
        status=status,
        verified_by_oauth=account.verified_by_oauth,
        data_provenance=account.data_provenance,
        permissions=(
            ["read_posts_and_stats", "read_only"] if account.verified_by_oauth else ["public_data"]
        ),
        token_expires_at=expires,
        last_synced_at=account.last_synced_at,
        metrics=None if snapshot is None else _present_metrics(snapshot),
        content_items_count=content_count,
    )


def _present_metrics(snapshot: SocialMetricSnapshot) -> SocialMetricsOut:
    return SocialMetricsOut(
        followers=snapshot.followers,
        median_views=_float(snapshot.median_views),
        average_views=_float(snapshot.average_views),
        average_likes=_float(snapshot.average_likes),
        average_comments=_float(snapshot.average_comments),
        engagement_rate=_float(snapshot.engagement_rate),
        posts_last_30_days=snapshot.posts_last_30_days,
        sample_size=snapshot.sample_size,
        total_content=snapshot.total_content,
        captured_at=snapshot.captured_at,
    )


def _present_content_item(item: CreatorContentItem, platform: Platform | None) -> ContentItemOut:
    metrics: dict[str, Any] = item.metrics_json or {}
    url = next(
        (
            metrics[key]
            for key in ("video_url", "permalink", "post_url")
            if isinstance(metrics.get(key), str)
        ),
        None,
    )
    return ContentItemOut(
        id=item.id,
        platform=ApiPlatform(platform.value)
        if platform and platform.value in _API_PLATFORMS
        else None,
        external_content_id=item.external_content_id,
        media_type=item.media_type,
        caption=item.caption,
        published_at=item.published_at,
        url=url,
        view_count=item.view_count,
        like_count=item.like_count,
        comment_count=item.comment_count,
        share_count=item.share_count,
        organic_or_sponsored=item.organic_or_sponsored,
        data_provenance=item.data_provenance,
    )
