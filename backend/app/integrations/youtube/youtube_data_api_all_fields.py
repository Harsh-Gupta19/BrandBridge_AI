"""BrandBridge AI - unauthenticated YouTube Data API v3 all-field collector.

Collects public Data API v3 data for ~700 unique creators in English/Hindi across
nine BrandBridge categories. Does NOT call YouTube Analytics API or use OAuth.

Requirements: pip install requests
Set YOUTUBE_API_KEY as an environment variable, or enter it when prompted.
Optional environment settings:
  YOUTUBE_TARGET_CREATORS=10
  YOUTUBE_MAX_VIDEOS=100
  YOUTUBE_MAX_COMMENT_THREADS=0   # 0 disables comment collection (same default as youtube.py)
  YOUTUBE_MAX_PLAYLISTS=20
  YOUTUBE_SEARCH_RESULTS_PER_QUERY=50

Output: one JSON per creator in the requested Google Drive-mounted local folder.
"""

from __future__ import annotations

import json
import os
import random
import re
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import requests

API_BASE = "https://www.googleapis.com/youtube/v3"
OUTPUT_DIR = Path(
    r"G:\.shortcut-targets-by-id\11WtdcilMR1r3n466JtpJ_nzYoqntWPAp\AI ML in Practise\Brand-creater AI Capstone Project\Data\YouTubeLiveData"
)
TARGET_CREATORS = int(os.getenv("YOUTUBE_TARGET_CREATORS", "700"))
MAX_VIDEOS = max(0, int(os.getenv("YOUTUBE_MAX_VIDEOS", "100")))
MAX_COMMENT_THREADS = max(0, int(os.getenv("YOUTUBE_MAX_COMMENT_THREADS", "0")))
MAX_PLAYLISTS = max(0, int(os.getenv("YOUTUBE_MAX_PLAYLISTS", "20")))
SEARCH_RESULTS_PER_QUERY = min(50, max(1, int(os.getenv("YOUTUBE_SEARCH_RESULTS_PER_QUERY", "50"))))
REQUEST_TIMEOUT = 30
REQUEST_DELAY = float(os.getenv("YOUTUBE_REQUEST_DELAY_SECONDS", "0.1"))
RNG = random.SystemRandom()

# All nine categories requested by the user. English and Hindi discovery queries
# are used for each category; there is deliberately no subscriber/view/engagement filter.
CATEGORY_QUERIES: dict[str, dict[str, list[str]]] = {
    "beauty_personal_care": {
        "English": ["beauty skincare makeup", "personal care beauty routine"],
        "Hindi": ["ब्यूटी स्किनकेयर मेकअप", "हिंदी पर्सनल केयर ब्यूटी"],
    },
    "fashion_accessories": {
        "English": ["fashion accessories styling", "fashion lookbook clothing"],
        "Hindi": ["हिंदी फैशन एक्सेसरीज", "फैशन स्टाइलिंग कपड़े हिंदी"],
    },
    "food_beverages": {
        "English": ["food recipes cooking drinks", "food vlogger restaurant beverages"],
        "Hindi": ["हिंदी खाना रेसिपी कुकिंग", "भारतीय फूड व्लॉग ड्रिंक्स"],
    },
    "travel_hospitality": {
        "English": ["travel vlogger hotel tourism", "travel guide hospitality"],
        "Hindi": ["हिंदी ट्रैवल व्लॉग पर्यटन", "भारत यात्रा होटल हिंदी"],
    },
    "fitness_wellness": {
        "English": ["fitness workout wellness", "yoga health fitness creator"],
        "Hindi": ["हिंदी फिटनेस वर्कआउट", "योग स्वास्थ्य वेलनेस हिंदी"],
    },
    "gadgets_technology": {
        "English": ["gadgets technology reviews", "tech tutorials smartphones"],
        "Hindi": ["हिंदी टेक गैजेट्स रिव्यू", "मोबाइल टेक्नोलॉजी हिंदी"],
    },
    "children_products": {
        "English": ["kids toys children products family", "children learning toys review"],
        "Hindi": ["हिंदी बच्चों के खिलौने", "बच्चों के प्रोडक्ट्स हिंदी"],
    },
    "personal_life": {
        "English": ["daily life lifestyle vlog", "personal life family daily vlog"],
        "Hindi": ["हिंदी डेली लाइफ व्लॉग", "पर्सनल लाइफ फैमिली व्लॉग हिंदी"],
    },
    "entertainment_arts": {
        "English": ["entertainment arts comedy music", "artist dance theatre entertainment"],
        "Hindi": ["हिंदी मनोरंजन कला कॉमेडी", "हिंदी म्यूजिक डांस कलाकार"],
    },
}

