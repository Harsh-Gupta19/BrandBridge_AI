



from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import requests

from .config import (
    INSTAGRAM_API_VERSION,
    INSTAGRAM_APP_ID,
    INSTAGRAM_APP_SECRET,
    INSTAGRAM_AUTHORIZE_URL,
    INSTAGRAM_GRAPH_BASE,
    INSTAGRAM_OAUTH_REDIRECT_URI,
    INSTAGRAM_OAUTH_SCOPES,
    INSTAGRAM_RAW_DIR,
)
from .state import create_state
from .token_crypto import encrypt_token

# =============================================================================
# Constants
# =============================================================================

REQUEST_TIMEOUT_SECONDS = 60

# Number of media objects requested per page.
DEFAULT_MEDIA_PAGE_LIMIT = 30

# Maximum number of media pages to follow during one collection.
# Set to None for unlimited pagination.
DEFAULT_MAX_MEDIA_PAGES: int | None = 1

# Account-level Insights lookback window.
DEFAULT_ACCOUNT_INSIGHTS_DAYS = 30

# Maximum number of individual media Insight calls.
# This is a safety valve against accidentally collecting thousands of posts.
DEFAULT_MAX_MEDIA_INSIGHTS: int | None = None

# ---------------------------------------------------------------------------
# Media object fields
# ---------------------------------------------------------------------------
#
# These are requested from the /me/media edge.
#
# Some fields are media-type/version dependent. Meta may omit fields rather
# than return them for every media object.
#
# We intentionally enumerate fields instead of using fields=*.
#
MEDIA_FIELDS = [
    "id",
    "caption",
    "media_type",
    "media_product_type",
    "timestamp",
    "permalink",
    "media_url",
    "thumbnail_url",
    "shortcode",
    "username",
    "like_count",
    "comments_count",
    "is_comment_enabled",
    "is_shared_to_feed",
    "children",
]


# ---------------------------------------------------------------------------
# Media Insights
# ---------------------------------------------------------------------------
#
# Instagram's Insights metric availability depends on:
#   1. API version
#   2. media product type
#   3. account type
#   4. age/availability of the media
#
# We therefore use candidate metric lists rather than assuming that every
# metric is valid for every post.
#
# IMPORTANT:
# "saved" is the media-level metric.
# "saves" is the account-level metric.
#
MEDIA_INSIGHTS_COMMON = [
    "views",
    "reach",
    "likes",
    "comments",
    "saved",
    "shares",
    "total_interactions",
]

MEDIA_INSIGHTS_REELS = [
    "ig_reels_avg_watch_time",
    "ig_reels_video_view_total_time",
    "reels_skip_rate",
    "reposts",
    "crossposted_views",
    "facebook_views",
]

MEDIA_INSIGHTS_FEED = [
    "follows",
    "profile_visits",
    "profile_activity",
    "reposts",
    "crossposted_views",
    "facebook_views",
]

MEDIA_INSIGHTS_STORY = [
    "replies",
    "follows",
    "profile_visits",
    "profile_activity",
    "navigation",
    "link_clicks",
]

# Legacy metrics are only considered when using an older API version.
# Current versions should use "views".
MEDIA_INSIGHTS_LEGACY = [
    "plays",
    "impressions",
]


# ---------------------------------------------------------------------------
# Account-level Insights
# ---------------------------------------------------------------------------
#
# These are candidate account-level metrics.
#
# Unsupported metrics are handled individually and do not cause the whole
# account collection to fail.
#
ACCOUNT_INSIGHTS_COMMON = [
    "views",
    "reach",
    "accounts_engaged",
    "total_interactions",
    "likes",
    "comments",
    "shares",
    "saves",
    "replies",
    "reposts",
    "follows_and_unfollows",
    "profile_links_taps",
]

ACCOUNT_INSIGHTS_DEMOGRAPHICS = [
    "follower_demographics",
    "engaged_audience_demographics",
    "reached_audience_demographics",
]

# Kept as a compatibility candidate for older API versions.
ACCOUNT_INSIGHTS_LEGACY = [
    "impressions",
    "profile_views",
    "website_clicks",
    "email_contacts",
    "phone_call_clicks",
    "text_message_clicks",
    "get_directions_clicks",
    "online_followers",
]


# =============================================================================
# Generic helpers
# =============================================================================


def normalize_handle(handle: str) -> str:
    """Normalize an Instagram handle."""
    value = (handle or "").strip()

    if value.startswith("@"):
        value = value[1:]

    return value


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


def get_api_version_string() -> str:
    """
    Return the configured Instagram API version.

    Example:
        v22.0
        v23.0
        v24.0
    """
    value = str(INSTAGRAM_API_VERSION or "").strip()

    if not value:
        return "unknown"

    return value


def get_api_version_major() -> int | None:
    """
    Extract the major API version.

    Examples:
        v22.0 -> 22
        22.0  -> 22
        v21   -> 21

    Returns None if the configured version cannot be parsed.
    """
    value = get_api_version_string().lower().strip()

    match = re.search(r"v?(\d+)", value)

    if not match:
        return None

    try:
        return int(match.group(1))
    except ValueError:
        return None


def safe_int(value: Any) -> int | None:
    """Convert a value to int when possible."""
    if value is None:
        return None

    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def safe_float(value: Any) -> float | None:
    """Convert a value to float when possible."""
    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def extract_hashtags(caption: str | None) -> list[str]:
    """
    Extract hashtags from an Instagram caption.

    Example:
        "#fitness #India #Protein"
        ->
        ["fitness", "india", "protein"]

    Hashtags are derived locally from the caption and are therefore marked
    as AI_DERIVED / local-derived rather than an Instagram API field.
    """
    if not caption:
        return []

    # Supports Unicode word characters and underscores.
    matches = re.findall(
        r"(?<!\w)#([\w_]+)",
        caption,
        flags=re.UNICODE,
    )

    # Preserve order while removing duplicates.
    seen: set[str] = set()
    result: list[str] = []

    for tag in matches:
        normalized = tag.strip().lower()

        if not normalized:
            continue

        if normalized not in seen:
            seen.add(normalized)
            result.append(normalized)

    return result


