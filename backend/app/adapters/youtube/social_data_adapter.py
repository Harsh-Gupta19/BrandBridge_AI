from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any
from urllib.parse import unquote, urlparse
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
    verified_by_oauth: bool = False,
    token_expires_at: datetime | None = None,
) -> YouTubeImportResult:
    """Persist the combined YouTube OAuth JSON into BrandBridge social tables."""
    creator = db.scalar(
        sa.select(CreatorProfile).where(CreatorProfile.id == creator_id).with_for_update()
    )
    if creator is None:
        raise ValueError(f"Creator profile not found: {creator_id}")

    channel_id = _channel_id(payload)
    channel = _channel(payload)
    metadata = payload.get("metadata") or {}
    authorization = payload.get("authorization") or {}
    authentication = (payload.get("normalized") or {}).get("authentication") or {}
    oauth_verified = verified_by_oauth or (
        authentication.get("login_type") == "google_oauth" and bool(metadata.get("channel_id"))
    )
    captured_at = _parse_datetime(metadata.get("collected_at")) or datetime.now(UTC)
    videos = _videos(payload)
    for video in videos:
        owner = (video.get("snippet") or {}).get("channelId")
        normalized_owner = (video.get("_normalized") or {}).get("channel_id")
        if any(value and value != channel_id for value in (owner, normalized_owner)):
            raise ValueError("A video belongs to a different YouTube channel.")

    account = _upsert_social_account(
        db,
        creator_id=creator_id,
        channel_id=channel_id,
        handle=_handle(metadata, channel),
        scopes=authorization.get("scopes") or [],
        captured_at=captured_at,
        sync_status=_sync_status(payload),
        verified_by_oauth=oauth_verified,
        token_expires_at=token_expires_at or _token_expiry(authorization),
        token_ciphertext=_encrypted_tokens(authorization) if oauth_verified else None,
    )
    db.flush()
    is_current = account.last_synced_at == captured_at
    if is_current:
        _enrich_creator(creator, payload, captured_at)
    snapshot = _insert_metric_snapshot(db, account=account, payload=payload)
    content_count = (
        _upsert_content_items(
            db,
            creator_id=creator_id,
            social_account_id=account.id,
            videos=videos,
        )
        if is_current
        else 0
    )
    sync_log = IntegrationSyncLog(
        social_account_id=account.id,
        platform=Platform.YOUTUBE,
        request_class="YOUTUBE_OAUTH_IMPORT",
        status="SUCCESS",
    )
    db.add(sync_log)
    _insert_provider_logs(db, account, payload)
    db.commit()
    db.refresh(account)
    db.refresh(snapshot)
    db.refresh(sync_log)
    # Optional local shadow classification runs independently after the provider write.
    from app.services.output02_03_shadow import after_account_sync

    after_account_sync(db, account.id)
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
    captured_at: datetime,
    sync_status: str,
    verified_by_oauth: bool,
    token_expires_at: datetime | None,
    token_ciphertext: bytes | None = None,
) -> SocialAccount:
    account = db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.YOUTUBE,
            SocialAccount.external_account_id == channel_id,
        )
    )
    if account and account.creator_id != creator_id:
        raise ValueError("This YouTube channel is already connected to another creator.")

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

    if account.last_synced_at and captured_at < _aware(account.last_synced_at):
        return account
    account.handle = handle
    account.profile_url = profile_url
    account.account_type = None
    account.verified_by_oauth = bool(account.verified_by_oauth or verified_by_oauth)
    account.granted_scopes = scopes
    if token_expires_at is not None and verified_by_oauth:
        account.token_expires_at = _aware(token_expires_at)
    if token_ciphertext is not None and verified_by_oauth:
        account.token_ciphertext = token_ciphertext
    account.last_synced_at = captured_at
    account.sync_status = sync_status
    account.data_provenance = DataProvenance.AUTHORIZED_API
    return account


def _encrypted_tokens(authorization: dict[str, Any]) -> bytes | None:
    tokens = {
        name: authorization[name]
        for name in ("access_token", "refresh_token")
        if authorization.get(name)
    }
    if not tokens:
        return None
    if any(
        not isinstance(value, str) or not value.startswith("aes256gcm:")
        for value in tokens.values()
    ):
        raise ValueError("YouTube token persistence requires encrypted token values.")
    return json.dumps(tokens, separators=(",", ":")).encode("utf-8")