CHANNEL_PARTS = (
    "id,snippet,contentDetails,statistics,topicDetails,status,brandingSettings,localizations"
)
VIDEO_PARTS = "id,snippet,contentDetails,statistics,status,topicDetails,recordingDetails,liveStreamingDetails,localizations,player,paidProductPlacementDetails"
PLAYLIST_PARTS = "id,snippet,contentDetails,status,player,localizations"
PLAYLIST_ITEM_PARTS = "id,snippet,contentDetails,status"
COMMENT_THREAD_PARTS = "id,snippet,replies"

SESSION = requests.Session()
API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return default if value is None or value == "" else int(value)
    except (TypeError, ValueError):
        return default


def safe_ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def mean(values: list[float]) -> float:
    return float(statistics.mean(values)) if values else 0.0


def median(values: list[float]) -> float:
    return float(statistics.median(values)) if values else 0.0


def parse_duration_seconds(value: str | None) -> int:
    if not value:
        return 0
    match = re.fullmatch(
        r"P(?:(?P<days>\d+)D)?T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?",
        value,
    )
    if not match:
        return 0
    return (
        safe_int(match.group("days")) * 86400
        + safe_int(match.group("hours")) * 3600
        + safe_int(match.group("minutes")) * 60
        + safe_int(match.group("seconds"))
    )


def extract_hashtags(text: str | None) -> list[str]:
    tags = re.findall(r"(?<!\w)#([\w]+)", text or "", flags=re.UNICODE)
    return list(dict.fromkeys(tag.lower() for tag in tags))


def map_topic_url(topic_url: str) -> dict[str, str]:
    page = unquote(urlparse(topic_url or "").path.rsplit("/", 1)[-1]).replace("_", " ").strip()
    key = re.sub(r"[^a-z0-9]+", " ", page.lower()).strip()
    aliases = {
        "food": "food_beverages",
        "cooking": "food_beverages",
        "drink": "food_beverages",
        "beverage": "food_beverages",
        "fashion": "fashion_accessories",
        "beauty": "beauty_personal_care",
        "travel": "travel_hospitality",
        "tourism": "travel_hospitality",
        "health": "fitness_wellness",
        "physical fitness": "fitness_wellness",
        "fitness": "fitness_wellness",
        "technology": "gadgets_technology",
        "computer": "gadgets_technology",
        "software": "gadgets_technology",
        "lifestyle": "personal_life",
        "society": "personal_life",
        "film": "entertainment_arts",
        "animation": "entertainment_arts",
        "entertainment": "entertainment_arts",
        "performing arts": "entertainment_arts",
        "comedy": "entertainment_arts",
        "music": "entertainment_arts",
        "hobby": "entertainment_arts",
        "hobbies": "entertainment_arts",
    }
    return {
        "source_url": topic_url,
        "wikipedia_topic": page or None,
        "category_id": aliases.get(key, re.sub(r"[^a-z0-9]+", "_", key).strip("_") or "unknown"),
        "mapping_source": "BRANDBRIDGE_TOPIC_MAP"
        if key in aliases
        else "NORMALIZED_WIKIPEDIA_TITLE",
    }


