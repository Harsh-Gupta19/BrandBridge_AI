"""Persist Instagram observations without inventing unavailable marketplace data."""

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType, DataProvenance, InitiatedBy, Platform
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from app.schemas.integration import BrandAccountRead


@dataclass(frozen=True)
class InstagramImportResult:
    social_account_id: UUID
    snapshot_id: UUID
    content_items_upserted: int
    sync_log_id: UUID


def persist_instagram_combined(
    db: Session,
    *,
    creator_id: UUID,
    payload: dict[str, Any],
    verified_by_oauth: bool = False,
    token_expires_at: datetime | None = None,
) -> InstagramImportResult:
    data = payload.get("instagram_api") or payload.get("normalized") or payload
    metadata = payload.get("metadata") or {}
    if data.get("provider", metadata.get("provider", "instagram")) != "instagram":
        raise ValueError("Expected an Instagram payload.")
    profile = data.get("profile") or {}
    account_id = str(profile.get("id") or "")
    if not account_id.isdigit() or len(account_id) > 128:
        raise ValueError("Instagram payload requires a numeric profile ID.")
    if metadata.get("instagram_user_id") and str(metadata["instagram_user_id"]) != account_id:
        raise ValueError("Instagram payload contains conflicting account IDs.")
    handle = profile.get("username")
    if handle and len(handle) > 120:
        raise ValueError("Instagram username is too long.")
    captured_at = _date((data.get("collection") or {}).get("finished_at"))
    captured_at = captured_at or _date(metadata.get("saved_at")) or datetime.now(UTC)
    media = _media(data, handle)
    creator = db.scalar(
        sa.select(CreatorProfile).where(CreatorProfile.id == creator_id).with_for_update()
    )
    if creator is None:
        raise ValueError(f"Creator profile not found: {creator_id}")
    account = db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.INSTAGRAM,
            SocialAccount.external_account_id == account_id,
        )
    )
    if account and account.creator_id != creator_id:
        raise ValueError("This Instagram account is already connected to another creator.")
    if account is None:
        account = SocialAccount(
            creator_id=creator_id,
            platform=Platform.INSTAGRAM,
            external_account_id=account_id,
            verified_by_oauth=False,
            granted_scopes=[],
            data_provenance=DataProvenance.AUTHORIZED_API,
        )
        db.add(account)
    current = not account.last_synced_at or captured_at >= _aware(account.last_synced_at)
    if current:
        account.handle = handle
        account.profile_url = f"https://www.instagram.com/{handle}/" if handle else None
        account.account_type = profile.get("account_type")
        account.verified_by_oauth = bool(account.verified_by_oauth or verified_by_oauth)
        permissions = (payload.get("authorization") or {}).get("permissions") or []
        account.granted_scopes = (
            [s.strip() for s in permissions.split(",") if s.strip()]
            if isinstance(permissions, str)
            else permissions
        )
        if verified_by_oauth and token_expires_at:
            account.token_expires_at = _aware(token_expires_at)
        account.last_synced_at = captured_at
        account.sync_status = "PARTIAL" if _partial(data, media) else "SUCCESS"
        _enrich_creator(creator, profile, media, captured_at, account_id, data)
    db.flush()
    snapshot = _snapshot(account, profile, media, captured_at, data)
    db.add(snapshot)
    content_count = _save_media(db, creator_id, account.id, media, captured_at) if current else 0
    sync_log = IntegrationSyncLog(
        social_account_id=account.id,
        platform=Platform.INSTAGRAM,
        request_class="INSTAGRAM_IMPORT",
        status="SUCCESS",
    )
    db.add(sync_log)
    latencies = (data.get("collection") or {}).get("latency_ms") or {}
    diagnostics = data.get("collection_diagnostics") or {}
    for name, partial, latency in [
        ("PROFILE", False, latencies.get("profile_latency_ms")),
        (
            "MEDIA",
            bool(diagnostics.get("media_pagination_errors")),
            latencies.get("media_pagination_latency_ms"),
        ),
        (
            "ACCOUNT_INSIGHTS",
            bool((data.get("account_insights") or {}).get("unavailable_metrics")),
            latencies.get("account_insights_latency_ms"),
        ),
        (
            "MEDIA_INSIGHTS",
            any((m.get("insight_collection") or {}).get("unavailable_metrics") for m in media)
            or bool(diagnostics.get("media_insight_errors")),
            latencies.get("media_normalization_latency_ms"),
        ),
    ]:
        status = "PARTIAL" if partial else "SUCCESS"
        if "INSIGHTS" in name and (data.get("collection") or {}).get("insights_enabled") is False:
            status = "SKIPPED"
        db.add(
            IntegrationSyncLog(
                social_account_id=account.id,
                platform=Platform.INSTAGRAM,
                request_class=f"INSTAGRAM_{name}",
                status=status,
                error_category="PROVIDER_UNAVAILABLE" if partial else None,
                error_detail="Some provider data was unavailable." if partial else None,
                latency_ms=latency,
            )
        )
    db.commit()
    for row in (account, snapshot, sync_log):
        db.refresh(row)
    # Optional local shadow classification runs independently after the provider write.
    from app.services.output02_03_shadow import after_account_sync

    after_account_sync(db, account.id)
    return InstagramImportResult(account.id, snapshot.id, content_count, sync_log.id)