def _token_expiry(authorization: dict[str, Any]) -> datetime | None:
    # Older files saved remaining lifetime as expires_in; prefer their absolute expiry.
    absolute = authorization.get("token_expires_at") or authorization.get("expiry")
    if absolute:
        return _parse_datetime(absolute)
    received = _parse_datetime(authorization.get("token_received_at"))
    lifetime = authorization.get("original_expires_in")
    if lifetime is None:
        lifetime = authorization.get("expires_in")
    if received is None or isinstance(lifetime, bool):
        return None
    try:
        seconds = int(lifetime)
        return received + timedelta(seconds=seconds) if seconds >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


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
    normalized = payload.get("normalized") or {}
    captured_at = _parse_datetime(
        (payload.get("metadata") or {}).get("collected_at")
    ) or datetime.now(UTC)
    published = [
        timestamp
        for video in videos
        if (timestamp := _parse_datetime((video.get("snippet") or {}).get("publishedAt")))
    ]

    view_values = [
        value
        for value in (_int(item.get("viewCount")) for item in video_stats)
        if value is not None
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
    snapshot = SocialMetricSnapshot(
        social_account_id=account.id,
        captured_at=captured_at,
        followers=(
            None
            if channel_stats.get("hiddenSubscriberCount")
            else _int(channel_stats.get("subscriberCount"))
        ),
        total_content=_int(channel_stats.get("videoCount")),
        total_views=_int(channel_stats.get("viewCount")),
        sample_size=len(videos),
        sample_window_start=min(published) if published else None,
        sample_window_end=max(published) if published else None,
        average_views=_average(view_values),
        median_views=_decimal(median(view_values)) if view_values else None,
        average_likes=_average(like_values),
        average_comments=_average(comment_values),
        engagement_rate=_sample_engagement(video_stats),
        posts_last_30_days=_posts_last_30_days(videos, captured_at=captured_at),
        platform_specific={
            "provider": "youtube",
            "channel_id": account.external_account_id,
            "hidden_subscriber_count": channel_stats.get("hiddenSubscriberCount"),
            "analytics_status": (payload.get("youtube_analytics_api") or {}).get("status"),
            "analytics_column_headers": analytics_report.get("columnHeaders") or [],
            "analytics_rows": analytics_rows,
            "video_sample_external_ids": [video.get("id") for video in videos if video.get("id")],
            "channel_analytics": _safe_json(normalized.get("channel_analytics")),
            "country_analytics": _safe_json(normalized.get("country_analytics")),
            "demographics": _safe_json(normalized.get("demographics")),
            "analytics_reports": _safe_json(
                (payload.get("youtube_analytics_api") or {}).get("reports")
            ),
            "derived_creator_metrics": _safe_json(normalized.get("derived_creator_metrics") or {}),
            "topic_categories": (_channel(payload).get("topicDetails") or {}).get(
                "topicCategories", []
            ),
            "provenance": normalized.get("provenance") or {},
            "diagnostics": _safe_json(normalized.get("diagnostics") or {}),
            "collection_config": (payload.get("youtube_data_api_v3") or {}).get("collection_config")
            or {},
            "video_collection": (payload.get("youtube_data_api_v3") or {}).get("video_collection")
            or {},
            "valid_metric_counts": {
                "views": len(view_values),
                "likes": len(like_values),
                "comments": len(comment_values),
            },
            "engagement_formula": (
                "sum(likes + comments) / sum(views) for videos with all three counts"
            ),
            "activity_basis": "sampled videos relative to collected_at",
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
                CreatorContentItem.social_account_id == social_account_id,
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
        if content_details.get("duration"):
            item.media_type = _content_type(content_details["duration"])
        item.caption = (
            "\n\n".join(filter(None, [snippet.get("title"), snippet.get("description")]))
            or item.caption
        )
        normalized = video.get("_normalized") or {}
        transcript = normalized.get("transcript")
        if (
            isinstance(transcript, str)
            and transcript.strip()
            and normalized.get("transcript_status") in (None, "success")
        ):
            item.transcript = transcript.strip()
        item.published_at = _parse_datetime(snippet.get("publishedAt"))
        paid = (video.get("paidProductPlacementDetails") or {}).get("hasPaidProductPlacement")
        if not isinstance(paid, bool):
            paid = normalized.get("has_paid_product_placement")
        if not isinstance(paid, bool):
            paid = None
        if paid is True:
            item.organic_or_sponsored = "SPONSORED"
        elif not item.organic_or_sponsored:
            item.organic_or_sponsored = "UNKNOWN"
        item.metrics_json = {
            **(item.metrics_json or {}),
            **_safe_json(
                {
                    "provider": "youtube",
                    "video_url": f"https://www.youtube.com/watch?v={video_id}",
                    "description": snippet.get("description"),
                    "category_id": snippet.get("categoryId"),
                    "duration": content_details.get("duration"),
                    "statistics": video.get("statistics") or {},
                    "content_details": content_details,
                    "status": video.get("status") or {},
                    "thumbnails": snippet.get("thumbnails") or {},
                    "title": snippet.get("title"),
                    "tags": snippet.get("tags") or normalized.get("tags") or [],
                    "hashtags": normalized.get("hashtags") or [],
                    "default_language": snippet.get("defaultLanguage"),
                    "default_audio_language": snippet.get("defaultAudioLanguage"),
                    "analytics": normalized.get("analytics") or {},
                    "derived": normalized.get("derived") or {},
                    "has_paid_product_placement": paid,
                    "organic_or_sponsored_basis": (
                        "YouTube declared paid product placement"
                        if paid is True
                        else "No declared paid placement; existing classification preserved"
                    ),
                    "caption_available": normalized.get(
                        "caption_available", content_details.get("caption")
                    ),
                    "transcript_status": normalized.get("transcript_status", "not_requested"),
                    "transcript_language": normalized.get("transcript_language"),
                    "transcript_track_kind": normalized.get("transcript_track_kind"),
                    "media_type_basis": (
                        "duration heuristic <=180 seconds; not verified Shorts classification"
                    ),
                }
            ),
        }
        statistics = video.get("statistics") or {}
        item.view_count = _int(statistics.get("viewCount"))
        item.like_count = _int(statistics.get("likeCount"))
        item.comment_count = _int(statistics.get("commentCount"))
        # Lifetime shares are not in the Data API; Analytics only has a 30-day window.
        item.share_count = None
        item.data_provenance = DataProvenance.AUTHORIZED_API
        count += 1
    return count


def _channel_id(payload: dict[str, Any]) -> str:
    provider = (payload.get("metadata") or {}).get("provider")
    if provider and provider.lower() != "youtube":
        raise ValueError("Expected a YouTube payload.")
    value = (
        (payload.get("metadata") or {}).get("channel_id")
        or (payload.get("authorized_channel") or {}).get("channel_id")
        or _channel(payload).get("id")
    )
    if not value:
        raise ValueError("YouTube payload does not contain a channel id.")
    identities = [
        (payload.get("authorized_channel") or {}).get("channel_id"),
        _channel(payload).get("id"),
        ((payload.get("normalized") or {}).get("channel") or {}).get("id"),
    ]
    if any(identity and str(identity) != str(value) for identity in identities):
        raise ValueError("YouTube payload contains conflicting channel ids.")
    return str(value)


def _channel(payload: dict[str, Any]) -> dict[str, Any]:
    channel = (payload.get("youtube_data_api_v3") or {}).get("channel")
    if isinstance(channel, dict) and channel:
        return channel
    if isinstance(channel, list) and channel:
        return channel[0]
    normalized = (payload.get("normalized") or {}).get("channel") or {}
    authorized = payload.get("authorized_channel") or {}
    source = normalized or authorized
    return {
        "id": source.get("id") or source.get("channel_id"),
        "snippet": {
            "title": source.get("title"),
            "description": source.get("description"),
            "customUrl": source.get("custom_url"),
            "country": source.get("country"),
            "defaultLanguage": source.get("default_language"),
        },
        "statistics": source.get("statistics") or {},
        "topicDetails": source.get("topic_details") or {},
    }


def _videos(payload: dict[str, Any]) -> list[dict[str, Any]]:
    videos = (payload.get("youtube_data_api_v3") or {}).get("videos") or []
    normalized = {
        video["id"]: video
        for video in (payload.get("normalized") or {}).get("videos", [])
        if isinstance(video, dict) and video.get("id")
    }
    by_id = {
        video["id"]: dict(video) for video in videos if isinstance(video, dict) and video.get("id")
    }
    for video_id, video in normalized.items():
        if video_id not in by_id:
            by_id[video_id] = {
                "id": video_id,
                "snippet": {
                    "title": video.get("title"),
                    "description": video.get("description"),
                    "publishedAt": video.get("published_at"),
                    "channelId": video.get("channel_id"),
                    "tags": video.get("tags"),
                    "defaultLanguage": video.get("default_language"),
                    "defaultAudioLanguage": video.get("default_audio_language"),
                },
                "contentDetails": {"duration": video.get("duration_iso8601")},
                "statistics": video.get("statistics") or {},
            }
        by_id[video_id]["_normalized"] = dict(video)
    for transcript in (payload.get("youtube_transcripts") or {}).get("videos") or []:
        if not isinstance(transcript, dict):
            continue
        video = by_id.get(transcript.get("video_id"))
        if video is None:
            continue
        details = video.setdefault("_normalized", {})
        if not details.get("transcript"):
            for target, source in (
                ("transcript", "transcript"),
                ("transcript_status", "status"),
                ("transcript_language", "language"),
                ("transcript_track_kind", "track_kind"),
            ):
                details[target] = transcript.get(source)
    return list(by_id.values())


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
    daily_report = (analytics.get("reports") or {}).get("daily") or {}
    if isinstance(daily_report, dict):
        return daily_report
    return {}


def _video_statistics(video: dict[str, Any]) -> dict[str, Any]:
    return video.get("statistics") or {}


def _handle(metadata: dict[str, Any], channel: dict[str, Any]) -> str | None:
    raw = (channel.get("snippet") or {}).get("customUrl") or metadata.get("handle")
    if not raw:
        return None
    value = str(raw).strip()
    if value.startswith(("https://", "http://")):
        value = urlparse(value).path.strip("/")
    if (
        re.fullmatch(r"UC[A-Za-z0-9_-]{22}", value)
        or "/" in value
        or any(c.isspace() for c in value)
    ):
        return None
    return value.removeprefix("@")


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _decimal(value: int | float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _average(values: list[int]) -> Decimal | None:
    if not values:
        return None
    return _decimal(Decimal(sum(values)) / Decimal(len(values)))


def _engagement_rate(*, likes: int, comments: int, views: int) -> Decimal | None:
    if views <= 0:
        return None
    return (Decimal(likes + comments) / Decimal(views)).quantize(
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
    return _aware(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _posts_last_30_days(
    videos: list[dict[str, Any]], *, captured_at: datetime | None = None
) -> int:
    captured_at = captured_at or datetime.now(UTC)
    cutoff = captured_at - timedelta(days=30)
    count = 0
    for video in videos:
        published_at = _parse_datetime((video.get("snippet") or {}).get("publishedAt"))
        if published_at and cutoff <= published_at <= captured_at:
            count += 1
    return count


def _content_type(duration: str | None) -> ContentType:
    seconds = _duration_seconds(duration)
    if seconds is not None and 0 < seconds <= 180:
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


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _sample_engagement(statistics: list[dict[str, Any]]) -> Decimal | None:
    complete = [
        row
        for row in statistics
        if all(_int(row.get(key)) is not None for key in ("viewCount", "likeCount", "commentCount"))
    ]
    return _engagement_rate(
        views=sum(int(row["viewCount"]) for row in complete),
        likes=sum(int(row["likeCount"]) for row in complete),
        comments=sum(int(row["commentCount"]) for row in complete),
    )


def _safe_json(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _safe_json(item)
            for key, item in value.items()
            if key.lower()
            not in {
                "access_token",
                "refresh_token",
                "client_secret",
                "key",
                "authorization",
                "token",
            }
        }
    if isinstance(value, list):
        return [_safe_json(item) for item in value]
    if isinstance(value, str):
        return re.sub(
            r"(?i)((?:key|access_token|refresh_token|client_secret)=)[^&\s\"']+",
            r"\1[redacted]",
            value,
        )
    return value


def _provider_blocks(payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    data = payload.get("youtube_data_api_v3") or {}
    analytics = payload.get("youtube_analytics_api") or {}
    blocks = [("YOUTUBE_DATA", data), ("YOUTUBE_ANALYTICS", analytics)]
    for name, nested_name in (
        ("channel", "channel"),
        ("playlist_items", "playlist_items"),
        ("videos", "video_collection"),
        ("comments", "comments"),
        ("playlists", "playlists"),
    ):
        nested = data.get(nested_name) or {}
        latency = data.get(f"{name}_latency_ms", nested.get("latency_ms"))
        if latency is None:
            continue
        status = nested.get("status")
        if not isinstance(status, str) or not status:
            status = (
                "error" if nested.get("available") is False
                else "partial" if nested.get("errors")
                else "success"
            )
        if name == "comments" and not nested:
            status = "skipped"
            latency = None
        blocks.append(
            (f"YT_DATA_{name.upper()}", {
                "status": status,
                "latency_ms": latency,
                "error": nested.get("error"),
            })
        )
    blocks.extend(
        (f"YT_ANALYTICS_{name}"[:40], report)
        for name, report in (analytics.get("reports") or {}).items()
        if isinstance(report, dict) and report.get("status")
    )
    restricted = _channel(payload).get("_brandbridge_restricted_fields") or {}
    if restricted.get("available") is False:
        blocks.append(
            ("YT_CHANNEL_RESTRICTED", {"status": "error", "error": restricted.get("error")})
        )
    return blocks


def _latency_ms(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 <= value <= 2_147_483_647:
        return None
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _sync_status(payload: dict[str, Any]) -> str:
    data_status = (payload.get("youtube_data_api_v3") or {}).get("status")
    analytics_status = (payload.get("youtube_analytics_api") or {}).get("status")
    if data_status in {"error", "unavailable"}:
        return "ERROR"
    return (
        "PARTIAL"
        if any(
            block.get("status") in {"error", "partial", "unavailable"}
            for _, block in _provider_blocks(payload)
        )
        else "OK" if data_status == analytics_status == "success"
        else "UNKNOWN"
    )


def _insert_provider_logs(db: Session, account: SocialAccount, payload: dict[str, Any]) -> None:
    for request_class, block in _provider_blocks(payload):
        if not block.get("status"):
            continue
        error = block.get("error")
        status = str(block["status"]).upper()
        if status not in {"SUCCESS", "ERROR", "PARTIAL", "SKIPPED", "UNAVAILABLE"}:
            status = "UNKNOWN"
        db.add(
            IntegrationSyncLog(
                social_account_id=account.id,
                platform=Platform.YOUTUBE,
                request_class=request_class,
                status=status,
                error_category="PROVIDER_ERROR" if error else None,
                error_detail=str(_safe_json(error)) if error else None,
                latency_ms=_latency_ms(block.get("latency_ms")),
            )
        )


def _audience_report(report: Any, *, basis: str) -> dict[str, Any]:
    source = report if isinstance(report, dict) else {}
    rows = [row for row in (source.get("rows") or []) if isinstance(row, dict)]
    status = source.get("status")
    available = bool(rows) and status in (None, "success", "partial")
    request = source.get("request") or {}
    return {
        **source,
        "rows": rows,
        "available": available,
        "availability": (
            "available" if available
            else "empty_report" if status == "success" and not rows
            else "not_requested" if not source or status == "skipped"
            else "unavailable"
        ),
        "date_range": {
            "start_date": request.get("startDate"),
            "end_date": request.get("endDate"),
        },
        "basis": basis,
    }


def _enrich_creator(
    creator: CreatorProfile, payload: dict[str, Any], captured_at: datetime
) -> None:
    channel = _channel(payload)
    normalized = payload.get("normalized") or {}
    authorized = payload.get("authorized_channel") or {}
    snippet = channel.get("snippet") or {}
    videos = _videos(payload)
    derived = normalized.get("derived_creator_metrics") or {}
    summary = dict(creator.audience_summary or {})
    previous = summary.get("youtube") or {}
    previous_time = _parse_datetime(previous.get("captured_at"))
    if previous_time and captured_at < previous_time:
        return
    topics = (channel.get("topicDetails") or authorized.get("topic_details") or {}).get(
        "topicCategories"
    ) or []
    topic_map = {
        "Video_game_culture": "gaming",
        "Action_game": "gaming",
        "Action-adventure_game": "gaming",
        "Role-playing_video_game": "gaming",
        "Sports_game": "gaming",
        "Puzzle_video_game": "gaming",
        "Tourism": "travel",
        "Music": "music",
        "Sport": "sports",
        "Physical_fitness": "fitness",
        "Food": "food",
        "Fashion": "fashion",
        "Technology": "technology",
        "Entertainment": "entertainment",
        "Film": "entertainment",
        "Lifestyle_(sociology)": "lifestyle",
        "Hobby": "lifestyle",
    }
    categories = sorted(
        {
            topic_map[unquote(urlparse(topic).path.rsplit("/", 1)[-1])]
            for topic in topics
            if unquote(urlparse(topic).path.rsplit("/", 1)[-1]) in topic_map
        }
    )
    languages = {snippet.get("defaultLanguage") or authorized.get("default_language")}
    for video in videos:
        languages.update(
            (video.get("snippet") or {}).get(key)
            for key in ("defaultLanguage", "defaultAudioLanguage")
        )
    content_topics = sorted(
        {
            str(item[key])
            for key, items in (
                ("hashtag", derived.get("top_hashtags") or []),
                ("tag", derived.get("top_tags") or []),
            )
            for item in items
            if item.get(key)
        }
    )
    if not content_topics:
        content_topics = sorted(
            {
                str(tag)
                for video in videos
                for tag in ((video.get("snippet") or {}).get("tags") or [])
            }
            | {
                tag.lower()
                for video in videos
                for tag in re.findall(
                    r"#(\w+)",
                    " ".join(
                        filter(
                            None,
                            [
                                (video.get("snippet") or {}).get("title"),
                                (video.get("snippet") or {}).get("description"),
                            ],
                        )
                    ),
                )
            }
        )
    thumbnails = snippet.get("thumbnails") or {}
    image = next(
        (
            thumbnails[size].get("url")
            for size in ("high", "medium", "default")
            if thumbnails.get(size, {}).get("url")
        ),
        None,
    )
    country = snippet.get("country") or authorized.get("country")
    if country and (len(country) != 2 or not country.isalpha()):
        country = None
    proposed = {
        "display_name": snippet.get("title") or authorized.get("title"),
        "bio": snippet.get("description") or authorized.get("description"),
        "location": country,
        "country_code": country.upper() if country else None,
        "categories": categories,
        "languages": sorted(language for language in languages if language),
        "content_topics": content_topics,
        "content_formats": sorted(
            {
                _content_type((video.get("contentDetails") or {}).get("duration")).value
                for video in videos
                if (video.get("contentDetails") or {}).get("duration")
            }
        ),
        "profile_image_url": image,
    }
    managed = dict(previous.get("profile_fields") or {})
    changed = False
    for field, value in proposed.items():
        current = getattr(creator, field)
        if value and (not current or (field in managed and current == managed[field])):
            if current != value:
                setattr(creator, field, value)
                changed = True
            managed[field] = value
    enrichment = {
        "channel_id": _channel_id(payload),
        "captured_at": captured_at.isoformat(),
        "profile_fields": managed,
        "suggested_profile": proposed,
        "topic_categories": topics,
        "country_analytics": _audience_report(
            normalized.get("country_analytics"),
            basis="Country-level views during the reporting period; not follower residence",
        ),
        "demographics": _audience_report(
            normalized.get("demographics"),
            basis="Viewer percentages by ageGroup and gender during the reporting period",
        ),
        "provenance": normalized.get("provenance") or {},
        "content_format_basis": "duration heuristic; not verified Shorts classification",
    }
    if previous != enrichment:
        summary["youtube"] = _safe_json(enrichment)
        creator.audience_summary = summary
        changed = True
    if changed:
        creator.profile_version = (creator.profile_version or 1) + 1


# ---- Brand accounts (profile only, no posts) -----------------------------------------
# A brand account is read once at connect for its public profile and numbers. Each
# platform keeps its own read and save here, next to its creator pipeline.


def brand_profile_from_youtube(channel: dict[str, Any], handle: str | None) -> BrandAccountRead:
    """A brand's channel, from verify_authorized_channel() (signed in) or a public lookup.

    A public lookup (add by handle) has no statistics, so its numbers stay NULL.
    """
    statistics = channel.get("statistics") or {}
    channel_id = channel.get("channel_id")
    custom_url = (channel.get("custom_url") or "").strip().removeprefix("@") or None
    typed = (handle or "").strip().removeprefix("@") or None
    hidden = bool(statistics.get("hiddenSubscriberCount"))
    return BrandAccountRead(
        platform=Platform.YOUTUBE.value,
        external_account_id=channel_id,
        handle=custom_url or typed,
        display_name=channel.get("title"),
        description=(channel.get("description") or "").strip() or None,
        picture_url=channel.get("thumbnail_url"),
        country_code=channel.get("country") or None,
        # A channel can hide its subscriber count; then there is no number to show.
        followers=None if hidden else _int(statistics.get("subscriberCount")),
        total_content=_int(statistics.get("videoCount")),
        total_views=_int(statistics.get("viewCount")),
        profile_url=(
            f"https://www.youtube.com/@{custom_url}"
            if custom_url
            else f"https://www.youtube.com/channel/{channel_id}"
            if channel_id
            else None
        ),
        account_type="CHANNEL",
        platform_specific={
            "provider": "youtube",
            # The channel as read, as the platform returned it (AGENTS.md backend rule 5).
            "raw": channel,
            "channel_id": channel_id,
            "custom_url": channel.get("custom_url"),
            "channel_published_at": channel.get("published_at"),
            "default_language": channel.get("default_language"),
            "topic_categories": channel.get("topic_categories") or [],
            "hidden_subscriber_count": hidden,
        },
    )


def persist_brand_youtube(
    db: Session,
    *,
    brand_id: UUID,
    profile: BrandAccountRead,
    verified_by_oauth: bool,
    data_provenance: DataProvenance,
    token_expires_at: datetime | None = None,
) -> UUID:
    """Save a brand's YouTube account. Writes social_accounts (profile_kind BRAND),
    a social_metric_snapshots row (the channel's subscribers, videos and total views)
    and an integration_sync_logs row. No videos are read. Flushes; the caller commits.
    Returns the account id.

    Raises ValueError (message safe to show) when the account belongs to another creator or brand.
    """
    started = time.perf_counter()
    now = datetime.now(UTC)
    account = _find_brand_youtube_account(db, profile)
    if account is not None and (
        account.profile_kind != InitiatedBy.BRAND or account.profile_id != brand_id
    ):
        raise ValueError(
            "This YouTube channel is already connected to another profile on BrandBridge."
        )
    if account is None:
        account = SocialAccount(
            profile_id=brand_id,
            profile_kind=InitiatedBy.BRAND,
            platform=Platform.YOUTUBE,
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
            platform=Platform.YOUTUBE,
            request_class="YOUTUBE_BRAND_PROFILE",
            status="SUCCESS" if read else "SKIPPED",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    db.flush()
    return account.id


def _find_brand_youtube_account(db: Session, profile: BrandAccountRead) -> SocialAccount | None:
    """By channel id, else by handle (case-insensitive; a channel can rename its handle)."""
    if profile.external_account_id:
        found = db.scalar(
            sa.select(SocialAccount).where(
                SocialAccount.platform == Platform.YOUTUBE,
                SocialAccount.external_account_id == profile.external_account_id,
            )
        )
        if found is not None:
            return found
    if not profile.handle:
        return None
    return db.scalar(
        sa.select(SocialAccount).where(
            SocialAccount.platform == Platform.YOUTUBE,
            sa.func.lower(SocialAccount.handle) == profile.handle.lower(),
        )
    )
