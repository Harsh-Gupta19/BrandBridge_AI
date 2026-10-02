from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlencode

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


def normalize_handle(handle: str) -> str:
    """Normalize an Instagram handle."""
    value = handle.strip()
    if value.startswith("@"):
        value = value[1:]
    return value


def instagram_authorization_url(handle: str | None = None) -> str:
    """Build the Instagram Business Login authorization URL."""
    if not INSTAGRAM_APP_ID:
        raise RuntimeError("INSTAGRAM_APP_ID is not configured")

    if not INSTAGRAM_OAUTH_REDIRECT_URI:
        raise RuntimeError("INSTAGRAM_OAUTH_REDIRECT_URI is not configured")

    clean_redirect_uri = INSTAGRAM_OAUTH_REDIRECT_URI.strip()

    # If scopes in config are just basic, use the full set enabled on your app
    scopes = INSTAGRAM_OAUTH_SCOPES
    if len(scopes) == 1 and scopes[0] == "instagram_business_basic":
        scopes = [
            "instagram_business_basic",
            "instagram_business_manage_messages",
            "instagram_business_manage_comments",
            "instagram_business_content_publish",
            "instagram_business_manage_insights",
        ]

    params = {
        "force_reauth": "true",
        "client_id": str(INSTAGRAM_APP_ID).strip(),
        "redirect_uri": clean_redirect_uri,
        "response_type": "code",
        "scope": ",".join(scopes),
    }

    if handle:
        normalized_handle = normalize_handle(handle)
        params["state"] = create_state("instagram", handle=normalized_handle)

    authorization_url = f"{INSTAGRAM_AUTHORIZE_URL}?{urlencode(params)}"

    print("========== INSTAGRAM AUTH URL DEBUG ==========")
    print("APP_ID:", repr(INSTAGRAM_APP_ID))
    print("REDIRECT_URI:", repr(clean_redirect_uri))
    print("AUTHORIZATION_URL:", authorization_url)
    print("===============================================")

    return authorization_url


def exchange_code_for_token(code: str) -> dict:
    """Exchange Instagram authorization code for an access token."""
    if not INSTAGRAM_APP_ID:
        raise RuntimeError("INSTAGRAM_APP_ID is not configured")

    if not INSTAGRAM_APP_SECRET:
        raise RuntimeError("INSTAGRAM_APP_SECRET is not configured")

    if not INSTAGRAM_OAUTH_REDIRECT_URI:
        raise RuntimeError("INSTAGRAM_OAUTH_REDIRECT_URI is not configured")

    clean_code = code.split("#_")[0].strip()
    clean_redirect_uri = INSTAGRAM_OAUTH_REDIRECT_URI.strip()

    print("========== INSTAGRAM TOKEN EXCHANGE ==========")
    print("APP_ID:", repr(INSTAGRAM_APP_ID))
    print("REDIRECT_URI:", repr(clean_redirect_uri))
    print("CLEANED_CODE_PREFIX:", clean_code[:12] + "...")
    print("===============================================")

    # For Instagram Business Login, use graph.instagram.com
    response = requests.post(
        "https://api.instagram.com/oauth/access_token",
        ##headers={
           ## "Content-Type": "application/x-www-form-urlencoded",
        ##},
        data={
            "client_id": str(INSTAGRAM_APP_ID).strip(),
            "client_secret": str(INSTAGRAM_APP_SECRET).strip(),
            "grant_type": "authorization_code",
            "redirect_uri": clean_redirect_uri,
            "code": clean_code,
        },
        timeout=30,
    )

    print("TOKEN EXCHANGE STATUS:", response.status_code)

    if not response.ok:
        print("TOKEN EXCHANGE RESPONSE:", response.text)
        raise RuntimeError(
            f"Instagram token exchange failed: status={response.status_code}, response={response.text}"
        )

    return response.json()


def exchange_for_long_lived_token(short_token: str) -> dict:
    """Exchange a short-lived token for a long-lived token."""
    if not INSTAGRAM_APP_SECRET:
        return {
            "status": "error",
            "error": "INSTAGRAM_APP_SECRET is not configured",
        }

    url = f"{INSTAGRAM_GRAPH_BASE}/access_token"

    response = requests.get(
        url,
        params={
            "grant_type": "ig_exchange_token",
            "client_secret": str(INSTAGRAM_APP_SECRET).strip(),
            "access_token": short_token.strip(),
        },
        timeout=30,
    )

    if not response.ok:
        return {
            "status": "error",
            "status_code": response.status_code,
            "error": response.text,
        }

    return response.json()


def get_profile(access_token: str) -> dict:
    """Retrieve the authorized Instagram Professional account."""
    fields = ",".join(
        [
            "id",
            "username",
            "name",
            "account_type",
            "profile_picture_url",
            "followers_count",
            "follows_count",
            "media_count",
        ]
    )

    url = f"{INSTAGRAM_GRAPH_BASE}/me"

    response = requests.get(
        url,
        params={
            "fields": fields,
            "access_token": access_token.strip(),
        },
        timeout=30,
    )

    response.raise_for_status()
    return response.json()


def get_media(access_token: str, limit: int = 100) -> dict:
    """Retrieve media belonging to the authorized account."""
    fields = ",".join(
        [
            "id",
            "caption",
            "media_type",
            "media_product_type",
            "timestamp",
            "permalink",
            "thumbnail_url",
            "media_url",
        ]
    )

    url = f"{INSTAGRAM_GRAPH_BASE}/me/media"

    response = requests.get(
        url,
        params={
            "fields": fields,
            "limit": limit,
            "access_token": access_token.strip(),
        },
        timeout=30,
    )

    response.raise_for_status()
    return response.json()


def collect_instagram_data(access_token: str, *, submitted_handle: str | None) -> dict:
    """Collect Instagram profile and media data."""
    profile = get_profile(access_token)

    media_result = {
        "data": [],
        "paging": None,
        "error": None,
    }

    try:
        media_result = get_media(access_token)
    except Exception as exc:
        media_result["error"] = str(exc)

    normalized_submitted_handle = None
    if submitted_handle:
        normalized_submitted_handle = normalize_handle(submitted_handle)

    profile_username = profile.get("username")
    handle_match = None
    if normalized_submitted_handle and profile_username:
        handle_match = (
            normalized_submitted_handle.lower() == str(profile_username).lower()
        )

    return {
        "profile": profile,
        "media": media_result,
        "submitted_handle": submitted_handle,
        "handle_match": handle_match,
        "collection_note": "BrandBridge Instagram collection POC",
    }


def save_instagram_combined(
    instagram_user_id: str,
    *,
    handle: str | None,
    token_exchange: dict,
    long_lived_exchange: dict,
    data: dict,
) -> Path:
    """Save the combined Instagram collection to JSON."""
    output_path = INSTAGRAM_RAW_DIR / f"{instagram_user_id}.json"

    payload = {
        "metadata": {
            "provider": "instagram",
            "instagram_user_id": instagram_user_id,
            "handle": handle,
            "source": "BrandBridge AI social OAuth POC",
        },
        "authorization": {
            "short_lived_token_received": bool(token_exchange.get("access_token")),
            "long_lived_exchange": {
                key: value
                for key, value in long_lived_exchange.items()
                if key != "access_token"
            },
        },
        "instagram_api": data,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    return output_path