def _media(data, handle):
    items = {}
    source = data.get("media") or []
    if isinstance(source, dict):
        source = source.get("data") or []
    for item in source:
        media_id = str(item.get("id") or "")
        if not media_id.isdigit() or len(media_id) > 160:
            raise ValueError("Instagram media requires a numeric ID.")
        owner = item.get("username")
        if handle and owner and owner.casefold() != handle.casefold():
            raise ValueError("Instagram media belongs to a different account.")
        items[media_id] = item
    return list(items.values())


def _snapshot(account, profile, media, captured_at, data):
    views = [_count((m.get("insights") or {}).get("views")) for m in media]
    likes = [_metric(m, "like_count", "likes") for m in media]
    comments = [_metric(m, "comments_count", "comments") for m in media]
    followers = _count(profile.get("followers_count"))
    interactions = [
        like + comment
        for like, comment in zip(likes, comments, strict=True)
        if like is not None and comment is not None
    ]
    rate = (
        Decimal(sum(interactions)) / Decimal(len(interactions) * followers)
        if followers and interactions
        else None
    )
    dates = [date for m in media if (date := _date(m.get("timestamp")))]
    known_views = [v for v in views if v is not None]
    insights = data.get("account_insights") or {}
    return SocialMetricSnapshot(
        social_account_id=account.id,
        captured_at=captured_at,
        followers=followers,
        total_content=_count(profile.get("media_count")),
        total_views=None,
        sample_size=len(media),
        sample_window_start=min(dates) if dates else None,
        sample_window_end=max(dates) if dates else None,
        average_views=_mean(views),
        median_views=Decimal(str(median(known_views))).quantize(Decimal("0.01"))
        if known_views
        else None,
        average_likes=_mean(likes),
        average_comments=_mean(comments),
        engagement_rate=rate.quantize(Decimal("0.0001"))
        if rate is not None and rate <= 1
        else None,
        posts_last_30_days=sum(captured_at - timedelta(days=30) <= d <= captured_at for d in dates),
        platform_specific={
            "provider": "instagram",
            "account_id": account.external_account_id,
            "following_count": _count(profile.get("following_count", profile.get("follows_count"))),
            "sample_media_ids": [m["id"] for m in media],
            "interaction_rate_by_followers": str(rate) if rate is not None else None,
            "engagement_formula": "mean(likes + comments per sampled post) / followers",
            "account_insights": _account_insights(insights),
            "collection": _safe(data.get("collection") or {}),
            "partial_collection": _partial(data, media),
            "views_basis": "per-media Insights views; lifetime account views unavailable",
        },
        data_provenance=DataProvenance.AUTHORIZED_API,
    )


def _save_media(db, creator_id, account_id, media, captured_at):
    for m in media:
        item = db.scalar(
            sa.select(CreatorContentItem).where(
                CreatorContentItem.creator_id == creator_id,
                CreatorContentItem.social_account_id == account_id,
                CreatorContentItem.external_content_id == str(m["id"]),
            )
        )
        if item is None:
            item = CreatorContentItem(
                creator_id=creator_id,
                social_account_id=account_id,
                external_content_id=str(m["id"]),
                organic_or_sponsored="UNKNOWN",
            )
            db.add(item)
        item.caption = m.get("caption")
        item.published_at = _date(m.get("timestamp"))
        item.media_type = _media_type(m)
        item.data_provenance = DataProvenance.AUTHORIZED_API
        if m.get("transcript"):
            item.transcript = m["transcript"]
        insights = m.get("insights") or {}
        item.view_count = _count(insights.get("views"))
        item.like_count = _metric(m, "like_count", "likes")
        item.comment_count = _metric(m, "comments_count", "comments")
        item.share_count = _count(insights.get("shares"))
        item.metrics_json = {
            **(item.metrics_json or {}),
            "provider": "instagram",
            "captured_at": captured_at.isoformat(),
            "permalink": m.get("permalink"),
            "media_type": m.get("media_type"),
            "media_product_type": m.get("media_product_type"),
            "like_count": _metric(m, "like_count", "likes"),
            "comments_count": _metric(m, "comments_count", "comments"),
            "insights": _safe(m.get("insights") or {}),
            "hashtags": m.get("hashtags") or [],
            "unavailable_metrics": [
                x.get("metric")
                for x in (m.get("insight_collection") or {}).get("unavailable_metrics", [])
                if isinstance(x, dict)
            ],
        }
    return len(media)


