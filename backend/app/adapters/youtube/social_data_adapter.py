from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.enums import ContentType, DataProvenance, Platform
from app.models.integration_sync_log import IntegrationSyncLog
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot


@dataclass(frozen=True)
class YouTubeImportResult:
    social_account_id: UUID
    snapshot_id: UUID
    content_items_upserted: int
    sync_log_id: UUID


def persist_youtube_combined(
    db: Session,
    *,
    creator_id: UUID,
    payload: dict[str, Any],
) -> YouTubeImportResult:
    """Persist the combined YouTube OAuth JSON into BrandBridge social tables."""
    creator_exists = db.scalar(
        sa.select(sa.exists().where(CreatorProfile.id == creator_id))
    )
    if not creator_exists:
        raise ValueError(f"Creator profile not found: {creator_id}")

    channel_id = _channel_id(payload)
    channel = _channel(payload)
    metadata = payload.get("metadata") or {}
    authorization = payload.get("authorization") or {}

    account = _upsert_social_account(
        db,
        creator_id=creator_id,
        channel_id=channel_id,
        handle=_handle(metadata, channel),
        scopes=authorization.get("scopes") or [],
    )
    db.flush()
    snapshot = _insert_metric_snapshot(db, account=account, payload=payload)
    content_count = _upsert_content_items(
        db,
        creator_id=creator_id,
        social_account_id=account.id,
        videos=_videos(payload),
    )
    sync_log = IntegrationSyncLog(
        social_account_id=account.id,
        platform=Platform.YOUTUBE,
        request_class="YOUTUBE_OAUTH_IMPORT",
        status="SUCCESS",
    )
    db.add(sync_log)
    db.commit()
    db.refresh(account)
    db.refresh(snapshot)
    db.refresh(sync_log)
    return YouTubeImportResult(
        social_account_id=account.id,
        snapshot_id=snapshot.id,
        content_items_upserted=content_count,
        sync_log_id=sync_log.id,
    )


def _upsert_social_account(
    db: Session,
    *,
    creator_id: UUID,
    channel_id: str,
    handle: str | None,
    scopes: list[str],
) -> SocialAccount:
    account = db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.YOUTUBE,
            SocialAccount.external_account_id == channel_id,
        )
    )
    if account and account.creator_id != creator_id:
        raise ValueError("This YouTube channel is already connected to another creator.")

    now = datetime.now(UTC)
    profile_url = (
        f"https://www.youtube.com/@{handle}"
        if handle
        else f"https://www.youtube.com/channel/{channel_id}"
    )
    if account is None:
        account = SocialAccount(
            creator_id=creator_id,
            platform=Platform.YOUTUBE,
            external_account_id=channel_id,
            data_provenance=DataProvenance.AUTHORIZED_API,
        )
        db.add(account)

    account.handle = handle
    account.profile_url = profile_url
    account.account_type = "CHANNEL"
    account.verified_by_oauth = True
    account.granted_scopes = scopes
    account.last_synced_at = now
    account.sync_status = "SUCCESS"
    account.data_provenance = DataProvenance.AUTHORIZED_API
    return account


def _insert_metric_snapshot(
    db: Session,
    *,
    account: SocialAccount,
    payload: dict[str, Any],
) -> SocialMetricSnapshot:
    channel_stats = _channel_statistics(payload)
    videos = _videos(payload)
    video_stats = [_video_statistics(video) for video in videos]
    analytics_report = _analytics_report(payload)
    analytics_rows = analytics_report.get("rows") or []

    view_values = [
        value
        for value in (_int(item.get("viewCount")) for item in video_stats)
        if value
    ]
    like_values = [
        value
        for value in (_int(item.get("likeCount")) for item in video_stats)
        if value is not None
    ]
    comment_values = [
        value
        for value in (_int(item.get("commentCount")) for item in video_stats)
        if value is not None
    ]
    total_video_views = sum(view_values)
    total_video_likes = sum(like_values)
    total_video_comments = sum(comment_values)

    snapshot = SocialMetricSnapshot(
        social_account_id=account.id,
        followers=_int(channel_stats.get("subscriberCount")),
        total_content=_int(channel_stats.get("videoCount")),
        total_views=_int(channel_stats.get("viewCount")),
        sample_size=len(videos),
        sample_window_start=_analytics_window_edge(analytics_rows, first=True),
        sample_window_end=_analytics_window_edge(analytics_rows, first=False),
        average_views=_average(view_values),
        median_views=_decimal(median(view_values)) if view_values else None,
        average_likes=_average(like_values),
        average_comments=_average(comment_values),
        engagement_rate=_engagement_rate(
            likes=total_video_likes,
            comments=total_video_comments,
            views=total_video_views,
        ),
        posts_last_30_days=_posts_last_30_days(videos),
        platform_specific={
            "provider": "youtube",
            "channel_id": account.external_account_id,
            "hidden_subscriber_count": channel_stats.get("hiddenSubscriberCount"),
            "analytics_status": (payload.get("youtube_analytics_api") or {}).get("status"),
            "analytics_column_headers": analytics_report.get("columnHeaders") or [],
            "analytics_rows": analytics_rows,
            "video_sample_external_ids": [
                video.get("id") for video in videos if video.get("id")
            ],
        },
        data_provenance=DataProvenance.AUTHORIZED_API,
    )
    db.add(snapshot)
    return snapshot