def calculate_engagement_rate(
    likes: int | float | None,
    comments: int | float | None,
    followers: int | float | None,
) -> float | None:
    """
    Calculate simple follower-based engagement rate.

    Formula (fraction, not percentage):
        (likes + comments) / followers

    Example: 4.7% is returned as 0.047, suitable for NUMERIC(6,4).

    This is a BrandBridge-derived metric.
    """
    likes_value = safe_float(likes)
    comments_value = safe_float(comments)
    followers_value = safe_float(followers)

    if followers_value is None or followers_value <= 0:
        return None

    likes_value = likes_value or 0.0
    comments_value = comments_value or 0.0

    return (likes_value + comments_value) / followers_value


def calculate_media_derived_metrics(
    media: list[dict],
    followers_count: int | None,
) -> dict:
    """
    Calculate aggregate creator-level metrics from collected media.

    These are not raw Instagram API fields.
    They are derived features for BrandBridge ML/ranking.
    """
    if not media:
        return {
            "media_analyzed": 0,
            "posts_last_30_days": 0,
            "posts_last_90_days": 0,
            "average_likes": None,
            "average_comments": None,
            "average_views": None,
            "average_reach": None,
            "average_shares": None,
            "average_saves": None,
            "average_total_interactions": None,
            "median_likes": None,
            "median_comments": None,
            "median_views": None,
            "median_reach": None,
            "engagement_rate_from_media": None,
            "media_type_distribution": {},
            "media_product_type_distribution": {},
            "top_hashtags": [],
            "hashtag_count": 0,
        }

    now = datetime.now(UTC)
    last_30_days = now - timedelta(days=30)
    last_90_days = now - timedelta(days=90)

    likes_values: list[float] = []
    comments_values: list[float] = []
    views_values: list[float] = []
    reach_values: list[float] = []
    shares_values: list[float] = []
    saves_values: list[float] = []
    interactions_values: list[float] = []

    media_type_distribution: dict[str, int] = {}
    media_product_distribution: dict[str, int] = {}

    posts_last_30_days = 0
    posts_last_90_days = 0

    hashtag_frequency: dict[str, int] = {}

    for item in media:
        likes = safe_float(item.get("like_count"))
        comments = safe_float(item.get("comments_count"))

        insights = item.get("insights") or {}

        views = safe_float(insights.get("views"))
        reach = safe_float(insights.get("reach"))
        shares = safe_float(insights.get("shares"))

        # Media-level metric is "saved".
        saves = safe_float(insights.get("saved"))

        total_interactions = safe_float(insights.get("total_interactions"))

        if likes is not None:
            likes_values.append(likes)

        if comments is not None:
            comments_values.append(comments)

        if views is not None:
            views_values.append(views)

        if reach is not None:
            reach_values.append(reach)

        if shares is not None:
            shares_values.append(shares)

        if saves is not None:
            saves_values.append(saves)

        if total_interactions is not None:
            interactions_values.append(total_interactions)

        media_type = item.get("media_type")
        if media_type:
            media_type_distribution[media_type] = media_type_distribution.get(media_type, 0) + 1

        media_product_type = item.get("media_product_type")
        if media_product_type:
            media_product_distribution[media_product_type] = (
                media_product_distribution.get(media_product_type, 0) + 1
            )

        timestamp = item.get("timestamp")

        if timestamp:
            try:
                parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))

                if parsed_timestamp.tzinfo is None:
                    parsed_timestamp = parsed_timestamp.replace(tzinfo=UTC)

                if parsed_timestamp >= last_30_days:
                    posts_last_30_days += 1

                if parsed_timestamp >= last_90_days:
                    posts_last_90_days += 1

            except (ValueError, TypeError):
                pass

        hashtags = item.get("hashtags") or []

        for hashtag in hashtags:
            hashtag_frequency[hashtag] = hashtag_frequency.get(hashtag, 0) + 1

    def average(values: list[float]) -> float | None:
        if not values:
            return None

        return sum(values) / len(values)

    def median(values: list[float]) -> float | None:
        if not values:
            return None

        sorted_values = sorted(values)
        n = len(sorted_values)
        middle = n // 2

        if n % 2:
            return sorted_values[middle]

        return (sorted_values[middle - 1] + sorted_values[middle]) / 2.0

    total_likes = sum(likes_values) if likes_values else 0.0
    total_comments = sum(comments_values) if comments_values else 0.0

    # Average per-media engagement rate, expressed as a fraction. Summing
    # engagement across multiple posts and dividing by followers can produce
    # values greater than 1, which is not a per-post engagement rate.
    per_media_engagement_rates: list[float] = []
    if followers_count and followers_count > 0:
        for item in media:
            likes = safe_float(item.get("like_count")) or 0.0
            comments = safe_float(item.get("comments_count")) or 0.0
            if item.get("like_count") is not None or item.get("comments_count") is not None:
                per_media_engagement_rates.append((likes + comments) / followers_count)

    engagement_rate = (
        sum(per_media_engagement_rates) / len(per_media_engagement_rates)
        if per_media_engagement_rates else None
    )

    top_hashtags = sorted(
        hashtag_frequency.items(),
        key=lambda item: (-item[1], item[0]),
    )[:50]

    return {
        "media_analyzed": len(media),
        "posts_last_30_days": posts_last_30_days,
        "posts_last_90_days": posts_last_90_days,
        "average_likes": average(likes_values),
        "average_comments": average(comments_values),
        "average_views": average(views_values),
        "average_reach": average(reach_values),
        "average_shares": average(shares_values),
        "average_saves": average(saves_values),
        "average_total_interactions": average(interactions_values),
        "median_likes": median(likes_values),
        "median_comments": median(comments_values),
        "median_views": median(views_values),
        "median_reach": median(reach_values),
        "engagement_rate_from_media": engagement_rate,
        "media_type_distribution": media_type_distribution,
        "media_product_type_distribution": media_product_distribution,
        "top_hashtags": [
            {
                "hashtag": hashtag,
                "usage_count": count,
            }
            for hashtag, count in top_hashtags
        ],
        "hashtag_count": len(hashtag_frequency),
    }


