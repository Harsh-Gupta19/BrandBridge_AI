from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Dict
from urllib.parse import quote

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from .config import (
    YOUTUBE_API_KEY,
    YOUTUBE_CLIENT_SECRET_FILE,
    YOUTUBE_OAUTH_REDIRECT_URI,
    YOUTUBE_OAUTH_SCOPES,
    YOUTUBE_RAW_DIR,
)
from .state import create_state
# Temporary PKCE verifier store for the OAuth POC.
# Key = OAuth state, Value = PKCE code verifier.
# For production, move this to a persistent server-side session/Redis/DB.
PKCE_VERIFIERS: Dict[str, str] = {}

def normalize_handle(handle: str) -> str:
    value = handle.strip()
    if value.startswith("@"):
        value = value[1:]
    return value


def youtube_public_lookup(query: str) -> dict:
    if not YOUTUBE_API_KEY:
        raise RuntimeError("YOUTUBE_API_KEY is not configured")

    q = normalize_handle(query)

    params = {
        "part": "snippet",
        "q": q,
        "type": "channel",
        "maxResults": 5,
        "key": YOUTUBE_API_KEY,
    }
    response = requests.get(
        "https://www.googleapis.com/youtube/v3/search",
        params=params,
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    candidates = []
    for item in payload.get("items", []):
        channel_id = item.get("id", {}).get("channelId")
        snippet = item.get("snippet", {})
        if channel_id:
            candidates.append(
                {
                    "channel_id": channel_id,
                    "title": snippet.get("title"),
                    "description": snippet.get("description"),
                    "thumbnail_url": (
                        snippet.get("thumbnails", {})
                        .get("default", {})
                        .get("url")
                    ),
                }
            )

    return {
        "query": query,
        "candidates": candidates,
        "selected": candidates[0] if candidates else None,
    }


def build_google_flow(state: str) -> Flow:
    if not YOUTUBE_CLIENT_SECRET_FILE.exists():
        raise RuntimeError(
            f"Google client secret file not found: {YOUTUBE_CLIENT_SECRET_FILE}"
        )
    if not YOUTUBE_OAUTH_REDIRECT_URI:
        raise RuntimeError("YOUTUBE_OAUTH_REDIRECT_URI is not configured")

    flow = Flow.from_client_secrets_file(
        str(YOUTUBE_CLIENT_SECRET_FILE),
        scopes=YOUTUBE_OAUTH_SCOPES,
        state=state,
    )
    flow.redirect_uri = YOUTUBE_OAUTH_REDIRECT_URI
    return flow


def youtube_authorization_url(
    *,
    handle: str,
    channel_id: str,
) -> str:
    state = create_state(
        "youtube",
        handle=handle,
        channel_id=channel_id,
    )

    flow = build_google_flow(state)

    # google-auth-oauthlib generates the PKCE verifier when creating
    # the authorization URL. We must preserve it until the callback.
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    if not flow.code_verifier:
        raise RuntimeError("Google OAuth PKCE code verifier was not generated")

    PKCE_VERIFIERS[state] = flow.code_verifier

    return url


def youtube_credentials_from_callback(
    *,
    code: str,
    state: str,
) -> Credentials:
    code_verifier = PKCE_VERIFIERS.pop(state, None)

    if not code_verifier:
        raise RuntimeError(
            "OAuth PKCE verifier not found. "
            "Please start a new Google OAuth connection."
        )

    flow = build_google_flow(state)

    # Restore the verifier generated during /connect.
    flow.code_verifier = code_verifier

    flow.fetch_token(code=code)

    return flow.credentials


def verify_authorized_channel(credentials: Credentials) -> dict:
    youtube = build("youtube", "v3", credentials=credentials)
    response = youtube.channels().list(
        part="id,snippet,statistics,contentDetails,status,brandingSettings",
        mine=True,
    ).execute()

    items = response.get("items", [])
    if not items:
        raise RuntimeError(
            "The authorized Google account has no accessible YouTube channel."
        )

    item = items[0]
    return {
        "channel_id": item.get("id"),
        "title": item.get("snippet", {}).get("title"),
        "description": item.get("snippet", {}).get("description"),
        "statistics": item.get("statistics", {}),
        "content_details": item.get("contentDetails", {}),
        "status": item.get("status", {}),
        "branding": item.get("brandingSettings", {}),
    }


def collect_youtube_data(
    credentials: Credentials,
    channel_id: str,
) -> dict:
    youtube = build("youtube", "v3", credentials=credentials)

    channel_response = youtube.channels().list(
        part="id,snippet,statistics,contentDetails,status,brandingSettings",
        id=channel_id,
    ).execute()

    videos: list[dict] = []
    uploads_playlist_id = None

    channel_items = channel_response.get("items", [])
    if channel_items:
        uploads_playlist_id = (
            channel_items[0]
            .get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads")
        )

    if uploads_playlist_id:
        playlist_response = youtube.playlistItems().list(
            part="snippet,contentDetails,status",
            playlistId=uploads_playlist_id,
            maxResults=50,
        ).execute()

        video_ids = [
            item.get("contentDetails", {}).get("videoId")
            for item in playlist_response.get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        ]

        if video_ids:
            video_response = youtube.videos().list(
                part="snippet,contentDetails,statistics,status",
                id=",".join(video_ids),
            ).execute()
            videos = video_response.get("items", [])

    return {
        "channel": channel_response.get("items", []),
        "videos": videos,
        "collection_note": (
            "POC collector. Replace/extend with the existing "
            "youtube_data_api_all_fields.py service for the full exploration schema."
        ),
    }


def collect_youtube_analytics(credentials: Credentials) -> dict:
    analytics = build(
        "youtubeAnalytics",
        "v2",
        credentials=credentials,
    )

    end_date = date.today() - timedelta(days=2)
    start_date = end_date - timedelta(days=29)

    try:
        response = analytics.reports().query(
            ids="channel==MINE",
            startDate=start_date.isoformat(),
            endDate=end_date.isoformat(),
            metrics="views,likes,comments",
            dimensions="day",
            sort="day",
        ).execute()
        return {
            "status": "success",
            "report": response,
        }
    except Exception as exc:
        return {
            "status": "error",
            "error": str(exc),
            "report": None,
        }


def save_youtube_combined(
    channel_id: str,
    *,
    handle: str | None,
    authorized_channel: dict,
    data_api: dict,
    analytics: dict,
    credentials: Credentials,
) -> Path:
    output_path = YOUTUBE_RAW_DIR / f"{channel_id}.json"

    payload = {
        "metadata": {
            "provider": "youtube",
            "channel_id": channel_id,
            "handle": handle,
            "source": "BrandBridge AI social OAuth POC",
        },
        "authorization": {
            "scopes": list(credentials.scopes or []),
            "has_refresh_token": bool(credentials.refresh_token),
        },
        "authorized_channel": authorized_channel,
        "youtube_data_api_v3": data_api,
        "youtube_analytics_api": analytics,
    }

    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path
