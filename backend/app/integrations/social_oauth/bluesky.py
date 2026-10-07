from __future__ import annotations

import json
import os
import re
import statistics
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from .config import BLUESKY_PUBLIC_API

# ============================================================
# Configuration
# ============================================================
PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw" / "social_connections" / "bluesky" / "combined"
BLUESKY_RAW_DIR = Path(os.getenv("BLUESKY_RAW_DIR", str(DEFAULT_RAW_DIR)))
BLUESKY_API_TIMEOUT = int(os.getenv("BLUESKY_API_TIMEOUT", "20"))
BLUESKY_MAX_POSTS = max(1, int(os.getenv("BLUESKY_MAX_POSTS", "500")))
BLUESKY_POST_PAGE_SIZE = min(100, max(1, int(os.getenv("BLUESKY_POST_PAGE_SIZE", "100"))))
BLUESKY_MAX_FOLLOWERS = max(0, int(os.getenv("BLUESKY_MAX_FOLLOWERS", "200")))
BLUESKY_MAX_FOLLOWS = max(0, int(os.getenv("BLUESKY_MAX_FOLLOWS", "200")))
BLUESKY_GRAPH_PAGE_SIZE = min(100, max(1, int(os.getenv("BLUESKY_GRAPH_PAGE_SIZE", "100"))))


def _env_bool(name: str, default: bool = True) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "y"}


BLUESKY_COLLECT_FOLLOWER_SAMPLE = _env_bool("BLUESKY_COLLECT_FOLLOWER_SAMPLE", True)
BLUESKY_COLLECT_FOLLOWING_SAMPLE = _env_bool("BLUESKY_COLLECT_FOLLOWING_SAMPLE", True)

BLUESKY_PROFILE_ENDPOINT = f"{BLUESKY_PUBLIC_API}/app.bsky.actor.getProfile"
BLUESKY_AUTHOR_FEED_ENDPOINT = f"{BLUESKY_PUBLIC_API}/app.bsky.feed.getAuthorFeed"
BLUESKY_FOLLOWERS_ENDPOINT = f"{BLUESKY_PUBLIC_API}/app.bsky.graph.getFollowers"
BLUESKY_FOLLOWS_ENDPOINT = f"{BLUESKY_PUBLIC_API}/app.bsky.graph.getFollows"

HASHTAG_PATTERN = re.compile(r"(?<!\w)#([\w\u0080-\uffff-]+)", re.UNICODE)
URL_PATTERN = re.compile(r"https?://[^\s]+", re.IGNORECASE)


# ============================================================
# Helpers
# ============================================================
def normalize_handle(handle: str) -> str:
    """Normalize a Bluesky handle, @handle, or bsky.app profile URL."""
    if not handle:
        raise ValueError("Bluesky handle is required.")
    value = handle.strip().lstrip("@")
    for prefix in (
        "https://bsky.app/profile/",
        "http://bsky.app/profile/",
        "https://www.bsky.app/profile/",
        "http://www.bsky.app/profile/",
    ):
        if value.startswith(prefix):
            value = value[len(prefix) :]
            break
    value = value.rstrip("/").strip()
    if not value:
        raise ValueError("Invalid Bluesky handle.")
    return value


def safe_filename(value: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in value)
    return safe[:200]


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (result if result.tzinfo else result.replace(tzinfo=UTC)).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def safe_api_get(endpoint: str, params: dict[str, Any], label: str) -> dict[str, Any]:
    response = requests.get(
        endpoint,
        params=params,
        timeout=BLUESKY_API_TIMEOUT,
        headers={"Accept": "application/json", "User-Agent": "BrandBridgeAI/1.0"},
    )
    if not response.ok:
        raise RuntimeError(
            f"{label} failed with HTTP {response.status_code}: {response.text[:1000]}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(f"{label} returned non-JSON data.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"{label} returned an unexpected response type.")
    return payload


def safe_optional_call(
    label: str, fn: Callable[[], Any], default: Any
) -> tuple[Any, dict[str, Any]]:
    try:
        return fn(), {"status": "success", "error": None}
    except Exception as exc:
        print(f"BLUESKY {label} unavailable: {type(exc).__name__}: {exc}")
        return default, {"status": "unavailable", "error": f"{type(exc).__name__}: {exc}"}


