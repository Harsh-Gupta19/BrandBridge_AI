from __future__ import annotations

import html
import json
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse

from app.integrations.social_oauth.bluesky import lookup_bluesky
from app.integrations.social_oauth.config import STATE_TTL_SECONDS
from app.integrations.social_oauth.instagram import (
    collect_instagram_data,
    exchange_code_for_token,
    exchange_for_long_lived_token,
    instagram_authorization_url,
    save_instagram_combined,
)
from app.integrations.social_oauth.state import consume_state
from app.integrations.social_oauth.youtube import (
    collect_youtube_analytics,
    collect_youtube_data,
    save_youtube_combined,
    verify_authorized_channel,
    youtube_authorization_url,
    youtube_credentials_from_callback,
    youtube_public_lookup,
)

router = APIRouter()


@router.get("/social/ui", response_class=HTMLResponse)
def social_connect_ui():
    ui_path = (
        Path(__file__).resolve().parents[5]
        / "frontend"
        / "social_connect.html"
    )
    if not ui_path.exists():
        raise HTTPException(status_code=404, detail="POC UI not found")
    return HTMLResponse(ui_path.read_text(encoding="utf-8"))


@router.get("/social/public-lookup")
def public_lookup(
    youtube_handle: str | None = Query(default=None),
    instagram_handle: str | None = Query(default=None),
    bluesky_handle: str | None = Query(default=None),
):
    result: dict = {
        "youtube": None,
        "instagram": {
            "submitted_handle": instagram_handle,
            "note": "Instagram handle is verified after OAuth.",
        },
        "bluesky": None,
    }

    if youtube_handle:
        try:
            result["youtube"] = youtube_public_lookup(youtube_handle)
        except Exception as exc:
            result["youtube"] = {"error": str(exc)}

    if bluesky_handle:
        try:
            result["bluesky"] = lookup_bluesky(bluesky_handle)
        except Exception as exc:
            result["bluesky"] = {"error": str(exc)}

    return result


@router.get("/youtube/public-lookup")
def youtube_lookup(q: str):
    try:
        return youtube_public_lookup(q)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/youtube/connect")
def youtube_connect(handle: str, channel_id: str):
    try:
        url = youtube_authorization_url(
            handle=handle,
            channel_id=channel_id,
        )
        return {
            "provider": "youtube",
            "authorization_url": url,
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/youtube/callback")
def youtube_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        return HTMLResponse(
            f"<h2>YouTube authorization was not completed</h2>"
            f"<p>{html.escape(error)}</p>",
            status_code=400,
        )

    if not code or not state:
        raise HTTPException(
            status_code=400,
            detail="Missing OAuth code or state.",
        )

    state_data = consume_state(state, STATE_TTL_SECONDS)
    if state_data is None or state_data.provider != "youtube":
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired OAuth state.",
        )

    try:
        credentials = youtube_credentials_from_callback(
            code=code,
            state=state,
        )
        authorized = verify_authorized_channel(credentials)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    expected_channel_id = state_data.channel_id
    actual_channel_id = authorized.get("channel_id")

    if expected_channel_id and actual_channel_id != expected_channel_id:
        raise HTTPException(
            status_code=400,
            detail="Authorized YouTube channel does not match selected channel.",
        )

    try:
        data_api = collect_youtube_data(credentials, actual_channel_id)
        analytics = collect_youtube_analytics(credentials)
        output_path = save_youtube_combined(
            actual_channel_id,
            handle=state_data.handle,
            authorized_channel=authorized,
            data_api=data_api,
            analytics=analytics,
            credentials=credentials,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return HTMLResponse(
        f"""
        <html>
          <body style="font-family:Arial;padding:40px">
            <h2>✓ YouTube connected</h2>
            <p>Channel: {html.escape(authorized.get("title") or "")}</p>
            <p>Channel ID: {html.escape(actual_channel_id or "")}</p>
            <p>Combined JSON saved to:</p>
            <code>{html.escape(str(output_path))}</code>
            <p>You can close this window and return to BrandBridge.</p>
          </body>
        </html>
        """
    )


@router.get("/instagram/public-lookup")
def instagram_public_lookup(handle: str):
    return {
        "provider": "instagram",
        "submitted_handle": handle,
        "status": "not_available",
        "message": (
            "Arbitrary public Instagram profile lookup is not available "
            "through current Instagram Login. Use Connect with Meta."
        ),
    }


@router.get("/instagram/connect")
def instagram_connect(handle: str = "creator"):
    try:
        return {
            "provider": "instagram",
            "authorization_url": instagram_authorization_url(handle),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/instagram/callback")
def instagram_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_reason: str | None = None,
    error_description: str | None = None,
):
    if error or error_description:
        err_msg = error_description or error or error_reason or "Unknown error"
        return HTMLResponse(
            f"<h2>Instagram authorization was not completed</h2>"
            f"<p>{html.escape(err_msg)}</p>",
            status_code=400,
        )

    if not code:
        raise HTTPException(
            status_code=400,
            detail="Missing OAuth code from Instagram.",
        )

    # Sanitize inputs
    clean_code = code.split("#_")[0].strip()

    # State is optional so that testing with Meta's raw Embed URL works seamlessly
    submitted_handle = None
    if state:
        clean_state = state.split("#_")[0].strip()
        state_data = consume_state(clean_state, STATE_TTL_SECONDS)
        if state_data and state_data.provider == "instagram":
            submitted_handle = state_data.handle

    try:
        token_exchange = exchange_code_for_token(clean_code)
        short_token = token_exchange["access_token"]

        long_lived = exchange_for_long_lived_token(short_token)
        effective_token = long_lived.get("access_token") or short_token

        data = collect_instagram_data(
            effective_token,
            submitted_handle=submitted_handle,
        )

        profile = data.get("profile") or {}
        instagram_user_id = str(profile.get("id") or token_exchange.get("user_id"))

        output_path = save_instagram_combined(
            instagram_user_id,
            handle=submitted_handle,
            token_exchange=token_exchange,
            long_lived_exchange=long_lived,
            data=data,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return HTMLResponse(
        f"""
        <html>
          <body style="font-family:Arial;padding:40px">
            <h2>✓ Instagram connected</h2>
            <p>Username: {html.escape(profile.get("username") or "Authorized User")}</p>
            <p>Instagram ID: {html.escape(instagram_user_id)}</p>
            <p>Combined JSON saved to:</p>
            <code>{html.escape(str(output_path))}</code>
            <p>You can close this window and return to BrandBridge.</p>
          </body>
        </html>
        """
    )


@router.get("/bluesky/connect")
def bluesky_connect(handle: str):
    """
    Resolve the Bluesky profile using the public API,
    save the collected profile JSON, and return the
    canonical public profile URL.
    """
    try:
        data = lookup_bluesky(handle)

        return {
            "provider": "bluesky",
            "handle": data.get("handle"),
            "did": data.get("did"),
            "profile_url": data.get("profile_url"),
            "authentication_required": False,
            "data_provenance": "PUBLIC_OBSERVABLE",
            "saved_json": data.get("saved_json"),
            "profile": data,
            "note": "Public Bluesky profile collected and saved.",
        }

    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc