



"""
BrandBridge AI - YouTube integration collector

Drop-in replacement for the current backend/app/integrations/youtube/youtube.py.

Preserves the existing public functions used by social_connect.py:
    - normalize_handle
    - youtube_public_lookup
    - build_google_flow
    - youtube_authorization_url
    - youtube_credentials_from_callback
    - verify_authorized_channel
    - collect_youtube_data
    - collect_youtube_analytics
    - save_youtube_combined

The collector adds:
    - expanded channel fields
    - paginated uploads collection
    - expanded video fields
    - optional comments collection
    - channel-level Analytics reports
    - daily Analytics report
    - per-video Analytics report for up to 500 videos/query
    - country-level Analytics report
    - age/gender viewer-percentage report
    - graceful handling of unsupported Analytics queries
    - derived creator/video metrics
    - hashtag extraction from titles/descriptions
    - normalized BrandBridge JSON output while preserving raw API responses

Important:
    - Analytics requires Google OAuth and the youtube.readonly / yt-analytics.readonly
      scopes configured in your existing .env.
    - Restricted Data API parts are attempted separately so one unavailable part does
      not break the main public/owner-accessible collection.
    - Transcript text comes only from captions.list and captions.download for the
      top sampled videos; caption access requires youtube.force-ssl and permission
      to manage the video. Missing or inaccessible captions remain unavailable.
"""

from __future__ import annotations

import io
import json
import re
import statistics
import time
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import requests
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from .config import (
    YOUTUBE_API_KEY,
    YOUTUBE_CAPTIONS_SCOPE,
    YOUTUBE_CLIENT_SECRET_FILE,
    YOUTUBE_OAUTH_OPTIONAL_SCOPES,
    YOUTUBE_OAUTH_REDIRECT_URI,
    YOUTUBE_OAUTH_SCOPES,
)
from .state import create_state
from .token_crypto import encrypt_token

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

YOUTUBE_DATA_API_BASE = "https://www.googleapis.com/youtube/v3"
YOUTUBE_ANALYTICS_API_NAME = "youtubeAnalytics"
YOUTUBE_ANALYTICS_API_VERSION = "v2"

# YouTube Data API list methods generally accept up to 50 items per request.
DATA_API_PAGE_SIZE = 50
VIDEO_ID_BATCH_SIZE = 50
ANALYTICS_VIDEO_FILTER_BATCH_SIZE = 500

DEFAULT_ANALYTICS_DAYS = 30
DEFAULT_MAX_VIDEOS = 100
DEFAULT_MAX_COMMENT_THREADS = 0
DEFAULT_MAX_PLAYLISTS = 20
DEFAULT_MAX_COUNTRIES = 50

# Current creator-focused Data API parts. Restricted parts are requested
# separately so a permission/availability error does not destroy the main result.
CHANNEL_PUBLIC_PARTS = (
    "id,snippet,contentDetails,statistics,topicDetails,status,brandingSettings,localizations"
)
CHANNEL_RESTRICTED_PARTS = "auditDetails,contentOwnerDetails"

VIDEO_PUBLIC_PARTS = (
    "id,snippet,contentDetails,statistics,status,topicDetails,"
    "recordingDetails,liveStreamingDetails,localizations,player,paidProductPlacementDetails"
)
VIDEO_RESTRICTED_PARTS = "fileDetails,processingDetails,suggestions"

PLAYLIST_ITEM_PARTS = "id,snippet,contentDetails,status"
COMMENT_THREAD_PARTS = "id,snippet,replies"

ANALYTICS_CORE_METRICS = (
    "engagedViews,views,comments,likes,shares,estimatedMinutesWatched,"
    "averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost"
)

# Demographic reports support viewerPercentage, with ageGroup/gender dimensions.
DEMOGRAPHIC_METRICS = "viewerPercentage"


# Temporary PKCE verifier store for the OAuth POC.
# Key = OAuth state, Value = PKCE code verifier.
# Production: move this to persistent server-side session/Redis/DB storage.
PKCE_VERIFIERS: dict[str, str] = {}


# ---------------------------------------------------------------------------
# Small configuration helpers
# ---------------------------------------------------------------------------


def _env_int(name: str, default: int) -> int:
    """Read an integer environment setting from the project's config module if available."""
    try:
        # Avoid adding python-dotenv just for this file. The existing config.py owns env loading.
        from . import config as app_config

        value = getattr(app_config, name, None)
        if value is None:
            return default
        return int(value)
    except (AttributeError, TypeError, ValueError):
        return default


def _raw_env(name: str, default: str | None = None) -> str | None:
    """Best-effort process-environment read; config.py remains the normal source of truth."""
    import os

    return os.getenv(name, default)


def _setting_int(name: str, default: int) -> int:
    raw = _raw_env(name)
    if raw is None:
        return _env_int(name, default)
    try:
        return int(raw)
    except ValueError:
        return default