def extract_hashtags(text: str | None) -> list[str]:
    if not text:
        return []
    return list(
        dict.fromkeys(tag.lower().strip("-") for tag in HASHTAG_PATTERN.findall(text) if tag)
    )


def extract_urls(text: str | None) -> list[str]:
    return URL_PATTERN.findall(text or "")


# ============================================================
# Profile
# ============================================================
def get_profile(handle: str) -> dict[str, Any]:
    return safe_api_get(
        BLUESKY_PROFILE_ENDPOINT,
        {"actor": normalize_handle(handle)},
        "Bluesky profile lookup",
    )


# ============================================================
# Posts / author feed
# ============================================================
def normalize_post_view(item: dict[str, Any]) -> dict[str, Any]:
    post = item.get("post") or {}
    author = post.get("author") or {}
    record = post.get("record") or {}
    embed = post.get("embed") or {}
    text = record.get("text") or ""
    hashtags = extract_hashtags(text)
    urls = extract_urls(text)
    embed_type = embed.get("$type", "")

    return {
        "uri": post.get("uri"),
        "cid": post.get("cid"),
        "author": {
            "did": author.get("did"),
            "handle": author.get("handle"),
            "display_name": author.get("displayName"),
            "avatar": author.get("avatar"),
        },
        "record": {
            "text": text,
            "created_at": record.get("createdAt") or post.get("indexedAt"),
            "langs": record.get("langs") or [],
            "facets": record.get("facets") or [],
            "reply": record.get("reply"),
            "embed": record.get("embed"),
        },
        "indexed_at": post.get("indexedAt"),
        "labels": post.get("labels") or [],
        "statistics": {
            "like_count": int(post.get("likeCount") or 0),
            "repost_count": int(post.get("repostCount") or 0),
            "reply_count": int(post.get("replyCount") or 0),
            "quote_count": int(post.get("quoteCount") or 0),
        },
        "embed": embed,
        "hashtags": hashtags,
        "hashtag_count": len(hashtags),
        "urls": urls,
        "url_count": len(urls),
        "is_reply": bool(record.get("reply")),
        "has_media": any(
            x in embed_type for x in ("embed.images", "embed.video", "embed.recordWithMedia")
        ),
        "has_external": "embed.external" in embed_type,
        "raw": item,
    }