def api_get(resource: str, params: dict[str, Any]) -> dict[str, Any]:
    query = dict(params)
    query["key"] = API_KEY
    started = time.perf_counter()
    try:
        response = SESSION.get(f"{API_BASE}/{resource}", params=query, timeout=REQUEST_TIMEOUT)
        latency = round((time.perf_counter() - started) * 1000, 2)
        try:
            payload = response.json()
        except ValueError:
            payload = {"raw_text": response.text[:2000]}
        if not response.ok:
            return {
                "available": False,
                "value": None,
                "error": payload.get("error", payload),
                "http_status": response.status_code,
                "latency_ms": latency,
            }
        return {
            "available": True,
            "value": payload,
            "error": None,
            "http_status": response.status_code,
            "latency_ms": latency,
        }
    except Exception as exc:
        return {
            "available": False,
            "value": None,
            "error": str(exc),
            "http_status": None,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    finally:
        time.sleep(REQUEST_DELAY)


def list_all_pages(resource: str, params: dict[str, Any], max_items: int) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    page_token = None
    pages = 0
    errors: list[Any] = []
    truncated = False
    while len(items) < max_items:
        request_params = dict(params)
        request_params["maxResults"] = min(50, max_items - len(items))
        if page_token:
            request_params["pageToken"] = page_token
        result = api_get(resource, request_params)
        if not result["available"]:
            errors.append(result)
            break
        payload = result["value"]
        pages += 1
        items.extend(payload.get("items", []))
        page_token = payload.get("nextPageToken")
        if not page_token:
            break
    if page_token and len(items) >= max_items:
        truncated = True
    return {
        "available": not errors,
        "items": items[:max_items],
        "pages": pages,
        "truncated": truncated,
        "next_page_token": page_token,
        "errors": errors,
        "error": errors[0] if errors else None,
    }


def search_candidates() -> list[dict[str, Any]]:
    candidates: dict[str, dict[str, Any]] = {}
    queries = [
        (cat, language, query)
        for cat, langs in CATEGORY_QUERIES.items()
        for language, query_list in langs.items()
        for query in query_list
    ]
    RNG.shuffle(queries)
    print(f"Searching {len(queries)} category/language query variants...")
    for index, (category, language, query) in enumerate(queries, 1):
        print(f"[{index}/{len(queries)}] {category} | {language} | {query}")
        result = api_get(
            "search",
            {
                "part": "snippet",
                "type": "channel",
                "q": query,
                "maxResults": SEARCH_RESULTS_PER_QUERY,
                "safeSearch": "none",
            },
        )
        if not result["available"]:
            print(f"  Search error: {result['error']}")
            continue
        for item in result["value"].get("items", []):
            channel_id = (item.get("id") or {}).get("channelId")
            if not channel_id:
                continue
            if channel_id not in candidates:
                snip = item.get("snippet", {})
                candidates[channel_id] = {
                    "channel_id": channel_id,
                    "discovery_category": category,
                    "discovery_language": language,
                    "discovery_query": query,
                    "search_snippet": snip,
                    "discovery_queries": [
                        {"category": category, "language": language, "query": query}
                    ],
                }
            else:
                candidates[channel_id]["discovery_queries"].append(
                    {"category": category, "language": language, "query": query}
                )
        print(f"  Unique candidates so far: {len(candidates)}")
    pool = list(candidates.values())
    RNG.shuffle(pool)  # Randomize order; no popularity/subscriber/engagement filters.
    return pool


def select_candidates_balanced(
    candidates: list[dict[str, Any]], target: int
) -> list[dict[str, Any]]:
    """Randomly select creators with approximate category/language balance, no popularity filters."""
    by_category: dict[str, list[tuple[dict[str, Any], dict[str, str]]]] = {
        c: [] for c in CATEGORY_QUERIES
    }
    for candidate in candidates:
        for evidence in candidate.get("discovery_queries", []):
            cat = evidence.get("category")
            if cat in by_category:
                by_category[cat].append((candidate, evidence))
    for pool in by_category.values():
        RNG.shuffle(pool)

    categories = list(CATEGORY_QUERIES)
    # Distribute the remainder across the first categories; difference is at most one.
    base, remainder = divmod(target, len(categories))
    quotas = {cat: base + (1 if i < remainder else 0) for i, cat in enumerate(categories)}
    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    counts = {cat: 0 for cat in categories}

    # First, fill category quotas using randomly shuffled candidates discovered by that category.
    for cat in categories:
        for candidate, evidence in by_category[cat]:
            cid = candidate["channel_id"]
            if counts[cat] >= quotas[cat]:
                break
            if cid in selected_ids:
                continue
            item = dict(candidate)
            item["discovery_category"] = cat
            item["discovery_language"] = evidence.get(
                "language", candidate.get("discovery_language", "Unknown")
            )
            item["discovery_query"] = evidence.get("query", candidate.get("discovery_query"))
            selected.append(item)
            selected_ids.add(cid)
            counts[cat] += 1

    # If duplicates/overlap left any category short, fill remaining slots randomly from the rest.
    if len(selected) < min(target, len(candidates)):
        leftovers = [c for c in candidates if c["channel_id"] not in selected_ids]
        RNG.shuffle(leftovers)
        for candidate in leftovers:
            if len(selected) >= target:
                break
            item = dict(candidate)
            cat = min(categories, key=lambda name: counts[name] / max(quotas[name], 1))
            matching = next(
                (q for q in item.get("discovery_queries", []) if q.get("category") == cat), None
            )
            if matching:
                item["discovery_language"] = matching.get(
                    "language", item.get("discovery_language", "Unknown")
                )
                item["discovery_query"] = matching.get("query", item.get("discovery_query"))
            item["discovery_category"] = cat
            selected.append(item)
            selected_ids.add(item["channel_id"])
            counts[cat] += 1
    RNG.shuffle(selected)
    print("\nApproximate category allocation:")
    for cat in categories:
        print(f"  {cat}: {counts[cat]}")
    print(
        f"Language discovery evidence: {sum(1 for x in selected if x.get('discovery_language') == 'English')} English, "
        f"{sum(1 for x in selected if x.get('discovery_language') == 'Hindi')} Hindi"
    )
    return selected[:target]


def fetch_channel(channel_id: str) -> dict[str, Any] | None:
    result = api_get("channels", {"part": CHANNEL_PARTS, "id": channel_id})
    if not result["available"]:
        return {"available": False, "error": result["error"], "latency_ms": result["latency_ms"]}
    items = result["value"].get("items", [])
    if not items:
        return None
    channel = items[0]
    channel["_brandbridge_restricted_fields"] = {
        "available": False,
        "error": "Not requested: auditDetails/contentOwnerDetails require authorization/owner access.",
        "fields": ["auditDetails", "contentOwnerDetails"],
    }
    return {"available": True, "value": channel, "latency_ms": result["latency_ms"], "error": None}


def fetch_playlist_items(playlist_id: str, max_items: int) -> dict[str, Any]:
    if max_items <= 0:
        return {
            "available": True,
            "items": [],
            "pages": 0,
            "truncated": False,
            "errors": [],
            "error": None,
        }
    return list_all_pages(
        "playlistItems", {"part": PLAYLIST_ITEM_PARTS, "playlistId": playlist_id}, max_items
    )


def fetch_videos(video_ids: list[str]) -> dict[str, Any]:
    videos: list[dict[str, Any]] = []
    errors: list[Any] = []
    batches = 0
    unique_ids = list(dict.fromkeys(v for v in video_ids if v))
    for start in range(0, len(unique_ids), 50):
        batch = unique_ids[start : start + 50]
        result = api_get("videos", {"part": VIDEO_PARTS, "id": ",".join(batch)})
        batches += 1
        if result["available"]:
            videos.extend(result["value"].get("items", []))
        else:
            errors.append(result)
    return {
        "available": not errors,
        "items": videos,
        "batches": batches,
        "restricted_parts": {
            "available": False,
            "fields": ["fileDetails", "processingDetails", "suggestions"],
            "reason": "These restricted video parts require owner authorization and are not collected by the public collector.",
        },
        "errors": errors,
    }


def fetch_comments(video_id: str, max_threads: int) -> dict[str, Any]:
    if max_threads <= 0:
        return {"enabled": False, "available": None, "items": [], "error": None}
    result = list_all_pages(
        "commentThreads",
        {"part": COMMENT_THREAD_PARTS, "videoId": video_id, "textFormat": "plainText"},
        max_threads,
    )
    return {
        "enabled": True,
        "available": result["available"],
        "items": result["items"],
        "error": result["error"],
        "pages": result["pages"],
        "truncated": result["truncated"],
    }


def fetch_playlists(channel_id: str) -> dict[str, Any]:
    if MAX_PLAYLISTS <= 0:
        return {"available": True, "items": [], "error": None, "latency_ms": 0}
    result = list_all_pages(
        "playlists", {"part": PLAYLIST_PARTS, "channelId": channel_id}, MAX_PLAYLISTS
    )
    return {
        "available": result["available"],
        "items": result["items"],
        "error": result["error"],
        "latency_ms": None,
        "pages": result["pages"],
        "truncated": result["truncated"],
    }


def derive_video(video: dict[str, Any]) -> dict[str, Any]:
    snippet = video.get("snippet") or {}
    content = video.get("contentDetails") or {}
    stats = video.get("statistics") or {}
    views, likes, comments = (
        safe_int(stats.get("viewCount")),
        safe_int(stats.get("likeCount")),
        safe_int(stats.get("commentCount")),
    )
    duration = parse_duration_seconds(content.get("duration"))
    tags = snippet.get("tags") or []
    hashtags = extract_hashtags(
        (snippet.get("title") or "") + " " + (snippet.get("description") or "")
    )
    topics = (video.get("topicDetails") or {}).get("topicCategories", [])
    return {
        "id": video.get("id"),
        "title": snippet.get("title"),
        "description": snippet.get("description"),
        "published_at": snippet.get("publishedAt"),
        "channel_id": snippet.get("channelId"),
        "channel_title": snippet.get("channelTitle"),
        "category_id": snippet.get("categoryId"),
        "tags": tags,
        "hashtags": hashtags,
        "topic_categories": [map_topic_url(x) for x in topics],
        "default_language": snippet.get("defaultLanguage"),
        "default_audio_language": snippet.get("defaultAudioLanguage"),
        "duration_iso8601": content.get("duration"),
        "duration_seconds": duration,
        "definition": content.get("definition"),
        "caption_available": content.get("caption"),
        "has_paid_product_placement": (video.get("paidProductPlacementDetails") or {}).get(
            "hasPaidProductPlacement"
        ),
        "licensed_content": content.get("licensedContent"),
        "projection": content.get("projection"),
        "statistics": stats,
        "status": video.get("status", {}),
        "recording_details": video.get("recordingDetails", {}),
        "live_streaming_details": video.get("liveStreamingDetails", {}),
        "localizations": video.get("localizations", {}),
        "player": video.get("player", {}),
        "raw": video,
        "derived": {
            "short_form_heuristic": 0 < duration <= 180,
            "long_form_heuristic": duration > 180,
            "engagement_rate_by_views": safe_ratio(likes + comments, views),
            "views_to_likes_ratio": safe_ratio(views, likes),
            "views_to_comments_ratio": safe_ratio(views, comments),
        },
    }


def derive_creator_metrics(channel: dict[str, Any], videos: list[dict[str, Any]]) -> dict[str, Any]:
    stats = channel.get("statistics") or {}
    views = [safe_int(v.get("statistics", {}).get("viewCount")) for v in videos]
    likes = [safe_int(v.get("statistics", {}).get("likeCount")) for v in videos]
    comments = [safe_int(v.get("statistics", {}).get("commentCount")) for v in videos]
    durations = [
        parse_duration_seconds((v.get("contentDetails") or {}).get("duration")) for v in videos
    ]
    now = datetime.now(UTC)
    last_30 = last_90 = 0
    hashtag_counter: Counter[str] = Counter()
    tag_counter: Counter[str] = Counter()
    topic_counter: Counter[str] = Counter()
    normalized = [derive_video(v) for v in videos]
    for raw, norm in zip(videos, normalized, strict=True):
        published = raw.get("snippet", {}).get("publishedAt")
        try:
            dt = datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None
        except ValueError:
            dt = None
        if dt:
            age = (now - dt.astimezone(UTC)).total_seconds() / 86400
            last_30 += age <= 30
            last_90 += age <= 90
        hashtag_counter.update(norm["hashtags"])
        tag_counter.update(t.lower() for t in norm["tags"] if isinstance(t, str))
        topic_counter.update((raw.get("topicDetails") or {}).get("topicCategories", []))
    short_count = sum(x["derived"]["short_form_heuristic"] for x in normalized)
    long_count = sum(x["derived"]["long_form_heuristic"] for x in normalized)
    avg_views, avg_likes, avg_comments = mean(views), mean(likes), mean(comments)
    return {
        "subscriber_count": safe_int(stats.get("subscriberCount")),
        "video_count_collected": len(videos),
        "average_views": avg_views,
        "median_views": median(views),
        "average_likes": avg_likes,
        "median_likes": median(likes),
        "average_comments": avg_comments,
        "median_comments": median(comments),
        "average_duration_seconds": mean(durations),
        "median_duration_seconds": median(durations),
        "engagement_rate_by_views": safe_ratio(avg_likes + avg_comments, avg_views),
        "views_to_subscriber_ratio": safe_ratio(avg_views, safe_int(stats.get("subscriberCount"))),
        "videos_last_30_days": last_30,
        "videos_last_90_days": last_90,
        "upload_frequency_per_30_days": last_30,
        "upload_frequency_per_90_days": last_90,
        "short_form_heuristic_ratio": safe_ratio(short_count, len(videos)),
        "long_form_heuristic_ratio": safe_ratio(long_count, len(videos)),
        "top_hashtags": [{"hashtag": x, "count": n} for x, n in hashtag_counter.most_common(20)],
        "top_tags": [{"tag": x, "count": n} for x, n in tag_counter.most_common(20)],
        "top_topic_categories": [
            {"topic": x, "count": n} for x, n in topic_counter.most_common(20)
        ],
    }


def collect_creator(candidate: dict[str, Any], index: int) -> dict[str, Any] | None:
    channel_id = candidate["channel_id"]
    channel_result = fetch_channel(channel_id)
    if not channel_result or not channel_result.get("available"):
        print(f"  Skipping {channel_id}: channel fetch failed/not found")
        return None
    channel = channel_result["value"]
    content = channel.get("contentDetails") or {}
    uploads_playlist_id = (content.get("relatedPlaylists") or {}).get("uploads")
    max_videos = MAX_VIDEOS
    started = time.perf_counter()
    playlist_items = (
        fetch_playlist_items(uploads_playlist_id, max_videos)
        if uploads_playlist_id
        else {
            "available": False,
            "items": [],
            "pages": 0,
            "truncated": False,
            "error": "Uploads playlist ID unavailable.",
            "errors": [],
        }
    )
    playlist_items["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    video_ids = [
        x.get("contentDetails", {}).get("videoId")
        for x in playlist_items.get("items", [])
        if x.get("contentDetails", {}).get("videoId")
    ]
    started = time.perf_counter()
    video_collection = fetch_videos(video_ids)
    video_collection["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    raw_videos = video_collection.get("items", [])
    normalized_videos = [derive_video(v) for v in raw_videos]

    comments: dict[str, Any] = {}
    if MAX_COMMENT_THREADS > 0:
        for vid in video_ids:
            comments[vid] = fetch_comments(vid, MAX_COMMENT_THREADS)

    playlists = fetch_playlists(channel_id)
    channel_snippet = channel.get("snippet") or {}
    topic_urls = (channel.get("topicDetails") or {}).get("topicCategories", [])
    category = candidate["discovery_category"]
    language = candidate["discovery_language"]
    derived = derive_creator_metrics(channel, raw_videos)
    timestamp = utc_now()

    # Public API only: no OAuth, no Analytics, no transcript downloads.
    # Caption availability is recorded, but transcript text is not generally downloadable
    # through the public Data API without suitable authorization.
    return {
        "metadata": {
            "provider": "youtube",
            "channel_id": channel_id,
            "handle": channel_snippet.get("customUrl"),
            "source": "BrandBridge AI public YouTube Data API v3 collector",
            "schema_version": "2.1-public",
            "collected_at": timestamp,
            "creator_index": index,
            "target_creators": TARGET_CREATORS,
            "brandbridge_category": category,
            "discovery_language": language,
            "discovery_query": candidate.get("discovery_query"),
            "discovery_queries": candidate.get("discovery_queries", []),
        },
        "authorization": {
            "login_type": "api_key_public_data_only",
            "oauth_used": False,
            "analytics_enabled": False,
            "transcripts_enabled": False,
        },
        "discovery": candidate,
        "authorized_channel": {
            "channel_id": channel_id,
            "title": channel_snippet.get("title"),
            "description": channel_snippet.get("description"),
            "custom_url": channel_snippet.get("customUrl"),
            "published_at": channel_snippet.get("publishedAt"),
            "country": channel_snippet.get("country"),
            "default_language": channel_snippet.get("defaultLanguage"),
            "localized": channel_snippet.get("localized"),
            "statistics": channel.get("statistics", {}),
            "content_details": channel.get("contentDetails", {}),
            "status": channel.get("status", {}),
            "branding": channel.get("brandingSettings", {}),
            "topic_details": channel.get("topicDetails", {}),
            "topic_categories": [map_topic_url(x) for x in topic_urls],
            "localizations": channel.get("localizations", {}),
        },
        "youtube_data_api_v3": {
            "status": "success",
            "channel": channel,
            "uploads_playlist_id": uploads_playlist_id,
            "playlist_items": playlist_items,
            "videos": raw_videos,
            "video_collection": video_collection,
            "comments": comments,
            "playlists": playlists,
            "collection_config": {
                "max_videos": MAX_VIDEOS,
                "max_comment_threads_per_video": MAX_COMMENT_THREADS,
                "max_playlists": MAX_PLAYLISTS,
            },
            "collection_timestamp": timestamp,
            "channel_latency_ms": channel_result.get("latency_ms"),
            "playlist_items_latency_ms": playlist_items.get("latency_ms"),
            "videos_latency_ms": video_collection.get("latency_ms"),
        },
        "youtube_analytics_api": {
            "status": "not_requested",
            "reason": "YouTube Analytics API requires OAuth authorization by the channel owner.",
        },
        "youtube_transcripts": {
            "status": "not_requested",
            "reason": "Transcript text is not available through the public Data API v3 collector.",
            "videos": [],
        },
        "normalized": {
            "schema": {"name": "brandbridge.youtube.normalized", "version": "2.1-public"},
            "provider": "youtube",
            "api_version": "v3",
            "authentication": {
                "login_type": "api_key_public_data_only",
                "analytics_enabled": False,
            },
            "channel": {
                "id": channel_id,
                "title": channel_snippet.get("title"),
                "description": channel_snippet.get("description"),
                "custom_url": channel_snippet.get("customUrl"),
                "published_at": channel_snippet.get("publishedAt"),
                "country": channel_snippet.get("country"),
                "default_language": channel_snippet.get("defaultLanguage"),
                "statistics": channel.get("statistics", {}),
                "content_details": channel.get("contentDetails", {}),
                "status": channel.get("status", {}),
                "branding": channel.get("brandingSettings", {}),
                "topic_details": channel.get("topicDetails", {}),
                "topic_categories": [map_topic_url(x) for x in topic_urls],
                "localizations": channel.get("localizations", {}),
            },
            "videos": normalized_videos,
            "channel_analytics": None,
            "daily_analytics": None,
            "country_analytics": None,
            "demographics": None,
            "audience_summary": None,
            "derived_creator_metrics": derived,
            "provenance": {
                "channel_metadata": "PUBLIC_DATA_API_V3",
                "video_metadata": "PUBLIC_DATA_API_V3",
                "video_statistics": "PUBLIC_DATA_API_V3",
                "analytics": "NOT_AVAILABLE_WITHOUT_OAUTH",
                "derived_metrics": "AI_DERIVED",
                "hashtags": "AI_DERIVED",
            },
            "diagnostics": {
                "restricted_channel_fields": channel.get("_brandbridge_restricted_fields"),
                "video_collection": video_collection,
                "collection_timestamp": timestamp,
            },
        },
    }


def main() -> int:
    global API_KEY
    if not API_KEY:
        API_KEY = input("Enter YouTube Data API v3 API key (not OAuth token): ").strip()
    if not API_KEY:
        print("ERROR: YOUTUBE_API_KEY is required.")
        return 2
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("\nBrandBridge AI — YouTube public all-fields collector")
    print(f"Output directory: {OUTPUT_DIR}")
    print(
        f"Target creators: {TARGET_CREATORS}; max videos/creator: {MAX_VIDEOS}; comments/video: {MAX_COMMENT_THREADS}"
    )
    print("OAuth: OFF | YouTube Analytics: OFF | Subscriber/popularity filters: NONE")

    candidates = search_candidates()
    if len(candidates) < TARGET_CREATORS:
        print(
            f"WARNING: only {len(candidates)} unique candidates discovered. The script will collect all available candidates; broaden queries or rerun to approach {TARGET_CREATORS}."
        )
    selected = select_candidates_balanced(candidates, TARGET_CREATORS)
    saved = 0
    failures: list[dict[str, str]] = []
    for index, candidate in enumerate(selected, 1):
        channel_id = candidate["channel_id"]
        path = OUTPUT_DIR / f"{channel_id}.json"
        if path.exists():
            print(f"[{index}/{len(selected)}] Existing JSON; skipping {channel_id}")
            saved += 1
            continue
        print(
            f"[{index}/{len(selected)}] Collecting {channel_id} | {candidate['discovery_category']} | {candidate['discovery_language']}"
        )
        try:
            payload = collect_creator(candidate, index)
            if payload is None:
                failures.append(
                    {
                        "channel_id": channel_id,
                        "reason": "channel fetch failed or channel unavailable",
                    }
                )
                continue
            temp_path = path.with_suffix(".json.tmp")
            temp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            temp_path.replace(path)
            saved += 1
        except KeyboardInterrupt:
            print("Interrupted. Saved files remain on disk; rerun to resume.")
            break
        except Exception as exc:
            failures.append({"channel_id": channel_id, "reason": str(exc)})
            print(f"  ERROR: {exc}")

    manifest = {
        "collector": "BrandBridge AI YouTube Data API v3 public collector",
        "collected_at": utc_now(),
        "target_creators": TARGET_CREATORS,
        "candidate_count": len(candidates),
        "selected_count": len(selected),
        "saved_or_existing_count": saved,
        "failure_count": len(failures),
        "categories": list(CATEGORY_QUERIES.keys()),
        "languages": ["English", "Hindi"],
        "selection_policy": "randomized candidate order; no popularity/subscriber/view/engagement selection criteria",
        "output_directory": str(OUTPUT_DIR),
        "failures": failures,
        "limitations": [
            "Analytics API fields require OAuth and are not available for arbitrary creators.",
            "Restricted owner-only Data API parts and transcript text are not collected.",
            "YouTube search results are ranked; candidates are shuffled after discovery.",
            "API quota may prevent completing all creators in one run.",
        ],
    }
    (OUTPUT_DIR / "_collection_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nCollection run complete.")
    print(f"Creator JSONs saved/existing: {saved}")
    print(f"Failures: {len(failures)}")
    print(f"Manifest: {OUTPUT_DIR / '_collection_manifest.json'}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