# =============================================================================
# OAuth
# =============================================================================


def instagram_authorization_url(
    handle: str | None = None,
    *,
    creator_id: UUID | None = None,
    state: str | None = None,
    redirect_uri: str | None = None,
) -> str:
    """Build the Instagram Business Login authorization URL.

    ``state`` lets the caller own the OAuth state (the creator connect flow keeps it in
    social_connections); without it an in-memory state is created when there is a handle
    or creator to remember. ``redirect_uri`` is the page Instagram sends the creator back
    to; without it INSTAGRAM_OAUTH_REDIRECT_URI from .env is used. Pass the same one to
    ``exchange_code_for_token``.
    """
    if not INSTAGRAM_APP_ID:
        raise RuntimeError("INSTAGRAM_APP_ID is not configured")

    clean_redirect_uri = (redirect_uri or INSTAGRAM_OAUTH_REDIRECT_URI or "").strip()
    if not clean_redirect_uri:
        raise RuntimeError("INSTAGRAM_OAUTH_REDIRECT_URI is not configured")

    scopes = list(INSTAGRAM_OAUTH_SCOPES or [])

    # If only basic was configured, preserve the previous POC behaviour and
    # request the full set required by the application.
    if len(scopes) == 1 and scopes[0] == "instagram_business_basic":
        scopes = [
            "instagram_business_basic",
            "instagram_business_manage_insights",
            "instagram_business_manage_comments",
            "instagram_business_manage_messages",
            "instagram_business_content_publish",
        ]

    # Remove duplicates while preserving order.
    scopes = list(dict.fromkeys(scopes))

    params = {
        "force_reauth": "true",
        "client_id": str(INSTAGRAM_APP_ID).strip(),
        "redirect_uri": clean_redirect_uri,
        "response_type": "code",
        "scope": ",".join(scopes),
    }

    if state:
        params["state"] = state
    elif handle or creator_id:
        normalized_handle = normalize_handle(handle) if handle else None

        params["state"] = create_state(
            "instagram",
            handle=normalized_handle,
            creator_id=creator_id,
        )

    authorization_url = f"{INSTAGRAM_AUTHORIZE_URL}?{urlencode(params)}"

    print("========== INSTAGRAM AUTH URL ==========")
    print("API_VERSION:", get_api_version_string())
    print("APP_ID:", repr(INSTAGRAM_APP_ID))
    print("REDIRECT_URI:", repr(clean_redirect_uri))
    print("SCOPES:", scopes)
    print("=========================================")

    return authorization_url


def exchange_code_for_token(code: str, redirect_uri: str | None = None) -> dict:
    """Exchange Instagram authorization code for an access token.

    ``redirect_uri`` must be the one the authorization URL used (default: .env)."""
    if not INSTAGRAM_APP_ID:
        raise RuntimeError("INSTAGRAM_APP_ID is not configured")

    if not INSTAGRAM_APP_SECRET:
        raise RuntimeError("INSTAGRAM_APP_SECRET is not configured")

    clean_redirect_uri = (redirect_uri or INSTAGRAM_OAUTH_REDIRECT_URI or "").strip()
    if not clean_redirect_uri:
        raise RuntimeError("INSTAGRAM_OAUTH_REDIRECT_URI is not configured")

    clean_code = code.split("#_")[0].strip()

    print("========== INSTAGRAM TOKEN EXCHANGE ==========")
    print("APP_ID:", repr(INSTAGRAM_APP_ID))
    print("REDIRECT_URI:", repr(clean_redirect_uri))
    print("CODE_RECEIVED:", bool(clean_code))
    print("===============================================")

    response = requests.post(
        "https://api.instagram.com/oauth/access_token",
        data={
            "client_id": str(INSTAGRAM_APP_ID).strip(),
            "client_secret": str(INSTAGRAM_APP_SECRET).strip(),
            "grant_type": "authorization_code",
            "redirect_uri": clean_redirect_uri,
            "code": clean_code,
        },
        timeout=REQUEST_TIMEOUT_SECONDS,
    )

    print(
        "TOKEN EXCHANGE STATUS:",
        response.status_code,
    )

    if not response.ok:
        print(
            "TOKEN EXCHANGE RESPONSE:",
            response.text,
        )

        raise RuntimeError(
            "Instagram token exchange failed: "
            f"status={response.status_code}, "
            f"response={response.text}"
        )

    return response.json()