def get_author_feed(
    actor: str,
    *,
    max_posts: int = BLUESKY_MAX_POSTS,
    page_size: int = BLUESKY_POST_PAGE_SIZE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    actor = normalize_handle(actor)
    posts: list[dict[str, Any]] = []
    raw_pages: list[dict[str, Any]] = []
    cursor: str | None = None

    while len(posts) < max_posts:
        limit = min(page_size, max_posts - len(posts))
        params: dict[str, Any] = {"actor": actor, "limit": limit, "filter": "posts_no_replies"}
        if cursor:
            params["cursor"] = cursor
        payload = safe_api_get(BLUESKY_AUTHOR_FEED_ENDPOINT, params, "Bluesky author feed")
        raw_pages.append(payload)
        feed = payload.get("feed") or []
        for item in feed:
            if isinstance(item, dict):
                posts.append(normalize_post_view(item))
                if len(posts) >= max_posts:
                    break
        next_cursor = payload.get("cursor")
        if not feed or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    return posts, {
        "pages_collected": len(raw_pages),
        "posts_collected": len(posts),
        "last_cursor": cursor,
        "raw_pages": raw_pages,
    }


# ============================================================
# Followers / following samples
# ============================================================
def _collect_graph(
    endpoint: str, actor: str, max_items: int, label: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if max_items <= 0:
        return [], {
            "pages_collected": 0,
            "items_collected": 0,
            "last_cursor": None,
            "raw_pages": [],
            "collection_skipped": True,
        }

    actor = normalize_handle(actor)
    key = "followers" if endpoint == BLUESKY_FOLLOWERS_ENDPOINT else "follows"
    items: list[dict[str, Any]] = []
    raw_pages: list[dict[str, Any]] = []
    cursor: str | None = None

    while len(items) < max_items:
        limit = min(BLUESKY_GRAPH_PAGE_SIZE, max_items - len(items))
        params: dict[str, Any] = {"actor": actor, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        payload = safe_api_get(endpoint, params, label)
        raw_pages.append(payload)
        page_items = payload.get(key) or []
        for item in page_items:
            if isinstance(item, dict):
                items.append(
                    {
                        "did": item.get("did"),
                        "handle": item.get("handle"),
                        "display_name": item.get("displayName"),
                        "avatar": item.get("avatar"),
                        "viewer": item.get("viewer"),
                        "labels": item.get("labels") or [],
                    }
                )
                if len(items) >= max_items:
                    break
        next_cursor = payload.get("cursor")
        if not page_items or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    return items, {
        "pages_collected": len(raw_pages),
        "items_collected": len(items),
        "last_cursor": cursor,
        "raw_pages": raw_pages,
        "collection_skipped": False,
    }


def get_followers(actor: str, *, max_items: int = BLUESKY_MAX_FOLLOWERS):
    return _collect_graph(BLUESKY_FOLLOWERS_ENDPOINT, actor, max_items, "Bluesky followers")


def get_follows(actor: str, *, max_items: int = BLUESKY_MAX_FOLLOWS):
    return _collect_graph(BLUESKY_FOLLOWS_ENDPOINT, actor, max_items, "Bluesky following")


# ============================================================
# Derived metrics
# ============================================================
def _values(posts: list[dict[str, Any]], field: str) -> list[int]:
    return [int((p.get("statistics") or {}).get(field) or 0) for p in posts]


def _mean(values: list[int]) -> float:
    return round(statistics.mean(values), 4) if values else 0.0


def _median(values: list[int]) -> float:
    return round(statistics.median(values), 4) if values else 0.0


def calculate_derived_creator_metrics(
    profile: dict[str, Any], posts: list[dict[str, Any]]
) -> dict[str, Any]:
    followers = int(profile.get("followersCount") or 0)
    follows = int(profile.get("followsCount") or 0)
    declared_posts = int(profile.get("postsCount") or 0)
    likes = _values(posts, "like_count")
    reposts = _values(posts, "repost_count")
    replies = _values(posts, "reply_count")
    quotes = _values(posts, "quote_count")
    engagement = [a + b + c + d for a, b, c, d in zip(likes, reposts, replies, quotes, strict=True)]

    now = datetime.now(UTC)
    recent_30 = 0
    recent_90 = 0
    dates: list[datetime] = []
    hashtags: Counter[str] = Counter()
    languages: Counter[str] = Counter()
    media_count = 0
    external_count = 0

    for post in posts:
        dt = parse_datetime((post.get("record") or {}).get("created_at") or post.get("indexed_at"))
        if dt:
            dates.append(dt)
            recent_30 += dt >= now - timedelta(days=30)
            recent_90 += dt >= now - timedelta(days=90)
        hashtags.update(post.get("hashtags") or [])
        languages.update(
            str(x).lower() for x in ((post.get("record") or {}).get("langs") or []) if x
        )
        media_count += bool(post.get("has_media"))
        external_count += bool(post.get("has_external"))

    span_days = max(1, (max(dates) - min(dates)).days) if len(dates) >= 2 else None
    posts_per_week = round(len(posts) / (span_days / 7), 4) if span_days else 0.0
    per_post_rates = [(x / followers) for x in engagement if followers] if followers else []

    return {
        "followers": followers,
        "following": follows,
        "declared_posts_count": declared_posts,
        "posts_collected": len(posts),
        "posts_last_30_days": int(recent_30),
        "posts_last_90_days": int(recent_90),
        "activity_span_days": span_days,
        "upload_frequency_per_week": posts_per_week,
        "average_likes": _mean(likes),
        "median_likes": _median(likes),
        "average_reposts": _mean(reposts),
        "median_reposts": _median(reposts),
        "average_replies": _mean(replies),
        "median_replies": _median(replies),
        "average_quotes": _mean(quotes),
        "median_quotes": _median(quotes),
        "average_total_engagement": _mean(engagement),
        "median_total_engagement": _median(engagement),
        "engagement_rate_mean": round(statistics.mean(per_post_rates), 6)
        if per_post_rates
        else 0.0,
        "engagement_rate_overall": round(sum(engagement) / (len(engagement) * followers), 6)
        if engagement and followers
        else 0.0,
        "media_post_ratio": round(media_count / len(posts), 6) if posts else 0.0,
        "external_link_post_ratio": round(external_count / len(posts), 6) if posts else 0.0,
        "views_available": False,
        "average_views": None,
        "note_on_views": (
            "Bluesky public author-feed data does not provide a standard public post "
            "view-count metric comparable to YouTube."
        ),
        "top_hashtags": [{"hashtag": x, "count": n} for x, n in hashtags.most_common(30)],
        "top_languages": [{"language": x, "count": n} for x, n in languages.most_common(20)],
    }


# ============================================================
# Normalized payload + persistence
# ============================================================
def build_normalized_payload(
    requested_identifier: str,
    profile: dict[str, Any],
    posts: list[dict[str, Any]],
    followers: list[dict[str, Any]],
    follows: list[dict[str, Any]],
    derived_metrics: dict[str, Any],
    diagnostics: dict[str, Any],
) -> dict[str, Any]:
    return {
        "schema": {"name": "brandbridge.bluesky.normalized", "version": "2.0"},
        "provider": "bluesky",
        "api_type": "AT Protocol public XRPC API",
        "authentication": {"authentication_required": False, "login_type": "public_observable"},
        "collection": {
            "collected_at": utc_now(),
            "requested_identifier": requested_identifier,
            "profile_handle": profile.get("handle"),
            "did": profile.get("did"),
            "profile_url": f"https://bsky.app/profile/{profile['handle']}"
            if profile.get("handle")
            else None,
            "post_limit": BLUESKY_MAX_POSTS,
            "follower_sample_limit": BLUESKY_MAX_FOLLOWERS,
            "following_sample_limit": BLUESKY_MAX_FOLLOWS,
        },
        "profile": {
            "did": profile.get("did"),
            "handle": profile.get("handle"),
            "display_name": profile.get("displayName"),
            "description": profile.get("description"),
            "avatar": profile.get("avatar"),
            "banner": profile.get("banner"),
            "followers_count": profile.get("followersCount"),
            "follows_count": profile.get("followsCount"),
            "posts_count": profile.get("postsCount"),
            "created_at": profile.get("createdAt"),
            "indexed_at": profile.get("indexedAt"),
            "viewer": profile.get("viewer"),
            "labels": profile.get("labels") or [],
            "associated": profile.get("associated"),
            "pinned_post": profile.get("pinnedPost"),
        },
        "posts": posts,
        "graph": {
            "followers_sample": followers,
            "following_sample": follows,
            "followers_sample_count": len(followers),
            "following_sample_count": len(follows),
        },
        "derived_creator_metrics": derived_metrics,
        "provenance": {
            "profile": "PUBLIC_OBSERVABLE",
            "posts": "PUBLIC_OBSERVABLE",
            "followers": "PUBLIC_OBSERVABLE",
            "following": "PUBLIC_OBSERVABLE",
            "derived_metrics": "AI_DERIVED",
        },
        "collection_diagnostics": diagnostics,
    }


def save_bluesky_json(
    profile: dict[str, Any], requested_identifier: str, *, payload: dict[str, Any] | None = None
) -> Path:
    BLUESKY_RAW_DIR.mkdir(parents=True, exist_ok=True)
    filename_id = safe_filename(profile.get("did") or profile.get("handle") or requested_identifier)
    output_path = BLUESKY_RAW_DIR / f"{filename_id}.json"

    if payload is None:
        payload = {
            "metadata": {
                "provider": "bluesky",
                "collected_at": utc_now(),
                "source": "Bluesky Public API",
                "api_endpoint": BLUESKY_PROFILE_ENDPOINT,
                "authentication_required": False,
                "requested_identifier": requested_identifier,
            },
            "profile": profile,
            "profile_url": f"https://bsky.app/profile/{profile['handle']}"
            if profile.get("handle")
            else None,
            "data_provenance": "PUBLIC_OBSERVABLE",
        }

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, ensure_ascii=False)
    return output_path


# ============================================================
# Complete public collector
# ============================================================
def collect_bluesky_data(handle: str) -> dict[str, Any]:
    requested_identifier = normalize_handle(handle)
    print("========== BLUESKY COLLECTION ==========")
    print(f"REQUESTED IDENTIFIER: {requested_identifier}")
    print(f"PUBLIC API: {BLUESKY_PUBLIC_API}")
    print("AUTHENTICATION REQUIRED: False")
    print("========================================")

    # 1. Profile
    print("STEP 1: Getting public profile...")
    profile = get_profile(requested_identifier)
    actual_handle = profile.get("handle")
    did = profile.get("did")
    if not actual_handle or not did:
        raise ValueError("Bluesky API response does not contain an authoritative handle and DID.")
    print(f"STEP 1 OK: @{actual_handle} | DID={did}")

    # 2. Posts
    print("STEP 2: Collecting author feed...")
    posts, post_diag = get_author_feed(actual_handle)
    print(f"STEP 2 OK: {len(posts)} posts across {post_diag['pages_collected']} page(s)")

    # 3. Followers (bounded and optional)
    if BLUESKY_COLLECT_FOLLOWER_SAMPLE:
        print("STEP 3: Collecting follower sample...")
        followers, follower_diag = safe_optional_call(
            "FOLLOWERS",
            lambda: get_followers(actual_handle),
            ([], {"pages_collected": 0, "items_collected": 0, "raw_pages": []}),
        )
    else:
        followers, follower_diag = [], {"status": "skipped", "error": None}
    follower_items_diag = followers[1] if isinstance(followers, tuple) else {}
    followers = followers[0] if isinstance(followers, tuple) else followers
    print(f"STEP 3: {len(followers)} follower sample item(s)")

    # 4. Following (bounded and optional)
    if BLUESKY_COLLECT_FOLLOWING_SAMPLE:
        print("STEP 4: Collecting following sample...")
        follows, following_diag = safe_optional_call(
            "FOLLOWING",
            lambda: get_follows(actual_handle),
            ([], {"pages_collected": 0, "items_collected": 0, "raw_pages": []}),
        )
    else:
        follows, following_diag = [], {"status": "skipped", "error": None}
    following_items_diag = follows[1] if isinstance(follows, tuple) else {}
    follows = follows[0] if isinstance(follows, tuple) else follows
    print(f"STEP 4: {len(follows)} following sample item(s)")

    # 5. Metrics
    print("STEP 5: Calculating deterministic creator metrics...")
    derived_metrics = calculate_derived_creator_metrics(profile, posts)
    print("STEP 5 OK")

    diagnostics = {
        "profile": {"status": "success", "error": None},
        "posts": post_diag,
        "followers": {**follower_items_diag, **follower_diag},
        "following": {**following_items_diag, **following_diag},
        "limits": {
            "max_posts": BLUESKY_MAX_POSTS,
            "post_page_size": BLUESKY_POST_PAGE_SIZE,
            "max_followers": BLUESKY_MAX_FOLLOWERS,
            "max_follows": BLUESKY_MAX_FOLLOWS,
        },
    }

    # 6. Normalize and save
    payload = build_normalized_payload(
        requested_identifier,
        profile,
        posts,
        followers,
        follows,
        derived_metrics,
        diagnostics,
    )
    payload["raw_api_data"] = {
        "profile": profile,
        "author_feed_pages": post_diag.get("raw_pages", []),
        "followers_pages": follower_items_diag.get("raw_pages", []),
        "following_pages": following_items_diag.get("raw_pages", []),
    }

    print("STEP 6: Saving JSON...")
    output_path = save_bluesky_json(profile, requested_identifier, payload=payload)
    print(f"STEP 6 OK: {output_path}")
    print("========================================")

    # Preserve compatibility with existing callers.
    result = dict(profile)
    result.update(
        {
            "profile_url": f"https://bsky.app/profile/{actual_handle}",
            "authentication_required": False,
            "data_provenance": "PUBLIC_OBSERVABLE",
            "saved_json": str(output_path),
            "normalized": payload,
            "derived_creator_metrics": derived_metrics,
            "collection_diagnostics": diagnostics,
        }
    )
    return result


def lookup_bluesky(handle: str) -> dict[str, Any]:
    """Backward-compatible alias used by the existing public-lookup route."""
    return collect_bluesky_data(handle)
