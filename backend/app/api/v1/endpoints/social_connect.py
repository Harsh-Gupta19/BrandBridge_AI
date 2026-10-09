from __future__ import annotations

import html
import json
from dataclasses import asdict
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError

from app.adapters.bluesky.social_data_adapter import persist_bluesky_combined
from app.adapters.youtube.social_data_adapter import persist_youtube_combined
from app.api.deps import DbSession
from app.integrations.social_oauth.bluesky import lookup_bluesky
from app.integrations.social_oauth.config import STATE_TTL_SECONDS, YOUTUBE_RAW_DIR
from app.integrations.social_oauth.instagram import (
    collect_instagram_data,
    exchange_code_for_token,
    exchange_for_long_lived_token,
    instagram_authorization_url,
    save_instagram_combined,
)
from app.integrations.social_oauth.state import consume_state
from app.integrations.social_oauth.youtube import (
    collect_youtube_analytics_for_videos,
    collect_youtube_data,
    save_youtube_combined,
    verify_authorized_channel,
    youtube_authorization_url,
    youtube_credentials_from_callback,
    youtube_public_lookup,
)
from app.models.creator_profile import CreatorProfile
from app.schemas.bluesky_import import BlueskyConnectRequest, BlueskyConnectResponse

router = APIRouter()
OptionalCreatorId = Annotated[UUID | None, Query()]


@router.get("/social/ui", response_class=HTMLResponse)
def social_connect_ui():
    ui_path = Path(__file__).resolve().parents[5] / "frontend" / "social_connect.html"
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
def youtube_connect(
    handle: str,
    channel_id: str,
    creator_id: OptionalCreatorId = None,
):
    try:
        url = youtube_authorization_url(
            handle=handle,
            channel_id=channel_id,
            creator_id=creator_id,
        )
        return {
            "provider": "youtube",
            "authorization_url": url,
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/youtube/callback")
def youtube_callback(
    db: DbSession,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        return HTMLResponse(
            f"<h2>YouTube authorization was not completed</h2><p>{html.escape(error)}</p>",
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
            detail=(
                f"Selected YouTube channel: {expected_channel_id}. "
                f"Google authorized channel: {authorized.get('title') or 'Unknown'} "
                f"({actual_channel_id}). Sign in with the Google account or Brand Account "
                "that owns the selected channel, or enter the authorized channel's exact "
                "@handle and start a new connection."
            ),
        )

    try:
        data_api = collect_youtube_data(credentials, actual_channel_id)
        analytics = collect_youtube_analytics_for_videos(
            credentials, [video["id"] for video in data_api.get("videos", []) if video.get("id")]
        )
        output_path = save_youtube_combined(
            actual_channel_id,
            handle=state_data.handle,
            authorized_channel=authorized,
            data_api=data_api,
            analytics=analytics,
            credentials=credentials,
        )
        import_result = None
        if state_data.creator_id:
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            import_result = persist_youtube_combined(
                db,
                creator_id=state_data.creator_id,
                payload=payload,
                verified_by_oauth=True,
                token_expires_at=credentials.expiry,
            )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    import_html = ""
    if import_result:
        import_html = (
            '<div role="status" aria-live="polite" '
            'style="margin:24px 0;padding:16px;border:1px solid #a7d9bb;'
            'border-radius:6px;background:#edf8f1;color:#185b35;max-width:560px;'
            'overflow-wrap:anywhere">'
            '<strong>Saved to database successfully.</strong>'
            f'<p style="margin:8px 0 0">'
            f'{html.escape(authorized.get("title") or "YouTube")} is connected. '
            f'{import_result.content_items_upserted} video records saved.</p>'
            '</div>'
            '<details><summary>Import details</summary>'
            f"<ul>"
            f"<li>Social account: {html.escape(str(import_result.social_account_id))}</li>"
            f"<li>Metric snapshot: {html.escape(str(import_result.snapshot_id))}</li>"
            f"<li>Content items: {import_result.content_items_upserted}</li>"
            f"</ul></details>"
        )

    return HTMLResponse(
        f"""
        <html>
          <body style="font-family:Arial;padding:40px">
            <h2>✓ YouTube connected</h2>
            <p>Channel: {html.escape(authorized.get("title") or "")}</p>
            <p>Channel ID: {html.escape(actual_channel_id or "")}</p>
            <p>Combined JSON saved to:</p>
            <code>{html.escape(str(output_path))}</code>
            {import_html}
            <p>You can close this window and return to BrandBridge.</p>
          </body>
        </html>
        """
    )


@router.post("/youtube/import/{channel_id}")
def import_saved_youtube_json(
    channel_id: str,
    creator_id: UUID,
    db: DbSession,
):
    input_path = YOUTUBE_RAW_DIR / f"{channel_id}.json"
    if not input_path.exists():
        raise HTTPException(status_code=404, detail=f"YouTube JSON not found: {input_path}")
    try:
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        result = persist_youtube_combined(db, creator_id=creator_id, payload=payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": "imported",
        "channel_id": channel_id,
        "creator_id": str(creator_id),
        "social_account_id": str(result.social_account_id),
        "snapshot_id": str(result.snapshot_id),
        "content_items_upserted": result.content_items_upserted,
        "sync_log_id": str(result.sync_log_id),
    }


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
            f"<h2>Instagram authorization was not completed</h2><p>{html.escape(err_msg)}</p>",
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


@router.get("/bluesky/lookup")
@router.get("/bluesky/connect")
def bluesky_connect(handle: str):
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
            "derived_creator_metrics": data.get("derived_creator_metrics"),
            "note": "Public Bluesky profile and creator data collected and saved.",
        }

    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.post("/bluesky/connect", response_model=BlueskyConnectResponse)
def import_bluesky_connection(request: BlueskyConnectRequest, db: DbSession):
    if db.get(CreatorProfile, request.creator_id) is None:
        raise HTTPException(status_code=404, detail="Creator profile not found.")
    data = bluesky_connect(request.handle)
    try:
        result = persist_bluesky_combined(
            db, creator_id=request.creator_id, payload=data["profile"]
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Bluesky database import failed.") from exc
    data["database_import"] = asdict(result)
    data["note"] = "Saved to database successfully."
    return data