def _enrich_creator(creator, profile, media, captured_at, account_id, data):
    summary = dict(creator.audience_summary or {})
    previous = summary.get("instagram") or {}
    if previous.get("captured_at") and _date(previous["captured_at"]) > captured_at:
        return
    proposed = {
        "display_name": profile.get("name"),
        "bio": profile.get("biography"),
        "profile_image_url": profile.get("profile_picture_url"),
        "content_topics": sorted({tag for m in media for tag in (m.get("hashtags") or [])}),
        "content_formats": sorted({_media_type(m).value for m in media}),
    }
    managed = dict(previous.get("profile_fields") or {})
    skipped = {}
    for field, value in proposed.items():
        limit = {"display_name": 255, "profile_image_url": 500}.get(field)
        if limit and value and len(value) > limit:
            skipped[field] = "Source exceeds database field length; retained in suggested_profile."
            continue
        current = getattr(creator, field)
        if value and (not current or (field in managed and current == managed[field])):
            setattr(creator, field, value)
            managed[field] = value
    enrichment = {
        "account_id": account_id,
        "captured_at": captured_at.isoformat(),
        "profile_fields": managed,
        "skipped_profile_fields": skipped,
        "suggested_profile": proposed,
        "account_insights": _account_insights(data.get("account_insights") or {}),
        "provenance": "AUTHORIZED_API",
    }
    if enrichment != previous:
        summary["instagram"] = enrichment
        creator.audience_summary = summary
        creator.profile_version = (creator.profile_version or 1) + 1


def _account_insights(insights):
    return _safe(
        {
            key: insights.get(key)
            for key in ("period", "metrics", "follower_demographics", "available_metrics")
        }
    )


def _partial(data, media):
    diagnostics = data.get("collection_diagnostics") or {}
    return bool(
        diagnostics.get("media_pagination_errors")
        or diagnostics.get("media_insight_errors")
        or (data.get("account_insights") or {}).get("unavailable_metrics")
        or any((m.get("insight_collection") or {}).get("unavailable_metrics") for m in media)
    )


def _media_type(m):
    product = (m.get("media_product_type") or "").upper()
    kind = (m.get("media_type") or "").upper()
    if product == "REELS":
        return ContentType.REEL
    if product == "STORY":
        return ContentType.STORY
    return {
        "CAROUSEL_ALBUM": ContentType.CAROUSEL,
        "IMAGE": ContentType.POST,
        "VIDEO": ContentType.VIDEO,
    }.get(kind, ContentType.OTHER)


def _metric(m, field, insight):
    value = m.get(field)
    return _count(value if value is not None else (m.get("insights") or {}).get(insight))


def _safe(value):
    if isinstance(value, dict):
        return {
            k: _safe(v)
            for k, v in value.items()
            if k.lower()
            not in {
                "access_token",
                "refresh_token",
                "token",
                "client_secret",
                "authorization",
                "error",
                "reason",
                "raw",
                "paging",
            }
        }
    if isinstance(value, list):
        return [_safe(v) for v in value]
    if isinstance(value, str):
        return re.sub(
            r"(?i)(access_token|refresh_token|client_secret|key)=([^&\s]+)", r"\1=[REDACTED]", value
        )
    return value


