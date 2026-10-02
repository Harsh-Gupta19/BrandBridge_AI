from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from .config import BLUESKY_PUBLIC_API


# ============================================================
# Configuration
# ============================================================

# Project root:
# BrandBridge_AI/
#   backend/
#     app/
#       integrations/
#         social_oauth/
#
PROJECT_ROOT = Path(__file__).resolve().parents[4]

# Allow override through environment variable.
# Otherwise save to:
# data/raw/social_connections/bluesky/combined/
DEFAULT_RAW_DIR = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "social_connections"
    / "bluesky"
    / "combined"
)

BLUESKY_RAW_DIR = Path(
    os.getenv("BLUESKY_RAW_DIR", str(DEFAULT_RAW_DIR))
)

BLUESKY_PROFILE_ENDPOINT = (
    f"{BLUESKY_PUBLIC_API}/app.bsky.actor.getProfile"
)


# ============================================================
# Helpers
# ============================================================

def normalize_handle(handle: str) -> str:
    """
    Normalize a Bluesky handle supplied by the user.

    Examples:
        @alice.bsky.social
        alice.bsky.social
        https://bsky.app/profile/alice.bsky.social

    All become:
        alice.bsky.social
    """

    if not handle:
        raise ValueError("Bluesky handle is required.")

    value = handle.strip()

    # Remove @
    value = value.lstrip("@")

    # Handle a full Bluesky profile URL
    prefixes = [
        "https://bsky.app/profile/",
        "http://bsky.app/profile/",
        "https://www.bsky.app/profile/",
        "http://www.bsky.app/profile/",
    ]

    for prefix in prefixes:
        if value.startswith(prefix):
            value = value[len(prefix):]
            break

    # Remove trailing slash
    value = value.rstrip("/")

    # If URL encoding was accidentally supplied,
    # don't treat it as a different handle.
    value = value.strip()

    if not value:
        raise ValueError("Invalid Bluesky handle.")

    return value


def safe_filename(value: str) -> str:
    """
    Convert a DID or other identifier into a safe filename.
    """

    safe = "".join(
        character if character.isalnum() or character in "-_."
        else "_"
        for character in value
    )

    return safe[:200]


def utc_now() -> str:
    """
    Return current UTC timestamp in ISO-8601 format.
    """

    return datetime.now(timezone.utc).isoformat()


# ============================================================
# JSON persistence
# ============================================================

def save_bluesky_json(
    profile: dict[str, Any],
    requested_identifier: str,
) -> Path:
    """
    Save the normalized Bluesky profile to JSON.

    Filename is based on the Bluesky DID when available.
    """

    BLUESKY_RAW_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    did = profile.get("did")

    if did:
        filename_id = safe_filename(did)
    else:
        filename_id = safe_filename(
            profile.get("handle", requested_identifier)
        )

    output_path = BLUESKY_RAW_DIR / f"{filename_id}.json"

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

        "profile_url": (
            f"https://bsky.app/profile/{profile['handle']}"
            if profile.get("handle")
            else None
        ),

        "data_provenance": "PUBLIC_OBSERVABLE",
    }

    with output_path.open(
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            payload,
            file,
            indent=2,
            ensure_ascii=False,
        )

    return output_path


# ============================================================
# Bluesky Public Profile Lookup
# ============================================================

def lookup_bluesky(handle: str) -> dict[str, Any]:
    """
    Look up a public Bluesky profile.

    The user can provide:
        alice.bsky.social
        @alice.bsky.social
        https://bsky.app/profile/alice.bsky.social

    The Bluesky API resolves the identifier and returns
    the authoritative DID and handle.

    The resulting profile is automatically saved as JSON.
    """

    requested_identifier = normalize_handle(handle)

    response = requests.get(
        BLUESKY_PROFILE_ENDPOINT,
        params={
            "actor": requested_identifier,
        },
        timeout=20,
    )

    # Raise an exception for 4xx/5xx responses.
    response.raise_for_status()

    profile = response.json()

    # --------------------------------------------------------
    # Validate API response
    # --------------------------------------------------------

    if not isinstance(profile, dict):
        raise ValueError(
            "Unexpected response from Bluesky Public API."
        )

    actual_handle = profile.get("handle")
    did = profile.get("did")

    if not actual_handle:
        raise ValueError(
            "Bluesky API response does not contain a handle."
        )

    if not did:
        raise ValueError(
            "Bluesky API response does not contain a DID."
        )

    # --------------------------------------------------------
    # Build canonical profile URL
    # --------------------------------------------------------

    profile_url = (
        f"https://bsky.app/profile/{actual_handle}"
    )

    # --------------------------------------------------------
    # Save JSON
    # --------------------------------------------------------

    output_path = save_bluesky_json(
        profile=profile,
        requested_identifier=requested_identifier,
    )

    # --------------------------------------------------------
    # Return response
    #
    # Keep the original Bluesky profile fields at the top level
    # so existing callers that expect:
    #
    # result["handle"]
    # result["did"]
    # result["followersCount"]
    #
    # continue to work.
    # --------------------------------------------------------

    result = dict(profile)

    result["profile_url"] = profile_url

    result["authentication_required"] = False

    result["data_provenance"] = "PUBLIC_OBSERVABLE"

    result["saved_json"] = str(output_path)

    return result


# ============================================================
# Convenience function
# ============================================================

def collect_bluesky_data(handle: str) -> dict[str, Any]:
    """
    Alias for lookup_bluesky().

    Useful if the rest of the BrandBridge code uses
    'collect_*' naming conventions.
    """

    return lookup_bluesky(handle)