def _upsert_content_items(
    db: Session,
    *,
    creator_id: UUID,
    social_account_id: UUID,
    videos: list[dict[str, Any]],
) -> int:
    count = 0
    for video in videos:
        video_id = video.get("id")
        if not video_id:
            continue
        item = db.scalar(
            sa.select(CreatorContentItem).where(
                CreatorContentItem.creator_id == creator_id,
                CreatorContentItem.external_content_id == video_id,
            )
        )
        if item is None:
            item = CreatorContentItem(
                creator_id=creator_id,
                external_content_id=video_id,
                data_provenance=DataProvenance.AUTHORIZED_API,
            )
            db.add(item)

        snippet = video.get("snippet") or {}
        content_details = video.get("contentDetails") or {}
        item.social_account_id = social_account_id
        item.media_type = _content_type(content_details.get("duration"))
        item.caption = snippet.get("title")
        item.transcript = None
        item.published_at = _parse_datetime(snippet.get("publishedAt"))
        item.organic_or_sponsored = "UNKNOWN"
        item.metrics_json = {
            "provider": "youtube",
            "video_url": f"https://www.youtube.com/watch?v={video_id}",
            "description": snippet.get("description"),
            "category_id": snippet.get("categoryId"),
            "duration": content_details.get("duration"),
            "statistics": video.get("statistics") or {},
            "content_details": content_details,
            "status": video.get("status") or {},
            "thumbnails": snippet.get("thumbnails") or {},
        }
        item.data_provenance = DataProvenance.AUTHORIZED_API
        count += 1
    return count


def _channel_id(payload: dict[str, Any]) -> str:
    value = (payload.get("metadata") or {}).get("channel_id") or (
        payload.get("authorized_channel") or {}
    ).get("channel_id")
    if not value:
        raise ValueError("YouTube payload does not contain a channel id.")
    return str(value)


def _channel(payload: dict[str, Any]) -> dict[str, Any]:
    channel = (payload.get("youtube_data_api_v3") or {}).get("channel") or []
    if isinstance(channel, dict):
        return channel
    if isinstance(channel, list):
        return channel[0] if channel else {}
    return {}


def _videos(payload: dict[str, Any]) -> list[dict[str, Any]]:
    videos = (payload.get("youtube_data_api_v3") or {}).get("videos") or []
    return [video for video in videos if isinstance(video, dict)]


def _channel_statistics(payload: dict[str, Any]) -> dict[str, Any]:
    return (
        _channel(payload).get("statistics")
        or (payload.get("authorized_channel") or {}).get("statistics")
        or {}
    )


def _analytics_report(payload: dict[str, Any]) -> dict[str, Any]:
    analytics = payload.get("youtube_analytics_api") or {}
    legacy_report = analytics.get("report")
    if isinstance(legacy_report, dict):
        return legacy_report
    daily_report = ((analytics.get("reports") or {}).get("daily") or {})
    if isinstance(daily_report, dict):
        return daily_report
    return {}


def _video_statistics(video: dict[str, Any]) -> dict[str, Any]:
    return video.get("statistics") or {}


def _handle(metadata: dict[str, Any], channel: dict[str, Any]) -> str | None:
    raw = metadata.get("handle") or (channel.get("snippet") or {}).get("customUrl")
    if not raw:
        return None
    return str(raw).removeprefix("@")


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _decimal(value: int | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _average(values: list[int]) -> Decimal | None:
    if not values:
        return None
    return _decimal(sum(values) / len(values))


def _engagement_rate(*, likes: int, comments: int, views: int) -> Decimal | None:
    if views <= 0:
        return None
    return Decimal((likes + comments) / views).quantize(
        Decimal("0.0001"),
        rounding=ROUND_HALF_UP,
    )


def _analytics_window_edge(
    rows: list[Any],
    *,
    first: bool,
) -> datetime | None:
    if not rows:
        return None
    row = rows[0] if first else rows[-1]
    if not row:
        return None
    if isinstance(row, dict):
        return _parse_date(str(row.get("day") or row.get("date") or ""))
    return _parse_date(str(row[0]))


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _posts_last_30_days(videos: list[dict[str, Any]]) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=30)
    count = 0
    for video in videos:
        published_at = _parse_datetime((video.get("snippet") or {}).get("publishedAt"))
        if published_at and published_at >= cutoff:
            count += 1
    return count


def _content_type(duration: str | None) -> ContentType:
    seconds = _duration_seconds(duration)
    if seconds is not None and seconds <= 60:
        return ContentType.SHORT
    return ContentType.VIDEO


def _duration_seconds(duration: str | None) -> int | None:
    if not duration or not duration.startswith("PT"):
        return None
    value = duration[2:]
    total = 0
    digits = ""
    for char in value:
        if char.isdigit():
            digits += char
            continue
        if not digits:
            continue
        amount = int(digits)
        digits = ""
        if char == "H":
            total += amount * 3600
        elif char == "M":
            total += amount * 60
        elif char == "S":
            total += amount
    return total