def _aware(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _date(value):
    return _aware(datetime.fromisoformat(value.replace("Z", "+00:00"))) if value else None


def _count(value):
    if value is None:
        return None
    result = int(value)
    if result < 0:
        raise ValueError("Instagram counters cannot be negative.")
    return result


def _mean(values):
    known = [v for v in values if v is not None]
    return (Decimal(sum(known)) / Decimal(len(known))).quantize(Decimal("0.01")) if known else None


# ---- Brand accounts (profile only, no posts) -----------------------------------------
# A brand account is read once at connect for its public profile and numbers. Each
# platform keeps its own read and save here, next to its creator pipeline.


def brand_profile_from_instagram(profile: dict[str, Any]) -> BrandAccountRead:
    """A brand's Instagram professional account, from the Graph API ``/me`` read at sign-in."""
    username = (profile.get("username") or "").strip().removeprefix("@") or None
    return BrandAccountRead(
        platform=Platform.INSTAGRAM.value,
        external_account_id=str(profile["id"]) if profile.get("id") else None,
        handle=username,
        display_name=profile.get("name") or username,
        description=(profile.get("biography") or "").strip() or None,
        # Only present if the Graph API request asks for `website` (see instagram.get_profile).
        website_url=profile.get("website") or None,
        picture_url=profile.get("profile_picture_url"),
        followers=_count(profile.get("followers_count")),
        total_content=_count(profile.get("media_count")),
        profile_url=f"https://www.instagram.com/{username}/" if username else None,
        account_type=profile.get("account_type"),
        platform_specific={
            "provider": "instagram",
            # The profile as read, as the platform returned it (AGENTS.md backend rule 5).
            "raw": profile,
            "instagram_user_id": str(profile["id"]) if profile.get("id") else None,
            "account_type": profile.get("account_type"),
            "follows_count": _count(profile.get("follows_count")),
        },
    )


def brand_profile_from_instagram_handle(handle: str) -> BrandAccountRead:
    """D01 "Add by handle": Instagram has no public lookup, so only the handle is kept."""
    username = handle.strip().removeprefix("@")
    return BrandAccountRead(
        platform=Platform.INSTAGRAM.value,
        external_account_id=None,
        handle=username,
        profile_url=f"https://www.instagram.com/{username}/",
        platform_specific={"provider": "instagram", "added_by_handle": True},
    )


def persist_brand_instagram(
    db: Session,
    *,
    brand_id: UUID,
    profile: BrandAccountRead,
    verified_by_oauth: bool,
    data_provenance: DataProvenance,
    token_expires_at: datetime | None = None,
) -> UUID:
    """Save a brand's Instagram account. Writes social_accounts (profile_kind BRAND),
    a social_metric_snapshots row (its followers and media count)
    and an integration_sync_logs row. No posts are read. Flushes; the caller commits.
    Returns the account id.

    Raises ValueError (message safe to show) when the account belongs to another creator or brand.
    """
    started = time.perf_counter()
    now = datetime.now(UTC)
    account = _find_brand_instagram_account(db, profile)
    if account is not None and (
        account.profile_kind != InitiatedBy.BRAND or account.profile_id != brand_id
    ):
        raise ValueError(
            "This Instagram account is already connected to another profile on BrandBridge."
        )
    if account is None:
        account = SocialAccount(
            profile_id=brand_id,
            profile_kind=InitiatedBy.BRAND,
            platform=Platform.INSTAGRAM,
            granted_scopes=[],
            data_provenance=data_provenance,
        )
        db.add(account)
    account.external_account_id = profile.external_account_id or account.external_account_id
    account.handle = profile.handle or account.handle
    account.profile_url = profile.profile_url or account.profile_url
    account.account_type = profile.account_type or account.account_type
    account.verified_by_oauth = bool(account.verified_by_oauth or verified_by_oauth)
    account.data_provenance = data_provenance
    # Brand accounts keep no tokens: the profile is read once, at connect.
    account.token_ciphertext = None
    account.token_expires_at = (
        _aware(token_expires_at) if verified_by_oauth and token_expires_at else None
    )
    account.sync_status = "SUCCESS"
    account.last_synced_at = now
    db.flush()

    read = profile.external_account_id is not None
    if read:
        db.add(
            SocialMetricSnapshot(
                social_account_id=account.id,
                captured_at=now,
                followers=profile.followers,
                total_content=profile.total_content,
                total_views=profile.total_views,
                platform_specific={
                    # What D02 "What we found" shows; the same keys on every platform.
                    "display_name": profile.display_name,
                    "description": profile.description,
                    "picture_url": profile.picture_url,
                    "website_url": profile.website_url,
                    "country_code": profile.country_code,
                    **profile.platform_specific,
                },
                data_provenance=data_provenance,
            )
        )
    db.add(
        IntegrationSyncLog(
            social_account_id=account.id,
            platform=Platform.INSTAGRAM,
            request_class="INSTAGRAM_BRAND_PROFILE",
            status="SUCCESS" if read else "SKIPPED",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    db.flush()
    return account.id


def _find_brand_instagram_account(db: Session, profile: BrandAccountRead) -> SocialAccount | None:
    """By Instagram user id, else by handle (an account added by handle has no id)."""
    if profile.external_account_id:
        found = db.scalar(
            sa.select(SocialAccount).where(
                SocialAccount.platform == Platform.INSTAGRAM,
                SocialAccount.external_account_id == profile.external_account_id,
            )
        )
        if found is not None:
            return found
    if not profile.handle:
        return None
    return db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.INSTAGRAM,
            sa.func.lower(SocialAccount.handle) == profile.handle.lower(),
        )
    )