def _setting_bool(name: str, default: bool) -> bool:
    raw = _raw_env(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _setting_str(name: str, default: str | None = None) -> str | None:
    raw = _raw_env(name)
    return raw if raw is not None else default


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def normalize_handle(handle: str) -> str:
    value = (handle or "").strip()
    if value.startswith("@"):
        value = value[1:]
    return value


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _mean(values: Iterable[float]) -> float:
    values = list(values)
    return float(statistics.mean(values)) if values else 0.0


def _median(values: Iterable[float]) -> float:
    values = list(values)
    return float(statistics.median(values)) if values else 0.0


def _safe_ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (TypeError, ValueError):
        return None


def _parse_duration_seconds(value: str | None) -> int:
    """Parse ISO-8601 YouTube duration such as PT1H2M3S."""
    if not value:
        return 0
    match = re.fullmatch(
        r"P(?:(?P<days>\d+)D)?T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?",
        value,
    )
    if not match:
        return 0
    return (
        _safe_int(match.group("days")) * 86400
        + _safe_int(match.group("hours")) * 3600
        + _safe_int(match.group("minutes")) * 60
        + _safe_int(match.group("seconds"))
    )


def _extract_hashtags(text: str | None) -> list[str]:
    if not text:
        return []
    # Unicode-friendly enough for normal creator captions/descriptions while avoiding
    # whitespace/punctuation. Keep the # sign out of normalized hashtag values.
    tags = re.findall(r"(?<!\w)#([\w]+)", text, flags=re.UNICODE)
    seen: set[str] = set()
    result: list[str] = []
    for tag in tags:
        normalized = tag.lower()
        if normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result


def _map_topic_url_to_app_category(topic_url: str) -> dict[str, str]:
    """Map a YouTube Wikipedia topic URL to a stable BrandBridge category.

    The original URL is always retained so the mapping remains auditable.
    Unknown topics are normalized from their Wikipedia page title rather than
    being silently discarded or incorrectly assigned to a known category.
    """
    from urllib.parse import unquote, urlparse

    parsed = urlparse(topic_url or "")
    page_title = unquote(parsed.path.rsplit("/", 1)[-1]).replace("_", " ").strip()
    title_key = re.sub(r"[^a-z0-9]+", " ", page_title.lower()).strip()

    aliases = {
        "food": "food_beverage",
        "cooking": "food_beverage",
        "drink": "food_beverage",
        "beverage": "food_beverage",
        "fashion": "fashion_beauty",
        "beauty": "fashion_beauty",
        "music": "music",
        "sport": "sports",
        "sports": "sports",
        "video game culture": "gaming",
        "video games": "gaming",
        "gaming": "gaming",
        "technology": "technology",
        "computer": "technology",
        "software": "technology",
        "science": "science_education",
        "education": "science_education",
        "knowledge": "science_education",
        "travel": "travel",
        "tourism": "travel",
        "film": "film_animation",
        "animation": "film_animation",
        "television program": "film_animation",
        "entertainment": "entertainment",
        "performing arts": "entertainment",
        "comedy": "comedy",
        "politics": "news_politics",
        "news": "news_politics",
        "business": "business_finance",
        "economics": "business_finance",
        "vehicle": "autos_vehicles",
        "vehicles": "autos_vehicles",
        "automobile": "autos_vehicles",
        "lifestyle": "lifestyle",
        "health": "health_fitness",
        "physical fitness": "health_fitness",
        "fitness": "health_fitness",
        "animal": "pets_animals",
        "animals": "pets_animals",
        "pet": "pets_animals",
        "pets": "pets_animals",
        "society": "people_blogs",
        "religion": "religion",
        "hobby": "hobbies",
        "hobbies": "hobbies",
    }
    category_id = aliases.get(title_key)
    if category_id is None:
        category_id = re.sub(r"[^a-z0-9]+", "_", title_key).strip("_") or "unknown"

    return {
        "source_url": topic_url,
        "wikipedia_topic": page_title or None,
        "category_id": category_id,
        "mapping_source": (
            "BRANDBRIDGE_TOPIC_MAP" if title_key in aliases else "NORMALIZED_WIKIPEDIA_TITLE"
        ),
    }


def _normalize_topic_categories(topic_urls: Any) -> list[dict[str, str]]:
    """Normalize topicDetails.topicCategories while preserving original URLs."""
    if not isinstance(topic_urls, list):
        return []
    result = []
    seen = set()
    for url in topic_urls:
        if not isinstance(url, str) or not url.strip() or url in seen:
            continue
        seen.add(url)
        result.append(_map_topic_url_to_app_category(url))
    return result


def _merge_dicts(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in extra.items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def _api_error_message(exc: Exception) -> str:
    if isinstance(exc, HttpError):
        try:
            content = exc.content.decode("utf-8", errors="replace")
        except Exception:
            content = str(exc)
        return f"YouTube API HTTP {exc.resp.status}: {content}"
    return str(exc)


def _safe_api_call(label: str, call: Any) -> dict[str, Any]:
    """Execute an optional Google API request and record its latency in milliseconds."""
    started = time.perf_counter()
    try:
        response = call.execute()
        return {
            "available": True,
            "label": label,
            "value": response,
            "error": None,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except Exception as exc:
        return {
            "available": False,
            "label": label,
            "value": None,
            "error": _api_error_message(exc),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }


def _rows_to_records(report: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not report:
        return []
    headers = report.get("columnHeaders") or []
    names = [h.get("name") for h in headers]
    records: list[dict[str, Any]] = []
    for row in report.get("rows") or []:
        records.append({name: value for name, value in zip(names, row, strict=False)})
    return records


# ---------------------------------------------------------------------------
# Public channel lookup
# ---------------------------------------------------------------------------


class YouTubeLookupNotConfigured(RuntimeError):
    """No YOUTUBE_API_KEY: public lookups are off, but OAuth sign-in still works."""


def youtube_public_lookup(query: str) -> dict:
    if not YOUTUBE_API_KEY:
        raise YouTubeLookupNotConfigured("YOUTUBE_API_KEY is not configured")

    q = normalize_handle(query)
    if not q:
        raise ValueError("Enter a YouTube handle or channel name.")
    exact_lookup = not any(character.isspace() for character in q)
    params = {"part": "snippet", "key": YOUTUBE_API_KEY}
    if exact_lookup:
        if re.fullmatch(r"UC[A-Za-z0-9_-]{22}", q):
            params["id"] = q
        else:
            params["forHandle"] = q
    else:
        params.update({"q": q, "type": "channel", "maxResults": 5})

    response = requests.get(
        f"{YOUTUBE_DATA_API_BASE}/{'channels' if exact_lookup else 'search'}",
        params=params,
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    candidates = []
    for item in payload.get("items", []):
        channel_id = item.get("id") if exact_lookup else item.get("id", {}).get("channelId")
        snippet = item.get("snippet", {})
        if channel_id:
            candidates.append(
                {
                    "channel_id": channel_id,
                    "title": snippet.get("title"),
                    "description": snippet.get("description"),
                    "thumbnail_url": (snippet.get("thumbnails", {}).get("default", {}).get("url")),
                    "custom_url": snippet.get("customUrl"),
                }
            )

    return {
        "query": query,
        "candidates": candidates,
        "selected": candidates[0] if exact_lookup and candidates else None,
    }


# ---------------------------------------------------------------------------
# Google OAuth / PKCE
# ---------------------------------------------------------------------------


class GoogleOAuthNotConfigured(RuntimeError):
    """The Google OAuth client is missing; the message says what to add."""


def _google_client_config(redirect_uri: str) -> dict[str, Any] | None:
    """The OAuth web client from GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET, if both are set."""
    client_id = _raw_env("GOOGLE_CLIENT_ID")
    client_secret = _raw_env("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    return {
        "web": {
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }


def build_google_flow(state: str, redirect_uri: str | None = None) -> Flow:
    """``redirect_uri`` is the page Google sends the creator back to; without it the
    YOUTUBE_OAUTH_REDIRECT_URI from .env is used. Both the consent URL and the token exchange
    must use the same one."""
    redirect_uri = (redirect_uri or YOUTUBE_OAUTH_REDIRECT_URI or "").strip()
    if not redirect_uri:
        raise GoogleOAuthNotConfigured("YOUTUBE_OAUTH_REDIRECT_URI is not set in .env.")

    if YOUTUBE_CLIENT_SECRET_FILE.exists():
        flow = Flow.from_client_secrets_file(
            str(YOUTUBE_CLIENT_SECRET_FILE),
            scopes=YOUTUBE_OAUTH_SCOPES,
            state=state,
        )
    elif (client_config := _google_client_config(redirect_uri)) is not None:
        flow = Flow.from_client_config(client_config, scopes=YOUTUBE_OAUTH_SCOPES, state=state)
    else:
        raise GoogleOAuthNotConfigured(
            "The Google OAuth client is missing. Put the client JSON from Google Cloud Console at "
            f"{YOUTUBE_CLIENT_SECRET_FILE}, or set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET "
            "in .env."
        )
    flow.redirect_uri = redirect_uri
    return flow


def youtube_authorization_request(
    state: str, redirect_uri: str | None = None
) -> tuple[str, str]:
    """Build the Google consent URL for a caller-owned state.

    Returns the URL and the PKCE code verifier. The caller keeps the verifier (the creator
    connect flow stores it encrypted in social_connections) and passes it, with the same
    ``redirect_uri``, back to ``youtube_credentials_from_callback``.
    """
    flow = build_google_flow(state, redirect_uri)
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    if not flow.code_verifier:
        raise RuntimeError("Google OAuth PKCE code verifier was not generated")

    return url, flow.code_verifier


def youtube_authorization_url(
    *,
    handle: str,
    channel_id: str,
    creator_id: UUID | None = None,
) -> str:
    state = create_state(
        "youtube",
        handle=handle,
        channel_id=channel_id,
        creator_id=creator_id,
    )

    url, code_verifier = youtube_authorization_request(state)
    PKCE_VERIFIERS[state] = code_verifier
    return url


def youtube_credentials_from_callback(
    *,
    code: str,
    state: str,
    code_verifier: str | None = None,
    redirect_uri: str | None = None,
) -> Credentials:
    """Exchange the callback code for credentials. Without ``code_verifier`` the verifier
    saved in process memory by ``youtube_authorization_url`` is used."""
    if code_verifier is None:
        code_verifier = PKCE_VERIFIERS.pop(state, None)
    if not code_verifier:
        raise RuntimeError(
            "OAuth PKCE verifier not found. Please start a new Google OAuth connection."
        )

    flow = build_google_flow(state, redirect_uri)
    flow.code_verifier = code_verifier

    def validate_granted_scopes(response: requests.Response) -> requests.Response:
        token = response.json()
        if response.ok and "scope" in token:
            granted = token["scope"].split()
            missing = (
                set(YOUTUBE_OAUTH_SCOPES) - set(YOUTUBE_OAUTH_OPTIONAL_SCOPES) - set(granted)
            )
            if missing:
                raise RuntimeError(
                    "Google did not grant required YouTube permissions: "
                    + ", ".join(sorted(missing))
                    + ". Please reconnect and approve these permissions."
                )
            # Incremental authorization can include previously granted scopes.
            flow.oauth2session.scope = granted
        return response

    flow.oauth2session.register_compliance_hook(
        "access_token_response", validate_granted_scopes
    )
    flow.fetch_token(code=code)

    # Preserve token-response timing metadata for the JSON authorization block.
    token_received_at = datetime.now(UTC)
    token_payload = getattr(flow, "token", {}) or {}
    raw_expires_in = token_payload.get("expires_in")
    credentials = flow.credentials
    # OAuth libraries do not expose the token payload identically in every version.
    # If expires_in is absent, derive the original lifetime from credentials.expiry.
    if raw_expires_in is not None:
        expires_in = max(0, _safe_int(raw_expires_in, 0))
    elif credentials.expiry is not None:
        expiry_dt = credentials.expiry
        if expiry_dt.tzinfo is None:
            expiry_dt = expiry_dt.replace(tzinfo=UTC)
        else:
            expiry_dt = expiry_dt.astimezone(UTC)
        expires_in = max(0, int((expiry_dt - token_received_at).total_seconds()))
    else:
        expires_in = None
    credentials._brandbridge_token_received_at = token_received_at.isoformat()
    credentials._brandbridge_expires_in = expires_in
    return credentials


# ---------------------------------------------------------------------------
# Data API: channel
# ---------------------------------------------------------------------------


def _get_channel_resource(youtube: Any, channel_id: str) -> dict[str, Any]:
    response = (
        youtube.channels()
        .list(
            part=CHANNEL_PUBLIC_PARTS,
            id=channel_id,
        )
        .execute()
    )

    items = response.get("items", [])
    if not items:
        raise RuntimeError(f"YouTube channel not found or not accessible: {channel_id}")

    channel = items[0]

    # Owner/restricted fields are deliberately isolated. If unavailable, retain
    # the error in diagnostics and keep the main channel resource usable.
    restricted = _safe_api_call(
        "channel_restricted_parts",
        youtube.channels().list(
            part=CHANNEL_RESTRICTED_PARTS,
            id=channel_id,
        ),
    )

    if restricted["available"] and restricted["value"].get("items"):
        channel = _merge_dicts(channel, restricted["value"]["items"][0])

    channel["_brandbridge_restricted_fields"] = {
        "available": restricted["available"],
        "error": restricted["error"],
    }
    return channel


def verify_authorized_channel(credentials: Credentials) -> dict:
    youtube = build("youtube", "v3", credentials=credentials)
    response = (
        youtube.channels()
        .list(
            part=CHANNEL_PUBLIC_PARTS,
            mine=True,
        )
        .execute()
    )

    items = response.get("items", [])
    if not items:
        raise RuntimeError("The authorized Google account has no accessible YouTube channel.")

    item = items[0]
    return {
        "channel_id": item.get("id"),
        "title": item.get("snippet", {}).get("title"),
        "description": item.get("snippet", {}).get("description"),
        "custom_url": item.get("snippet", {}).get("customUrl"),
        # The channel picture: a brand's logo when it connects (high, else medium, else default).
        "thumbnail_url": next(
            (
                thumb["url"]
                for size in ("high", "medium", "default")
                if (thumb := (item.get("snippet", {}).get("thumbnails") or {}).get(size))
                and thumb.get("url")
            ),
            None,
        ),
        "published_at": item.get("snippet", {}).get("publishedAt"),
        "country": item.get("snippet", {}).get("country"),
        "default_language": item.get("snippet", {}).get("defaultLanguage"),
        "localized": item.get("snippet", {}).get("localized"),
        "statistics": item.get("statistics", {}),
        "content_details": item.get("contentDetails", {}),
        "status": item.get("status", {}),
        "branding": item.get("brandingSettings", {}),
        "topic_details": item.get("topicDetails", {}),
        "topic_categories": _normalize_topic_categories(
            (item.get("topicDetails") or {}).get("topicCategories", [])
        ),
        "localizations": item.get("localizations", {}),
    }


# ---------------------------------------------------------------------------
# Data API: uploads / videos / comments
# ---------------------------------------------------------------------------


def _get_uploads_playlist_id(channel: dict[str, Any]) -> str | None:
    content = channel.get("contentDetails", {})
    related = content.get("relatedPlaylists", {}) if isinstance(content, dict) else {}
    return related.get("uploads")


def _get_playlist_items(
    youtube: Any,
    playlist_id: str,
    max_items: int,
) -> dict[str, Any]:
    max_items = max(0, max_items)
    if max_items == 0:
        return {
            "available": True,
            "items": [],
            "pages": 0,
            "truncated": False,
            "error": None,
        }

    items: list[dict[str, Any]] = []
    next_page_token: str | None = None
    pages = 0

    while len(items) < max_items:
        request_size = min(DATA_API_PAGE_SIZE, max_items - len(items))
        response = (
            youtube.playlistItems()
            .list(
                part=PLAYLIST_ITEM_PARTS,
                playlistId=playlist_id,
                maxResults=request_size,
                pageToken=next_page_token,
            )
            .execute()
        )
        pages += 1
        items.extend(response.get("items", []))
        next_page_token = response.get("nextPageToken")
        if not next_page_token:
            break

    return {
        "available": True,
        "items": items[:max_items],
        "pages": pages,
        "truncated": bool(next_page_token),
        "next_page_token": next_page_token,
        "error": None,
    }


def _get_video_details(youtube: Any, video_ids: list[str]) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(x for x in video_ids if x))
    if not unique_ids:
        return {
            "available": True,
            "items": [],
            "batches": 0,
            "restricted_parts": [],
            "errors": [],
        }

    videos: list[dict[str, Any]] = []
    errors: list[str] = []
    batches = 0

    for start in range(0, len(unique_ids), VIDEO_ID_BATCH_SIZE):
        batch = unique_ids[start : start + VIDEO_ID_BATCH_SIZE]
        batches += 1

        public = _safe_api_call(
            f"video_public_batch_{batches}",
            youtube.videos().list(
                part=VIDEO_PUBLIC_PARTS,
                id=",".join(batch),
            ),
        )
        if not public["available"]:
            errors.append(public["error"] or "Unknown public video error")
            continue

        batch_items = public["value"].get("items", [])
        by_id = {item.get("id"): item for item in batch_items if item.get("id")}

        restricted = _safe_api_call(
            f"video_restricted_batch_{batches}",
            youtube.videos().list(
                part=VIDEO_RESTRICTED_PARTS,
                id=",".join(batch),
            ),
        )
        if restricted["available"]:
            for item in restricted["value"].get("items", []):
                vid = item.get("id")
                if vid in by_id:
                    by_id[vid] = _merge_dicts(by_id[vid], item)
        else:
            errors.append(
                f"Restricted video parts unavailable for batch {batches}: {restricted['error']}"
            )

        videos.extend(by_id.values())

    return {
        "available": True,
        "items": videos,
        "batches": batches,
        "restricted_parts": list(VIDEO_RESTRICTED_PARTS.split(",")),
        "errors": errors,
    }


def _get_comment_threads(
    youtube: Any,
    video_id: str,
    max_threads: int,
) -> dict[str, Any]:
    if max_threads <= 0:
        return {
            "enabled": False,
            "available": None,
            "items": [],
            "error": None,
        }

    items: list[dict[str, Any]] = []
    next_page_token: str | None = None

    try:
        while len(items) < max_threads:
            request_size = min(DATA_API_PAGE_SIZE, max_threads - len(items))
            response = (
                youtube.commentThreads()
                .list(
                    part=COMMENT_THREAD_PARTS,
                    videoId=video_id,
                    maxResults=request_size,
                    pageToken=next_page_token,
                    textFormat="plainText",
                )
                .execute()
            )
            items.extend(response.get("items", []))
            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break

        return {
            "enabled": True,
            "available": True,
            "items": items[:max_threads],
            "error": None,
        }
    except Exception as exc:
        return {
            "enabled": True,
            "available": False,
            "items": [],
            "error": _api_error_message(exc),
        }


# ---------------------------------------------------------------------------
# Data API: main collector
# ---------------------------------------------------------------------------


def collect_youtube_data(credentials: Credentials, channel_id: str) -> dict:
    youtube = build("youtube", "v3", credentials=credentials)
    block_latencies: dict[str, float] = {}

    started = time.perf_counter()
    channel = _get_channel_resource(youtube, channel_id)
    block_latencies["channel_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    uploads_playlist_id = _get_uploads_playlist_id(channel)

    max_videos = _setting_int("YOUTUBE_MAX_VIDEOS", DEFAULT_MAX_VIDEOS)
    max_comments = _setting_int("YOUTUBE_MAX_COMMENT_THREADS", DEFAULT_MAX_COMMENT_THREADS)

    started = time.perf_counter()
    if uploads_playlist_id:
        playlist_items = _get_playlist_items(
            youtube,
            uploads_playlist_id,
            max_videos,
        )
    else:
        playlist_items = {
            "available": False,
            "items": [],
            "pages": 0,
            "truncated": False,
            "error": "Uploads playlist ID unavailable.",
        }
    block_latencies["playlist_items_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    playlist_items["latency_ms"] = block_latencies["playlist_items_latency_ms"]

    video_ids = [
        item.get("contentDetails", {}).get("videoId")
        for item in playlist_items.get("items", [])
        if item.get("contentDetails", {}).get("videoId")
    ]

    started = time.perf_counter()
    video_details = _get_video_details(youtube, video_ids)
    block_latencies["videos_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    video_details["latency_ms"] = block_latencies["videos_latency_ms"]
    videos = video_details.get("items", [])

    comments: dict[str, Any] = {}
    started = time.perf_counter()
    if max_comments > 0:
        for video_id in video_ids:
            comments[video_id] = _get_comment_threads(
                youtube,
                video_id,
                max_comments,
            )
    block_latencies["comments_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)

    # Optional public playlists. This is useful for content organization but not
    # required for matching, so failures are recorded rather than fatal.
    max_playlists = _setting_int("YOUTUBE_MAX_PLAYLISTS", DEFAULT_MAX_PLAYLISTS)
    started = time.perf_counter()
    playlists_result = _safe_api_call(
        "playlists",
        youtube.playlists().list(
            part="id,snippet,contentDetails,status,player,localizations",
            channelId=channel_id,
            maxResults=min(max_playlists, DATA_API_PAGE_SIZE),
        ),
    )
    block_latencies["playlists_latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    playlists_result["latency_ms"] = block_latencies["playlists_latency_ms"]

    return {
        "status": "success",
        "channel": channel,
        "uploads_playlist_id": uploads_playlist_id,
        "playlist_items": playlist_items,
        "videos": videos,
        "video_collection": video_details,
        "comments": comments,
        "playlists": {
            "available": playlists_result["available"],
            "latency_ms": playlists_result["latency_ms"],
            "items": (
                playlists_result["value"].get("items", []) if playlists_result["available"] else []
            ),
            "error": playlists_result["error"],
        },
        "collection_config": {
            "max_videos": max_videos,
            "max_comment_threads_per_video": max_comments,
            "max_playlists": max_playlists,
        },
        "collection_timestamp": _utc_now(),
        **block_latencies,
    }


# ---------------------------------------------------------------------------
# YouTube Analytics
# ---------------------------------------------------------------------------


def _analytics_client(credentials: Credentials) -> Any:
    return build(
        YOUTUBE_ANALYTICS_API_NAME,
        YOUTUBE_ANALYTICS_API_VERSION,
        credentials=credentials,
    )


def _date_window(days: int) -> tuple[date, date]:
    # Analytics can lag by roughly 48h; retain the current POC behavior of ending
    # two days before today.
    end_date = date.today() - timedelta(days=2)
    start_date = end_date - timedelta(days=max(days, 1) - 1)
    return start_date, end_date


def _analytics_query(
    analytics: Any,
    *,
    start_date: date,
    end_date: date,
    metrics: str,
    dimensions: str | None = None,
    filters: str | None = None,
    sort: str | None = None,
    max_results: int | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "ids": "channel==MINE",
        "startDate": start_date.isoformat(),
        "endDate": end_date.isoformat(),
        "metrics": metrics,
    }
    if dimensions:
        params["dimensions"] = dimensions
    if filters:
        params["filters"] = filters
    if sort:
        params["sort"] = sort
    if max_results is not None:
        params["maxResults"] = max_results

    result = _safe_api_call(
        f"analytics:{dimensions or 'summary'}:{metrics}",
        analytics.reports().query(**params),
    )

    if result["available"]:
        report = result["value"]
        return {
            "status": "success",
            "request": params,
            "report": report,
            "rows": _rows_to_records(report),
            "latency_ms": result.get("latency_ms"),
            "error": None,
        }

    return {
        "status": "error",
        "request": params,
        "report": None,
        "rows": [],
        "latency_ms": result.get("latency_ms"),
        "error": result["error"],
    }


def _collect_analytics_reports(credentials: Credentials, video_ids: list[str]) -> dict[str, Any]:
    analytics = _analytics_client(credentials)
    days = _setting_int("YOUTUBE_ANALYTICS_DAYS", DEFAULT_ANALYTICS_DAYS)
    start_date, end_date = _date_window(days)

    reports: dict[str, Any] = {
        "date_range": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "days": days,
        }
    }

    # 1. Aggregate channel metrics.
    reports["channel_summary"] = _analytics_query(
        analytics,
        start_date=start_date,
        end_date=end_date,
        metrics=ANALYTICS_CORE_METRICS,
    )

    # 2. Daily trend. This is the most useful time-series input for derived
    # activity metrics and model features.
    reports["daily"] = _analytics_query(
        analytics,
        start_date=start_date,
        end_date=end_date,
        metrics=ANALYTICS_CORE_METRICS,
        dimensions="day",
        sort="day",
    )

    # 3. Per-video metrics. YouTube Analytics allows multiple video IDs in a
    # filter, up to 500 IDs per request. Keep video as a dimension so each row
    # remains attributable to its video.
    #
    # When the callback uses the legacy collect_youtube_analytics(credentials)
    # signature, video_ids is empty. In that case query the channel's top videos
    # instead, so social_connect.py does not need to change.
    per_video_batches: list[dict[str, Any]] = []
    unique_video_ids = list(dict.fromkeys(x for x in video_ids if x))
    if unique_video_ids:
        for start in range(0, len(unique_video_ids), ANALYTICS_VIDEO_FILTER_BATCH_SIZE):
            batch = unique_video_ids[start : start + ANALYTICS_VIDEO_FILTER_BATCH_SIZE]
            per_video_batches.append(
                _analytics_query(
                    analytics,
                    start_date=start_date,
                    end_date=end_date,
                    metrics=ANALYTICS_CORE_METRICS,
                    dimensions="video",
                    filters=f"video=={','.join(batch)}",
                    sort="-views",
                    max_results=500,
                )
            )
    else:
        per_video_batches.append(
            _analytics_query(
                analytics,
                start_date=start_date,
                end_date=end_date,
                metrics=ANALYTICS_CORE_METRICS,
                dimensions="video",
                sort="-views",
                max_results=200,
            )
        )

    reports["per_video"] = {
        "status": (
            "success"
            if per_video_batches and all(x["status"] == "success" for x in per_video_batches)
            else "partial"
        ),
        "batches": per_video_batches,
        "video_count": len(unique_video_ids) if unique_video_ids else None,
        "fallback": not bool(unique_video_ids),
    }

    # 4. Geography: country-level audience performance.
    reports["country"] = _analytics_query(
        analytics,
        start_date=start_date,
        end_date=end_date,
        metrics=ANALYTICS_CORE_METRICS,
        dimensions="country",
        sort="-views",
        max_results=min(_setting_int("YOUTUBE_MAX_COUNTRIES", DEFAULT_MAX_COUNTRIES), 200),
    )

    # 5. Demographics: viewer percentage only. YouTube's demographic report has
    # stricter metric/dimension rules, so it is isolated from the general report.
    reports["demographics"] = _analytics_query(
        analytics,
        start_date=start_date,
        end_date=end_date,
        metrics=DEMOGRAPHIC_METRICS,
        dimensions="ageGroup,gender",
    )

    return reports


def collect_youtube_analytics(credentials: Credentials) -> dict:
    """Collect expanded channel Analytics while preserving graceful fallbacks."""
    try:
        # We don't know the video's IDs here because this function's signature is
        # kept backward-compatible with the existing social_connect.py callback.
        reports = _collect_analytics_reports(credentials, [])
        return {
            "status": "success",
            "api_version": YOUTUBE_ANALYTICS_API_VERSION,
            "reports": reports,
            "note": (
                "Backward-compatible call. Because this function can be called "
                "without video IDs by the existing OAuth callback, the per-video "
                "report falls back to the channel's top videos. Use "
                "collect_youtube_analytics_for_videos() when exact collected-video "
                "filtering is required."
            ),
        }
    except Exception as exc:
        return {
            "status": "error",
            "api_version": YOUTUBE_ANALYTICS_API_VERSION,
            "reports": None,
            "error": _api_error_message(exc),
        }


def collect_youtube_analytics_for_videos(
    credentials: Credentials,
    video_ids: list[str],
) -> dict:
    """Expanded Analytics including per-video rows; safe for use inside the callback."""
    try:
        reports = _collect_analytics_reports(credentials, video_ids)
        return {
            "status": "success",
            "api_version": YOUTUBE_ANALYTICS_API_VERSION,
            "reports": reports,
        }
    except Exception as exc:
        return {
            "status": "error",
            "api_version": YOUTUBE_ANALYTICS_API_VERSION,
            "reports": None,
            "error": _api_error_message(exc),
        }


# ---------------------------------------------------------------------------
# Normalization / derived metrics
# ---------------------------------------------------------------------------


def _analytics_rows_by_video(analytics: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    reports = (analytics or {}).get("reports") or {}
    per_video = reports.get("per_video") or {}
    for batch in per_video.get("batches", []):
        for row in batch.get("rows", []):
            video_id = row.get("video")
            if video_id:
                result[video_id] = row
    return result


def _derive_video(video: dict[str, Any], analytics_row: dict[str, Any] | None) -> dict[str, Any]:
    snippet = video.get("snippet", {})
    content = video.get("contentDetails", {})
    statistics_data = video.get("statistics", {})
    analytics_row = analytics_row or {}

    duration_seconds = _parse_duration_seconds(content.get("duration"))
    views = _safe_int(statistics_data.get("viewCount"))
    likes = _safe_int(statistics_data.get("likeCount"))
    comments = _safe_int(statistics_data.get("commentCount"))

    analytics_views = _safe_float(analytics_row.get("views"))
    analytics_likes = _safe_float(analytics_row.get("likes"))
    analytics_comments = _safe_float(analytics_row.get("comments"))
    analytics_shares = _safe_float(analytics_row.get("shares"))

    # A practical content-length flag for modeling. This is not a claim that
    # every <= 180-second video is a Short; it is an engineering heuristic.
    short_form_heuristic = duration_seconds <= 180 and duration_seconds > 0

    text_for_hashtags = " ".join([snippet.get("title") or "", snippet.get("description") or ""])
    hashtags = _extract_hashtags(text_for_hashtags)

    return {
        "id": video.get("id"),
        "title": snippet.get("title"),
        "description": snippet.get("description"),
        "published_at": snippet.get("publishedAt"),
        "channel_id": snippet.get("channelId"),
        "channel_title": snippet.get("channelTitle"),
        "category_id": snippet.get("categoryId"),
        "tags": snippet.get("tags", []),
        "hashtags": hashtags,
        "topic_categories": _normalize_topic_categories(
            (video.get("topicDetails") or {}).get("topicCategories", [])
        ),
        "default_language": snippet.get("defaultLanguage"),
        "default_audio_language": snippet.get("defaultAudioLanguage"),
        "duration_iso8601": content.get("duration"),
        "duration_seconds": duration_seconds,
        "definition": content.get("definition"),
        "caption_available": content.get("caption"),
        "has_paid_product_placement": (video.get("paidProductPlacementDetails") or {}).get(
            "hasPaidProductPlacement"
        ),
        "licensed_content": content.get("licensedContent"),
        "projection": content.get("projection"),
        "statistics": statistics_data,
        "analytics": analytics_row,
        "derived": {
            "short_form_heuristic": short_form_heuristic,
            "long_form_heuristic": not short_form_heuristic if duration_seconds else False,
            "engagement_rate_by_views": _safe_ratio(
                likes + comments,
                views,
            ),
            "analytics_engagement_rate_by_views": _safe_ratio(
                analytics_likes + analytics_comments + analytics_shares,
                analytics_views,
            ),
            "views_to_likes_ratio": _safe_ratio(views, likes),
            "views_to_comments_ratio": _safe_ratio(views, comments),
            "analytics_views": analytics_views,
            "analytics_likes": analytics_likes,
            "analytics_comments": analytics_comments,
            "analytics_shares": analytics_shares,
        },
    }


def _derive_creator_metrics(
    channel: dict[str, Any],
    videos: list[dict[str, Any]],
    analytics: dict[str, Any],
) -> dict[str, Any]:
    statistics_data = channel.get("statistics", {})
    subscriber_count = _safe_int(statistics_data.get("subscriberCount"))

    video_rows = _analytics_rows_by_video(analytics)
    normalized_videos = [
        _derive_video(video, video_rows.get(video.get("id", ""))) for video in videos
    ]

    views = [_safe_int(v.get("statistics", {}).get("viewCount")) for v in videos]
    likes = [_safe_int(v.get("statistics", {}).get("likeCount")) for v in videos]
    comments = [_safe_int(v.get("statistics", {}).get("commentCount")) for v in videos]
    durations = [
        _parse_duration_seconds(v.get("contentDetails", {}).get("duration")) for v in videos
    ]

    analytics_rows = list(video_rows.values())
    analytics_views = [_safe_float(r.get("views")) for r in analytics_rows]
    analytics_likes = [_safe_float(r.get("likes")) for r in analytics_rows]
    analytics_comments = [_safe_float(r.get("comments")) for r in analytics_rows]
    analytics_shares = [_safe_float(r.get("shares")) for r in analytics_rows]

    now = datetime.now(UTC)
    last_30 = 0
    last_90 = 0
    for video in videos:
        published = _parse_iso_datetime(video.get("snippet", {}).get("publishedAt"))
        if not published:
            continue
        age_days = (now - published).total_seconds() / 86400
        if age_days <= 30:
            last_30 += 1
        if age_days <= 90:
            last_90 += 1

    hashtag_counter = Counter()
    tag_counter = Counter()
    topic_counter = Counter()
    for raw_video, normalized_video in zip(videos, normalized_videos, strict=True):
        hashtag_counter.update(normalized_video.get("hashtags", []))
        tag_counter.update(
            tag.lower() for tag in normalized_video.get("tags", []) if isinstance(tag, str)
        )
        topic_categories = raw_video.get("topicDetails", {}).get("topicCategories", [])
        topic_counter.update(topic_categories)

    short_count = sum(1 for video in normalized_videos if video["derived"]["short_form_heuristic"])
    long_count = sum(1 for video in normalized_videos if video["derived"]["long_form_heuristic"])

    return {
        "subscriber_count": subscriber_count,
        "video_count_collected": len(videos),
        "average_views": _mean(views),
        "median_views": _median(views),
        "average_likes": _mean(likes),
        "median_likes": _median(likes),
        "average_comments": _mean(comments),
        "median_comments": _median(comments),
        "average_duration_seconds": _mean(durations),
        "median_duration_seconds": _median(durations),
        "engagement_rate_by_views": _safe_ratio(
            _mean(likes) + _mean(comments),
            _mean(views),
        ),
        "views_to_subscriber_ratio": _safe_ratio(
            _mean(views),
            subscriber_count,
        ),
        "videos_last_30_days": last_30,
        "videos_last_90_days": last_90,
        "upload_frequency_per_30_days": last_30,
        "upload_frequency_per_90_days": last_90,
        "short_form_heuristic_ratio": _safe_ratio(short_count, len(videos)),
        "long_form_heuristic_ratio": _safe_ratio(long_count, len(videos)),
        "top_hashtags": [
            {"hashtag": tag, "count": count} for tag, count in hashtag_counter.most_common(20)
        ],
        "top_tags": [{"tag": tag, "count": count} for tag, count in tag_counter.most_common(20)],
        "top_topic_categories": [
            {"topic": topic, "count": count} for topic, count in topic_counter.most_common(20)
        ],
        "analytics_average_views": _mean(analytics_views),
        "analytics_average_likes": _mean(analytics_likes),
        "analytics_average_comments": _mean(analytics_comments),
        "analytics_average_shares": _mean(analytics_shares),
        "analytics_engagement_rate": _safe_ratio(
            _mean(analytics_likes) + _mean(analytics_comments) + _mean(analytics_shares),
            _mean(analytics_views),
        ),
    }



def _vtt_to_plain_text(vtt_text: str) -> str:
    """Convert a downloaded WebVTT caption file to plain transcript text."""
    lines: list[str] = []
    for line in vtt_text.splitlines():
        line = line.strip()
        if not line or line == "WEBVTT" or "-->" in line:
            continue
        if line.isdigit():
            continue
        lines.append(line)
    return " ".join(lines)


def collect_youtube_transcripts(
    credentials: Credentials,
    videos: list[dict[str, Any]],
    limit: int = 10,
) -> dict[str, Any]:
    """
    Collect captions/transcripts for the creator's top videos by public view count.

    YouTube caption listing/downloading requires the youtube.force-ssl scope (or
    a partner scope). Videos without an available caption track are recorded as
    no_caption_track rather than failing the complete social collection.
    """
    granted = getattr(credentials, "granted_scopes", None) or getattr(credentials, "scopes", None)
    # Only a real list of scopes can say caption access is missing; anything else means unknown.
    if isinstance(granted, (list, tuple, set, frozenset)) and YOUTUBE_CAPTIONS_SCOPE not in granted:
        # The creator didn't grant caption access (an optional scope): skip, don't fail.
        return {
            "status": "skipped",
            "reason": "youtube.force-ssl not granted",
            "top_n": 0,
            "selection_method": "view_count_desc",
            "videos": [],
            "latency_ms": 0.0,
        }

    youtube = build("youtube", "v3", credentials=credentials)

    ranked_videos = sorted(
        [video for video in videos if video.get("id")],
        key=lambda video: _safe_int(
            (video.get("statistics") or {}).get("viewCount"),
            0,
        ),
        reverse=True,
    )[: max(0, limit)]

    results: list[dict[str, Any]] = []
    transcript_started = time.perf_counter()

    for rank, video in enumerate(ranked_videos, start=1):
        video_id = video.get("id")
        title = (video.get("snippet") or {}).get("title") or ""
        view_count = _safe_int(
            (video.get("statistics") or {}).get("viewCount"),
            0,
        )

        item: dict[str, Any] = {
            "rank": rank,
            "video_id": video_id,
            "title": title,
            "view_count": view_count,
            "language": None,
            "track_kind": None,
            "status": None,
            "transcript": None,
        }

        try:
            caption_response = (
                youtube.captions()
                .list(part="id,snippet", videoId=video_id)
                .execute()
            )
            tracks = [
                track
                for track in (caption_response.get("items") or [])
                if not (track.get("snippet") or {}).get("isDraft")
            ]

            if not tracks:
                item["status"] = "no_caption_track"
                results.append(item)
                continue

            selected = next(
                (
                    track for track in tracks
                    if (track.get("snippet") or {}).get("language") == "en"
                ),
                tracks[0],
            )

            snippet = selected.get("snippet") or {}
            item["language"] = snippet.get("language")
            item["track_kind"] = snippet.get("trackKind")

            request = youtube.captions().download(
                id=selected.get("id"),
                tfmt="vtt",
            )
            buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(buffer, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()

            item["transcript"] = _vtt_to_plain_text(
                buffer.getvalue().decode("utf-8", errors="replace")
            )
            item["status"] = "success"

        except Exception as exc:
            item["status"] = "error"
            item["error"] = _api_error_message(exc)

        results.append(item)

    return {
        "status": "success",
        "top_n": len(ranked_videos),
        "selection_method": "view_count_desc",
        "videos": results,
        "latency_ms": round((time.perf_counter() - transcript_started) * 1000, 2),
    }


def _analytics_rows(report: Any) -> list[dict[str, Any]]:
    """Return actual Analytics rows, preserving an empty list when unavailable."""
    if not isinstance(report, dict):
        return []
    rows = report.get("rows")
    return rows if isinstance(rows, list) else []


def _audience_summary(demographics: Any, countries: Any) -> dict[str, Any]:
    """Derive compact audience indicators only from returned Analytics rows."""
    demographic_rows = _analytics_rows(demographics)
    country_rows = _analytics_rows(countries)
    result: dict[str, Any] = {}

    age_shares: dict[str, float] = {}
    gender_shares: dict[str, float] = {}
    for row in demographic_rows:
        if not isinstance(row, dict):
            continue
        age = row.get("ageGroup")
        gender = row.get("gender")
        share = _safe_float(row.get("viewerPercentage"), -1.0)
        if share < 0:
            continue
        if age:
            age_shares[str(age)] = age_shares.get(str(age), 0.0) + share
        if gender:
            gender_shares[str(gender).lower()] = gender_shares.get(str(gender).lower(), 0.0) + share

    # YouTube viewerPercentage is generally reported per age/gender combination.
    # Aggregate gender rows by age, and gender rows across age groups only when
    # the API returns the corresponding dimensions/values.
    for age, share in age_shares.items():
        result[age] = round(share, 2)
    for gender, share in gender_shares.items():
        result[gender] = round(share, 2)

    valid_countries = [
        row for row in country_rows
        if isinstance(row, dict) and row.get("country")
    ]
    if valid_countries:
        by_views = sorted(valid_countries, key=lambda r: _safe_float(r.get("views")), reverse=True)
        total_views = sum(_safe_float(row.get("views")) for row in valid_countries)
        top = by_views[0]
        result["top_country"] = top.get("country")
        if total_views > 0:
            result[f"{top.get('country')}_share"] = round(
                100.0 * _safe_float(top.get("views")) / total_views, 2
            )
    return result


def _normalize_youtube_payload(
    *,
    channel: dict[str, Any],
    data_api: dict[str, Any],
    analytics: dict[str, Any],
    transcripts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_videos = data_api.get("videos", [])
    analytics_rows = _analytics_rows_by_video(analytics)
    transcript_by_video_id = {
        item.get("video_id"): item
        for item in ((transcripts or {}).get("videos") or [])
        if item.get("video_id")
    }

    normalized_videos = []
    for video in raw_videos:
        normalized = _derive_video(video, analytics_rows.get(video.get("id", "")))
        transcript_item = transcript_by_video_id.get(video.get("id"), {})
        normalized["transcript"] = transcript_item.get("transcript")
        normalized["transcript_status"] = transcript_item.get("status", "not_requested")
        normalized["transcript_language"] = transcript_item.get("language")
        normalized["transcript_track_kind"] = transcript_item.get("track_kind")
        normalized_videos.append(normalized)

    derived_creator_metrics = _derive_creator_metrics(
        channel,
        raw_videos,
        analytics,
    )

    return {
        "schema": {
            "name": "brandbridge.youtube.normalized",
            "version": "2.0",
        },
        "provider": "youtube",
        "api_version": "v3",
        "authentication": {
            "login_type": "google_oauth",
            "analytics_enabled": analytics.get("status") == "success",
        },
        "channel": {
            "id": channel.get("id"),
            "title": channel.get("snippet", {}).get("title"),
            "description": channel.get("snippet", {}).get("description"),
            "custom_url": channel.get("snippet", {}).get("customUrl"),
            "published_at": channel.get("snippet", {}).get("publishedAt"),
            "country": channel.get("snippet", {}).get("country"),
            "default_language": channel.get("snippet", {}).get("defaultLanguage"),
            "statistics": channel.get("statistics", {}),
            "content_details": channel.get("contentDetails", {}),
            "status": channel.get("status", {}),
            "branding": channel.get("brandingSettings", {}),
            "topic_details": channel.get("topicDetails", {}),
            "topic_categories": _normalize_topic_categories(
                (channel.get("topicDetails") or {}).get("topicCategories", [])
            ),
            "localizations": channel.get("localizations", {}),
        },
        "videos": normalized_videos,
        "channel_analytics": (analytics.get("reports") or {}).get("channel_summary"),
        "daily_analytics": (analytics.get("reports") or {}).get("daily"),
        "country_analytics": {
            **((analytics.get("reports") or {}).get("country") or {}),
            "rows": _analytics_rows((analytics.get("reports") or {}).get("country")),
        },
        "demographics": {
            **((analytics.get("reports") or {}).get("demographics") or {}),
            "rows": _analytics_rows((analytics.get("reports") or {}).get("demographics")),
        },
        "audience_summary": _audience_summary(
            (analytics.get("reports") or {}).get("demographics"),
            (analytics.get("reports") or {}).get("country"),
        ),
        "derived_creator_metrics": derived_creator_metrics,
        "provenance": {
            "channel_metadata": "AUTHORIZED_API",
            "video_metadata": "AUTHORIZED_API",
            "video_statistics": "AUTHORIZED_API",
            "analytics": "AUTHORIZED_API",
            "derived_metrics": "AI_DERIVED",
            "hashtags": "AI_DERIVED",
        },
        "diagnostics": {
            "restricted_channel_fields": channel.get("_brandbridge_restricted_fields"),
            "video_collection": data_api.get("video_collection"),
            "collection_timestamp": data_api.get("collection_timestamp"),
        },
    }


# ---------------------------------------------------------------------------
# Backward-compatible save function
# ---------------------------------------------------------------------------


def save_youtube_combined(
    channel_id: str,
    *,
    handle: str | None,
    authorized_channel: dict,
    data_api: dict,
    analytics: dict,
    transcripts: dict | None = None,
    credentials: Credentials,
) -> Path:
    """Save raw + normalized YouTube data in the existing POC location."""
    project_root = Path(__file__).resolve().parents[4]
    output_dir = project_root / "data" / "raw" / "social_connections" / "youtube" / "combined"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{channel_id}.json"

    channel = data_api.get("channel") or authorized_channel
    if isinstance(channel, list):
        channel = channel[0] if channel else authorized_channel

    normalized = _normalize_youtube_payload(
        channel=channel,
        data_api=data_api,
        analytics=analytics,
        transcripts=transcripts,
    )

    token_received_at_raw = getattr(credentials, "_brandbridge_token_received_at", None)
    token_received_at_dt = (
        _parse_iso_datetime(token_received_at_raw) if token_received_at_raw else None
    )
    expires_in_raw = getattr(credentials, "_brandbridge_expires_in", None)
    expiry_dt = credentials.expiry
    if expiry_dt is not None:
        # google-auth credentials may expose expiry as a naive datetime.
        # Normalize it to UTC before subtracting an aware datetime.
        if expiry_dt.tzinfo is None:
            expiry_dt = expiry_dt.replace(tzinfo=UTC)
        else:
            expiry_dt = expiry_dt.astimezone(UTC)

    # Keep the token-response lifetime paired with token_received_at.
    original_expires_in = (
        _safe_int(expires_in_raw, 0) if expires_in_raw is not None else None
    )
    expires_in = (
        max(0, int((expiry_dt - datetime.now(UTC)).total_seconds()))
        if expiry_dt is not None else None
    )
    if token_received_at_dt is None:
        token_received_at_dt = datetime.now(UTC)
        token_received_at_source = "COLLECTION_TIME_FALLBACK"
    else:
        token_received_at_source = "GOOGLE_TOKEN_RESPONSE"
    token_expires_at_dt = (
        token_received_at_dt + timedelta(seconds=original_expires_in)
        if original_expires_in is not None else expiry_dt
    )

    payload = {
        "metadata": {
            "provider": "youtube",
            "channel_id": channel_id,
            "handle": handle,
            "source": "BrandBridge AI social OAuth POC",
            "schema_version": "2.0",
            "collected_at": _utc_now(),
        },
        "authorization": {
            "scopes": list(credentials.scopes or []),
            "access_token": encrypt_token(credentials.token),
            "refresh_token": encrypt_token(credentials.refresh_token),
            "token_uri": credentials.token_uri,
            "expiry": (
                credentials.expiry.isoformat()
                if credentials.expiry else None
            ),
            "expires_in": original_expires_in,
            "remaining_expires_in": expires_in,
            "original_expires_in": original_expires_in,
            "token_received_at": token_received_at_dt.isoformat(),
            "token_received_at_source": token_received_at_source,
            "token_expires_at": token_expires_at_dt.isoformat() if token_expires_at_dt else None,
            "has_refresh_token": bool(credentials.refresh_token),
        },
        "authorized_channel": authorized_channel,
        "youtube_data_api_v3": data_api,
        "youtube_analytics_api": analytics,
        "youtube_transcripts": transcripts or {
            "status": "not_requested",
            "top_n": 0,
            "videos": [],
        },
        "normalized": normalized,
    }

    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    return output_path


# ---------------------------------------------------------------------------
# Helper used by the social OAuth callback
# ---------------------------------------------------------------------------


def collect_youtube_oauth_bundle(
    credentials: Credentials,
    channel_id: str,
    *,
    handle: str | None = None,
) -> tuple[dict, dict, Path]:
    """
    One-call collector for the OAuth callback.

    It first collects Data API data, then uses the collected video IDs for the
    expanded Analytics report, then saves the combined JSON. This avoids the
    limitation of the legacy collect_youtube_analytics(credentials) signature.
    """
    data_api = collect_youtube_data(credentials, channel_id)
    video_ids = [video.get("id") for video in data_api.get("videos", []) if video.get("id")]
    analytics = collect_youtube_analytics_for_videos(credentials, video_ids)
    transcripts = collect_youtube_transcripts(
        credentials,
        data_api.get("videos", []),
        limit=10,
    )
    authorized_channel = verify_authorized_channel(credentials)
    output_path = save_youtube_combined(
        channel_id,
        handle=handle,
        authorized_channel=authorized_channel,
        data_api=data_api,
        analytics=analytics,
        transcripts=transcripts,
        credentials=credentials,
    )
    return data_api, analytics, output_path