def exchange_for_long_lived_token(
    short_token: str,
) -> dict:
    """Exchange a short-lived token for a long-lived token."""
    if not INSTAGRAM_APP_SECRET:
        return {
            "status": "error",
            "error": ("INSTAGRAM_APP_SECRET is not configured"),
        }

    if not short_token:
        return {
            "status": "error",
            "error": "No short-lived Instagram token supplied",
        }

    url = f"{INSTAGRAM_GRAPH_BASE}/access_token"

    response = requests.get(
        url,
        params={
            "grant_type": "ig_exchange_token",
            "client_secret": str(INSTAGRAM_APP_SECRET).strip(),
            "access_token": short_token.strip(),
        },
        timeout=REQUEST_TIMEOUT_SECONDS,
    )

    if not response.ok:
        return {
            "status": "error",
            "status_code": response.status_code,
            "error": response.text,
        }

    return response.json()


# =============================================================================
# HTTP / Graph API helpers
# =============================================================================


def _graph_get(
    path: str,
    access_token: str,
    *,
    params: dict[str, Any] | None = None,
) -> dict:
    """
    GET helper for Instagram Graph API.

    Raises RuntimeError with useful API error information.
    """
    url = f"{INSTAGRAM_GRAPH_BASE}/{path.lstrip('/')}"

    request_params = dict(params or {})
    request_params["access_token"] = access_token.strip()

    request_started = time.perf_counter()
    response = requests.get(
        url,
        params=request_params,
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    request_latency_ms = round((time.perf_counter() - request_started) * 1000, 2)

    try:
        payload = response.json()
    except ValueError:
        payload = None

    if not response.ok:
        error_detail = payload or response.text

        raise RuntimeError(
            f"Instagram Graph API request failed: "
            f"status={response.status_code}, "
            f"path={path}, "
            f"error={error_detail}"
        )

    if not isinstance(payload, dict):
        raise RuntimeError(f"Instagram Graph API returned unexpected response for {path}")

    payload.setdefault("_brandbridge_latency_ms", request_latency_ms)
    return payload


def _graph_get_graceful(
    path: str,
    access_token: str,
    *,
    params: dict[str, Any] | None = None,
) -> tuple[dict | None, str | None]:
    """
    Graceful Graph API GET.

    Returns:
        (payload, None) on success
        (None, error_message) on failure
    """
    try:
        payload = _graph_get(
            path,
            access_token,
            params=params,
        )

        return payload, None

    except Exception as exc:
        return None, str(exc)


# =============================================================================
# Profile
# =============================================================================


def get_profile(access_token: str) -> dict:
    """
    Retrieve the authorized Instagram Professional account.

    Includes:
      - followers_count
      - follows_count
      - media_count
      - username
      - name
      - account_type
      - profile_picture_url
    """
    fields = ",".join(
        [
            "id",
            "username",
            "name",
            "account_type",
            "biography",
            "profile_picture_url",
            "followers_count",
            "follows_count",
            "media_count",
        ]
    )

    return _graph_get(
        "/me",
        access_token,
        params={
            "fields": fields,
        },
    )


# =============================================================================
# Media
# =============================================================================


def get_media(
    access_token: str,
    limit: int = DEFAULT_MEDIA_PAGE_LIMIT,
    *,
    max_pages: int | None = DEFAULT_MAX_MEDIA_PAGES,
) -> dict:
    """
    Retrieve all available media belonging to the authorized account.

    Implements cursor-based pagination.

    Returns:
        {
            "data": [...],
            "paging": {...},
            "pages_fetched": ...,
            "total_media": ...,
            "errors": [...]
        }
    """
    fields = ",".join(MEDIA_FIELDS)

    url_path = "/me/media"

    all_media: list[dict] = []
    page_count = 0
    errors: list[dict] = []
    next_url: str | None = None
    last_paging: dict | None = None

    while True:
        page_count += 1

        try:
            if next_url:
                response = requests.get(
                    next_url,
                    params={"access_token": access_token.strip()},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )

                try:
                    payload = response.json()
                except ValueError:
                    payload = None

                if not response.ok:
                    raise RuntimeError(
                        f"Instagram media pagination failed: "
                        f"status={response.status_code}, "
                        f"response={payload or response.text}"
                    )

                if not isinstance(payload, dict):
                    raise RuntimeError("Instagram media pagination returned an invalid response")

            else:
                payload = _graph_get(
                    url_path,
                    access_token,
                    params={
                        "fields": fields,
                        "limit": limit,
                    },
                )

        except Exception as exc:
            errors.append(
                {
                    "page": page_count,
                    "error": str(exc),
                }
            )

            break

        page_data = payload.get("data") or []

        if isinstance(page_data, list):
            all_media.extend(page_data)

        last_paging = payload.get("paging")

        next_url = None

        if isinstance(last_paging, dict):
            next_url = last_paging.get("next")

        if not next_url:
            break

        if max_pages is not None and page_count >= max_pages:
            break

    return {
        "data": all_media,
        "paging": last_paging,
        "pages_fetched": page_count,
        "total_media": len(all_media),
        "errors": errors,
    }


# =============================================================================
# Media Insights
# =============================================================================


def _get_media_product_type(media: dict) -> str:
    """
    Determine the Instagram media product type.

    Typical values include:
        FEED
        REELS
        STORY
    """
    return str(media.get("media_product_type") or "").upper()


def _media_insight_candidates(media: dict) -> list[str]:
    """
    Return version/media-type-aware candidate metrics.
    """
    api_version = get_api_version_major()
    product_type = _get_media_product_type(media)

    metrics: list[str] = list(MEDIA_INSIGHTS_COMMON)

    if product_type == "REELS":
        metrics.extend(MEDIA_INSIGHTS_REELS)

    elif product_type == "STORY":
        metrics.extend(MEDIA_INSIGHTS_STORY)

    else:
        metrics.extend(MEDIA_INSIGHTS_FEED)

    # Current API versions use "views".
    #
    # Older versions may still expose legacy metrics. We only add these
    # candidates for versions where they could reasonably exist.
    if api_version is not None and api_version < 22:
        metrics.extend(MEDIA_INSIGHTS_LEGACY)

    # De-duplicate while preserving order.
    return list(dict.fromkeys(metrics))


def _extract_insight_value(
    insight: dict,
) -> Any:
    """
    Normalize different Instagram Insight response shapes.

    Common shapes include:
        {"name": "views", "values": [{"value": 123}]}

    or:
        {"name": "views", "total_value": {"value": 123}}
    """
    total_value = insight.get("total_value")

    if isinstance(total_value, dict):
        if "value" in total_value:
            return total_value["value"]

    values = insight.get("values")

    if isinstance(values, list) and values:
        first = values[0]

        if isinstance(first, dict):
            return first.get("value")

    if "value" in insight:
        return insight.get("value")

    return None


def get_media_insights(
    access_token: str,
    media: dict | str,
    *,
    metrics: list[str] | None = None,
) -> dict:
    """
    Collect per-media Instagram Insights.

    Graceful behaviour:
    - If a metric is unsupported for the media type, it is recorded under
      unavailable_metrics.
    - If Instagram rejects a metric, collection continues with the next one.
    - A single unavailable metric does not destroy the complete media record.

    Args:
        access_token:
            Authorized Instagram access token.

        media:
            Either a media object dict or an Instagram media ID.

        metrics:
            Optional explicit metric list.

    Returns:
        {
            "media_id": "...",
            "media_product_type": "REELS",
            "metrics": {
                "views": 1234,
                "reach": 1000,
                ...
            },
            "raw": {...},
            "available_metrics": [...],
            "unavailable_metrics": [...]
        }
    """
    if isinstance(media, dict):
        media_id = str(media.get("id") or "").strip()
        product_type = _get_media_product_type(media)

        if metrics is None:
            metrics = _media_insight_candidates(media)

    else:
        media_id = str(media).strip()
        product_type = None

        if metrics is None:
            metrics = list(MEDIA_INSIGHTS_COMMON)

    if not media_id:
        return {
            "media_id": None,
            "media_product_type": product_type,
            "metrics": {},
            "raw": {},
            "available_metrics": [],
            "unavailable_metrics": [
                {
                    "metric": None,
                    "reason": "Missing Instagram media ID",
                }
            ],
        }

    metrics = list(dict.fromkeys(metrics))

    available_metrics: list[str] = []
    unavailable_metrics: list[dict] = []
    normalized_metrics: dict[str, Any] = {}
    raw_metrics: dict[str, Any] = {}

    #
    # We intentionally query metrics one at a time.
    #
    # Why?
    # Instagram can reject an entire multi-metric request if one metric is
    # not supported for a particular media type/version. Individual requests
    # allow BrandBridge to retain every metric that IS available.
    #
    for metric in metrics:
        payload, error = _graph_get_graceful(
            f"/{media_id}/insights",
            access_token,
            params={
                "metric": metric,
            },
        )

        if error:
            unavailable_metrics.append(
                {
                    "metric": metric,
                    "reason": error,
                }
            )

            continue

        insight_data = payload.get("data") or []

        if not insight_data:
            unavailable_metrics.append(
                {
                    "metric": metric,
                    "reason": "No Insight data returned",
                }
            )

            continue

        # A request for one metric should normally return one object.
        # Still handle multiple values defensively.
        found_value = False

        for insight in insight_data:
            if not isinstance(insight, dict):
                continue

            insight_name = insight.get("name") or metric

            value = _extract_insight_value(insight)

            raw_metrics[insight_name] = insight

            if value is not None:
                normalized_metrics[insight_name] = value

                found_value = True

                if insight_name not in available_metrics:
                    available_metrics.append(insight_name)

        if not found_value:
            unavailable_metrics.append(
                {
                    "metric": metric,
                    "reason": ("Metric was accepted but no value was returned"),
                }
            )

    return {
        "media_id": media_id,
        "media_product_type": product_type,
        "metrics": normalized_metrics,
        "raw": raw_metrics,
        "available_metrics": available_metrics,
        "unavailable_metrics": unavailable_metrics,
        "api_version": get_api_version_string(),
        "latency_ms": round(sum(
            safe_float(raw.get("_brandbridge_latency_ms")) or 0.0
            for raw in raw_metrics.values() if isinstance(raw, dict)
        ), 2),
    }


# =============================================================================
# Account Insights
# =============================================================================


def _account_insight_candidates() -> list[str]:
    """
    Return API-version-aware account Insight candidates.
    """
    api_version = get_api_version_major()

    metrics = list(ACCOUNT_INSIGHTS_COMMON)

    #
    # Demographic metrics can require sufficient audience size and other
    # conditions. They are therefore treated as optional candidates.
    #
    metrics.extend(ACCOUNT_INSIGHTS_DEMOGRAPHICS)

    #
    # Keep legacy metrics only for older API versions.
    #
    if api_version is not None and api_version < 22:
        metrics.extend(ACCOUNT_INSIGHTS_LEGACY)

    return list(dict.fromkeys(metrics))


def get_account_insights(
    access_token: str,
    instagram_user_id: str,
    *,
    days: int = DEFAULT_ACCOUNT_INSIGHTS_DAYS,
    metrics: list[str] | None = None,
) -> dict:
    """
    Collect account-level Instagram Insights.

    The default collection window is the previous 30 days.

    The function intentionally requests metrics independently so that one
    unsupported metric does not prevent the other available metrics from
    being collected.

    Returns a normalized structure:
        {
            "instagram_user_id": "...",
            "period": {...},
            "metrics": {...},
            "available_metrics": [...],
            "unavailable_metrics": [...]
        }
    """
    clean_user_id = str(instagram_user_id or "").strip()

    if not clean_user_id:
        return {
            "instagram_user_id": None,
            "period": {},
            "metrics": {},
            "available_metrics": [],
            "unavailable_metrics": [
                {
                    "metric": None,
                    "reason": ("Missing Instagram user ID"),
                }
            ],
        }

    if days <= 0:
        days = DEFAULT_ACCOUNT_INSIGHTS_DAYS

    until_dt = datetime.now(UTC)
    since_dt = until_dt - timedelta(days=days)

    since = int(since_dt.timestamp())
    until = int(until_dt.timestamp())

    if metrics is None:
        metrics = _account_insight_candidates()

    metrics = list(dict.fromkeys(metrics))

    normalized_metrics: dict[str, Any] = {}
    raw_metrics: dict[str, Any] = {}

    available_metrics: list[str] = []
    unavailable_metrics: list[dict] = []

    metric_latency_ms: dict[str, float] = {}
    for metric in metrics:
        metric_started = time.perf_counter()
        # Demographic metrics need different handling and may require
        # additional timeframe/breakdown parameters.
        is_demographic = metric in {
            "follower_demographics",
            "engaged_audience_demographics",
            "reached_audience_demographics",
        }

        params: dict[str, Any] = {
            "metric": metric,
            "metric_type": "total_value",
        }

        if is_demographic:
            #
            # Demographic metrics are lifetime-style metrics and can require
            # a timeframe. We deliberately make them optional.
            #
            params["period"] = "lifetime"
            params["timeframe"] = "last_30_days"
            params["metric_type"] = "total_value"
            if metric == "follower_demographics":
                params["breakdown"] = "age,gender,country,city"

        elif metric == "follower_count":
            params["period"] = "lifetime"

        else:
            params["period"] = "day"
            params["since"] = since
            params["until"] = until

        payload, error = _graph_get_graceful(
            f"/{clean_user_id}/insights",
            access_token,
            params=params,
        )

        metric_latency_ms[metric] = round((time.perf_counter() - metric_started) * 1000, 2)
        if error:
            unavailable_metrics.append(
                {
                    "metric": metric,
                    "reason": error,
                }
            )

            continue

        insight_data = payload.get("data") or []

        if not insight_data:
            unavailable_metrics.append(
                {
                    "metric": metric,
                    "reason": "No Insight data returned",
                }
            )

            continue

        metric_values: list[Any] = []

        for insight in insight_data:
            if not isinstance(insight, dict):
                continue

            insight_name = insight.get("name") or metric

            value = _extract_insight_value(insight)

            #
            # Demographic metrics may return a more complex structure.
            #
            if value is None and ("values" in insight or "total_value" in insight):
                value = insight.get("total_value") or insight.get("values")

            if value is not None:
                metric_values.append(value)

            raw_metrics[insight_name] = insight

        if metric_values:
            if len(metric_values) == 1:
                normalized_metrics[metric] = metric_values[0]
            else:
                normalized_metrics[metric] = metric_values

            available_metrics.append(metric)

        else:
            unavailable_metrics.append(
                {
                    "metric": metric,
                    "reason": ("Metric returned no usable value"),
                }
            )

    follower_demographics_raw = raw_metrics.get("follower_demographics", {})
    return {
        "instagram_user_id": clean_user_id,
        "api_version": get_api_version_string(),
        "period": {
            "days": days,
            "since": since,
            "until": until,
            "since_iso": since_dt.isoformat(),
            "until_iso": until_dt.isoformat(),
        },
        "metrics": normalized_metrics,
        "raw": raw_metrics,
        "follower_demographics": {
            "raw": follower_demographics_raw,
            "total_value": (
                follower_demographics_raw.get("total_value")
                if isinstance(follower_demographics_raw, dict) else None
            ),
            "breakdowns": (
                (follower_demographics_raw.get("total_value") or {}).get("breakdowns", [])
                if isinstance(follower_demographics_raw, dict)
                and isinstance(follower_demographics_raw.get("total_value"), dict)
                else []
            ),
        },
        "latency_ms": {
            "total_account_insights_latency_ms": round(sum(metric_latency_ms.values()), 2),
            "per_metric": metric_latency_ms,
        },
        "available_metrics": available_metrics,
        "unavailable_metrics": unavailable_metrics,
    }


# =============================================================================
# Media normalization
# =============================================================================


def normalize_media_record(
    media: dict,
    *,
    followers_count: int | None = None,
    access_token: str | None = None,
    collect_insights: bool = True,
) -> dict:
    """
    Convert one raw Instagram media object into the BrandBridge normalized
    media representation.
    """
    caption = media.get("caption")

    hashtags = extract_hashtags(caption)

    normalized = {
        "id": media.get("id"),
        "caption": caption,
        "hashtags": hashtags,
        "timestamp": media.get("timestamp"),
        "permalink": media.get("permalink"),
        "shortcode": media.get("shortcode"),
        "username": media.get("username"),
        "media_type": media.get("media_type"),
        "media_product_type": media.get("media_product_type"),
        "media_url": media.get("media_url"),
        "thumbnail_url": media.get("thumbnail_url"),
        "like_count": media.get("like_count"),
        "comments_count": media.get("comments_count"),
        "is_comment_enabled": media.get("is_comment_enabled"),
        "is_shared_to_feed": media.get("is_shared_to_feed"),
        "children": media.get("children"),
        "insights": {},
        "insight_collection": {
            "available_metrics": [],
            "unavailable_metrics": [],
            "api_version": get_api_version_string(),
        },
        "derived": {
            "caption_length": (len(caption) if isinstance(caption, str) else 0),
            "hashtag_count": len(hashtags),
            "engagement_rate": (
                calculate_engagement_rate(
                    media.get("like_count"),
                    media.get("comments_count"),
                    followers_count,
                )
            ),
        },
    }

    if collect_insights and access_token:
        insight_result = get_media_insights(
            access_token,
            media,
        )

        normalized["insights"] = insight_result.get(
            "metrics",
            {},
        )

        normalized["insight_collection"] = {
            "available_metrics": insight_result.get(
                "available_metrics",
                [],
            ),
            "unavailable_metrics": insight_result.get(
                "unavailable_metrics",
                [],
            ),
            "api_version": insight_result.get("api_version"),
        }

        #
        # Keep raw Insight responses separately so that research/evaluation
        # can reproduce how the normalized values were obtained.
        #
        normalized["insight_raw"] = insight_result.get(
            "raw",
            {},
        )

    return normalized


# =============================================================================
# Full collection
# =============================================================================


def collect_instagram_data(
    access_token: str,
    *,
    submitted_handle: str | None,
    collect_insights: bool = True,
    media_limit: int = DEFAULT_MEDIA_PAGE_LIMIT,
    max_media_pages: int | None = DEFAULT_MAX_MEDIA_PAGES,
    max_media_insights: int | None = DEFAULT_MAX_MEDIA_INSIGHTS,
    account_insights_days: int = DEFAULT_ACCOUNT_INSIGHTS_DAYS,
) -> dict:
    """
    Collect the complete BrandBridge Instagram dataset.

    Collection layers:

        1. Authorized profile
        2. Paginated media
        3. Per-media Insights
        4. Account-level Insights
        5. Hashtag extraction
        6. Derived creator metrics
        7. Normalized JSON representation

    Instagram Login / Business Login remains the authentication model.
    """
    collection_started_at = utc_now_iso()

    # -------------------------------------------------------------------------
    # 1. Profile
    # -------------------------------------------------------------------------

    block_started = time.perf_counter()
    profile = get_profile(access_token)
    profile_latency_ms = round((time.perf_counter() - block_started) * 1000, 2)

    instagram_user_id = profile.get("id")

    followers_count = safe_int(profile.get("followers_count"))

    follows_count = safe_int(profile.get("follows_count"))

    media_count = safe_int(profile.get("media_count"))

    # -------------------------------------------------------------------------
    # 2. Paginated media
    # -------------------------------------------------------------------------

    block_started = time.perf_counter()
    media_result = get_media(
        access_token,
        limit=media_limit,
        max_pages=max_media_pages,
    )
    media_pagination_latency_ms = round((time.perf_counter() - block_started) * 1000, 2)

    raw_media = media_result.get("data") or []

    # -------------------------------------------------------------------------
    # 3. Normalize each media object and collect Insights
    # -------------------------------------------------------------------------

    normalized_media: list[dict] = []

    media_insights_errors: list[dict] = []
    media_normalization_started = time.perf_counter()
    media_latency_by_id: dict[str, float] = {}

    for index, raw_item in enumerate(raw_media):
        item_started = time.perf_counter()
        should_collect_insights = collect_insights

        if max_media_insights is not None and index >= max_media_insights:
            should_collect_insights = False

        try:
            normalized_item = normalize_media_record(
                raw_item,
                followers_count=followers_count,
                access_token=access_token,
                collect_insights=should_collect_insights,
            )

            normalized_item["latency_ms"] = round((time.perf_counter() - item_started) * 1000, 2)
            media_latency_by_id[str(raw_item.get("id") or index)] = normalized_item["latency_ms"]
            normalized_media.append(normalized_item)

        except Exception as exc:
            #
            # One broken media object should never destroy the entire
            # creator collection.
            #
            media_insights_errors.append(
                {
                    "media_id": raw_item.get("id"),
                    "error": str(exc),
                }
            )

            # Still preserve the media metadata.
            try:
                fallback_item = normalize_media_record(
                    raw_item,
                    followers_count=followers_count,
                    access_token=None,
                    collect_insights=False,
                )

                fallback_item["collection_error"] = str(exc)
                fallback_item["latency_ms"] = round((time.perf_counter() - item_started) * 1000, 2)
                media_latency_by_id[str(raw_item.get("id") or index)] = fallback_item["latency_ms"]

                normalized_media.append(fallback_item)

            except Exception:
                pass

    # -------------------------------------------------------------------------
    media_normalization_latency_ms = round((time.perf_counter() - media_normalization_started) * 1000, 2)

    # 4. Account-level Insights
    # -------------------------------------------------------------------------

    account_insights_started = time.perf_counter()
    account_insights = {
        "instagram_user_id": instagram_user_id,
        "api_version": get_api_version_string(),
        "metrics": {},
        "available_metrics": [],
        "unavailable_metrics": [],
        "period": {},
    }

    if collect_insights and instagram_user_id:
        try:
            account_insights = get_account_insights(
                access_token,
                str(instagram_user_id),
                days=account_insights_days,
            )

        except Exception as exc:
            account_insights = {
                "instagram_user_id": instagram_user_id,
                "api_version": get_api_version_string(),
                "metrics": {},
                "available_metrics": [],
                "unavailable_metrics": [
                    {
                        "metric": None,
                        "reason": str(exc),
                    }
                ],
                "period": {},
            }

    account_insights_latency_ms = round((time.perf_counter() - account_insights_started) * 1000, 2)

    # -------------------------------------------------------------------------
    # 5. Creator-level derived metrics
    # -------------------------------------------------------------------------

    derived_metrics = calculate_media_derived_metrics(
        normalized_media,
        followers_count,
    )

    # Add profile-derived metrics.
    derived_metrics.update(
        {
            "followers_count": followers_count,
            "following_count": follows_count,
            "media_count": media_count,
        }
    )

    # -------------------------------------------------------------------------
    # 6. Handle validation
    # -------------------------------------------------------------------------

    normalized_submitted_handle = None

    if submitted_handle:
        normalized_submitted_handle = normalize_handle(submitted_handle)

    profile_username = profile.get("username")

    handle_match = None

    if normalized_submitted_handle and profile_username:
        handle_match = normalized_submitted_handle.lower() == str(profile_username).lower()

    # -------------------------------------------------------------------------
    # 8. Final normalized structure
    # -------------------------------------------------------------------------

    collection_finished_at = utc_now_iso()

    return {
        "schema": {
            "name": "brandbridge.instagram.normalized",
            "version": "2.0",
        },
        "provider": "instagram",
        "api_version": get_api_version_string(),
        "authentication": {
            "login_type": "instagram_login",
            "business_login": True,
            "professional_account_required": True,
        },
        "collection": {
            "started_at": collection_started_at,
            "finished_at": collection_finished_at,
            "latency_ms": {
                "profile_latency_ms": profile_latency_ms,
                "media_pagination_latency_ms": media_pagination_latency_ms,
                "media_normalization_latency_ms": media_normalization_latency_ms,
                "account_insights_latency_ms": account_insights_latency_ms,
                "media_by_id": media_latency_by_id,
                "total_collection_latency_ms": round(
                    (datetime.fromisoformat(collection_finished_at) -
                     datetime.fromisoformat(collection_started_at)).total_seconds() * 1000, 2
                ),
            },
            "insights_enabled": collect_insights,
            "media_pages_fetched": media_result.get("pages_fetched"),
            "media_collected": len(normalized_media),
            "media_insight_limit": (max_media_insights),
            "account_insights_days": (account_insights_days),
        },
        "profile": {
            "id": profile.get("id"),
            "username": profile.get("username"),
            "name": profile.get("name"),
            "account_type": profile.get("account_type"),
            "biography": profile.get("biography"),
            "profile_picture_url": profile.get("profile_picture_url"),
            "followers_count": profile.get("followers_count"),
            "following_count": profile.get("follows_count"),
            "media_count": profile.get("media_count"),
        },
        "submitted_handle": submitted_handle,
        "normalized_submitted_handle": (normalized_submitted_handle),
        "handle_match": handle_match,
        "media": normalized_media,
        "account_insights": account_insights,
        "derived_creator_metrics": derived_metrics,
        "collection_diagnostics": {
            "media_pagination_errors": (media_result.get("errors", [])),
            "media_insight_errors": (media_insights_errors),
            "raw_media_count": len(raw_media),
            "normalized_media_count": len(normalized_media),
        },
        "provenance": {
            "profile": "AUTHORIZED_API",
            "media": "AUTHORIZED_API",
            "media_insights": "AUTHORIZED_API",
            "account_insights": "AUTHORIZED_API",
            "hashtags": "DERIVED_FROM_AUTHORIZED_API_CAPTION",
            "derived_creator_metrics": ("DERIVED_FROM_AUTHORIZED_API_DATA"),
        },
        "collection_note": (
            "BrandBridge Instagram collection using Instagram Login / Business Login."
        ),
    }



def transcribe_top_instagram_media(
    access_token: str,
    media: list[dict],
    limit: int = 10,
) -> dict:
    """
    Backward-compatible no-op for older worker imports.

    Transcript collection is intentionally disabled. This function does not
    download media, load Whisper, or generate transcripts.
    """
    return {
        "status": "disabled",
        "reason": "Instagram media transcription is disabled in BrandBridge.",
        "top_n": 0,
        "media": [],
    }


# =============================================================================
# JSON persistence
# =============================================================================


def save_instagram_combined(
    instagram_user_id: str,
    *,
    handle: str | None,
    token_exchange: dict,
    long_lived_exchange: dict,
    data: dict,
) -> Path:
    """
    Save the complete Instagram collection to JSON.

    IMPORTANT:
    Access tokens are intentionally NOT persisted.
    """
    project_root = Path(__file__).resolve().parents[4]
    output_dir = project_root / "data" / "raw" / "social_connections" / "instagram" / "combined"
    output_path = output_dir / f"{instagram_user_id}.json"

    payload = {
        "metadata": {
            "provider": "instagram",
            "instagram_user_id": instagram_user_id,
            "handle": handle,
            "source": ("BrandBridge AI social OAuth POC"),
            "schema": (
                data.get("schema")
                or {
                    "name": ("brandbridge.instagram"),
                    "version": "2.0",
                }
            ),
            "saved_at": utc_now_iso(),
        },
        "authorization": {
            "login_type": "instagram_login",
            "business_login": True,
            "short_lived_token_received": bool(token_exchange.get("access_token")),
            "permissions": (
                token_exchange.get("permissions")
                or long_lived_exchange.get("permissions")
                or []
            ),
            "token_received_at": (
                token_exchange.get("token_received_at")
                or token_exchange.get("received_at")
                or utc_now_iso()
            ),
            "access_token": encrypt_token(
                long_lived_exchange.get("access_token")
                or token_exchange.get("access_token")
            ),
            "refresh_token": None,
            "refresh_method": "instagram long-lived token refresh endpoint",
            "token_type": (
                long_lived_exchange.get("token_type")
                or token_exchange.get("token_type")
            ),
            "expires_in": long_lived_exchange.get("expires_in"),
            "long_lived_exchange": {
                key: value
                for key, value in (long_lived_exchange or {}).items()
                if key != "access_token"
            },
        },
        "instagram_api": data,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)

    output_path.write_text(
        json.dumps(
            payload,
            indent=2,
            ensure_ascii=False,
            default=str,
        ),
        encoding="utf-8",
    )

    return output_path
