
from __future__ import annotations

import html
import json
from dataclasses import asdict
from pathlib import Path
from typing import Annotated
from uuid import UUID
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError

from app.adapters.bluesky.social_data_adapter import persist_bluesky_combined
from app.adapters.youtube.social_data_adapter import persist_youtube_combined
from app.api.deps import DbSession
from app.api.v1.endpoints.integrations import handle_connection_callback
from app.integrations.social_oauth.bluesky import lookup_bluesky
from app.integrations.social_oauth.config import STATE_TTL_SECONDS, YOUTUBE_RAW_DIR

from app.integrations.social_oauth.instagram import (
    get_profile,
    exchange_code_for_token,
    exchange_for_long_lived_token,
    instagram_authorization_url,
    save_instagram_combined,
)

from app.integrations.social_oauth.state import consume_state, is_pending_state
from app.integrations.social_oauth.token_crypto import encrypt_token
from app.integrations.social_oauth.social_jobs import create_job, get_job, retry_job, run_job

from app.integrations.social_oauth.youtube import (
    collect_youtube_analytics_for_videos,
    collect_youtube_data,
    collect_youtube_transcripts,
    save_youtube_combined,
    verify_authorized_channel,
    youtube_authorization_url,
    youtube_credentials_from_callback,
    youtube_public_lookup,
)
from app.models.creator_profile import CreatorProfile
from app.models.enums import Platform
from app.schemas.bluesky_import import BlueskyConnectRequest, BlueskyConnectResponse


router = APIRouter()
OptionalCreatorId = Annotated[UUID | None, Query()]

# ============================================================
# BRAND BRIDGE SOCIAL UI URL
# ============================================================

def _social_ui_url(
    request: Request,
    **params: str,
) -> str:
    """
    Build the BrandBridge social connection page URL.

    Uses the same host that received the OAuth callback.
    This avoids requiring FRONTEND_URL in config.py.
    """

    base = str(request.base_url).rstrip("/")

    url = f"{base}/api/v1/integrations/social/ui"

    if params:
        query = "&".join(
            f"{quote(str(key))}={quote(str(value))}"
            for key, value in params.items()
            if value is not None
        )

        url = f"{url}?{query}"

    return url


# ============================================================
# SUCCESS PAGE
# ============================================================

def _success_page(
    request: Request,
    provider: str,
    job_id: str,
) -> HTMLResponse:
    """
    Display a beautiful OAuth success page for 6 seconds,
    then return to the BrandBridge social connection page.
    """

    safe_provider = html.escape(provider)

    return_url = _social_ui_url(request, provider=provider.lower(), job_id=job_id)

    # Safely encode the URL for JavaScript.
    safe_return_url = json.dumps(return_url)

    html_content = f"""
<!DOCTYPE html>
<html lang="en">
<head>

    <meta charset="UTF-8">

    <meta
        name="viewport"
        content="width=device-width, initial-scale=1.0"
    >

    <title>BrandBridge AI - Connection Successful</title>

    <style>

        * {{
            box-sizing: border-box;
        }}

        body {{
            margin: 0;
            min-height: 100vh;

            display: flex;
            align-items: center;
            justify-content: center;

            font-family:
                Inter,
                -apple-system,
                BlinkMacSystemFont,
                "Segoe UI",
                Roboto,
                Arial,
                sans-serif;

            background:
                radial-gradient(
                    circle at top left,
                    #dbeafe 0%,
                    #eff6ff 35%,
                    #f8fafc 70%,
                    #ffffff 100%
                );

            color: #0f172a;
        }}

        .container {{
            width: min(700px, 92vw);

            padding: 55px 45px;

            background: rgba(255, 255, 255, 0.96);

            border-radius: 30px;

            text-align: center;

            box-shadow:
                0 30px 80px rgba(15, 23, 42, 0.16);

            animation:
                cardEnter 0.7s ease-out;
        }}

        @keyframes cardEnter {{
            from {{
                opacity: 0;
                transform: translateY(30px) scale(0.96);
            }}

            to {{
                opacity: 1;
                transform: translateY(0) scale(1);
            }}
        }}

        .logo {{
            font-size: 24px;
            font-weight: 800;
            letter-spacing: -0.5px;

            margin-bottom: 35px;

            color: #2563eb;
        }}

        .success-icon {{
            width: 120px;
            height: 120px;

            margin: 0 auto 30px;

            border-radius: 50%;

            display: flex;
            align-items: center;
            justify-content: center;

            font-size: 62px;

            background:
                linear-gradient(
                    135deg,
                    #22c55e,
                    #16a34a
                );

            color: white;

            box-shadow:
                0 15px 35px rgba(34, 197, 94, 0.35);

            animation:
                successPop 0.8s
                cubic-bezier(0.175, 0.885, 0.32, 1.275);
        }}

        @keyframes successPop {{
            0% {{
                transform: scale(0);
                opacity: 0;
            }}

            70% {{
                transform: scale(1.12);
            }}

            100% {{
                transform: scale(1);
                opacity: 1;
            }}
        }}

        h1 {{
            margin: 0 0 18px;

            font-size: clamp(34px, 6vw, 52px);

            line-height: 1.1;

            font-weight: 800;

            letter-spacing: -1.5px;
        }}

        .provider {{
            color: #2563eb;
        }}

        .message {{
            margin: 0 auto 25px;

            max-width: 570px;

            font-size: 21px;

            line-height: 1.6;

            color: #475569;
        }}

        .secure {{
            display: inline-flex;

            align-items: center;
            gap: 8px;

            padding: 10px 18px;

            margin-bottom: 30px;

            border-radius: 999px;

            background: #ecfdf5;

            color: #15803d;

            font-size: 16px;
            font-weight: 700;
        }}

        .redirect-message {{
            font-size: 17px;

            color: #64748b;

            margin-bottom: 15px;
        }}

        .countdown {{
            font-size: 24px;

            font-weight: 800;

            color: #2563eb;
        }}

        .progress-container {{
            width: 100%;

            height: 8px;

            margin-top: 25px;

            overflow: hidden;

            border-radius: 999px;

            background: #e2e8f0;
        }}

        .progress {{
            width: 0%;

            height: 100%;

            border-radius: 999px;

            background:
                linear-gradient(
                    90deg,
                    #2563eb,
                    #7c3aed
                );

            animation:
                progress 6s linear forwards;
        }}

        @keyframes progress {{
            from {{
                width: 0%;
            }}

            to {{
                width: 100%;
            }}
        }}

        .emoji {{
            margin-top: 25px;

            font-size: 28px;

            letter-spacing: 8px;

            animation:
                floatEmoji 2s ease-in-out infinite;
        }}

        @keyframes floatEmoji {{
            0%, 100% {{
                transform: translateY(0);
            }}

            50% {{
                transform: translateY(-5px);
            }}
        }}

        @media (max-width: 600px) {{

            .container {{
                padding: 40px 25px;

                border-radius: 22px;
            }}

            .success-icon {{
                width: 95px;
                height: 95px;

                font-size: 48px;
            }}

            .message {{
                font-size: 18px;
            }}

            h1 {{
                font-size: 36px;
            }}
        }}

    </style>

</head>

<body>

    <div class="container">

        <div class="logo">
            🚀 BrandBridge AI
        </div>

        <div class="success-icon">
            ✓
        </div>

        <h1>
            Connection Successful! 🎉
        </h1>

        <p class="message">
            Your <span class="provider">{safe_provider}</span>
            account has been successfully connected to
            BrandBridge AI.
        </p>

        <div class="secure">
            🔐 Connection secured successfully
        </div>

        <div class="redirect-message">
            Returning to BrandBridge in
            <span class="countdown" id="countdown">6</span>
            seconds...
        </div>

        <div class="progress-container">
            <div class="progress"></div>
        </div>

        <div class="emoji">
            🎯 &nbsp; 📊 &nbsp; 🤖 &nbsp; 🚀
        </div>

    </div>


    <script>

        let seconds = 6;

        const countdown =
            document.getElementById("countdown");

        const timer =
            setInterval(() => {{

                seconds--;

                if (seconds >= 0) {{
                    countdown.textContent = seconds;
                }}

                if (seconds <= 0) {{
                    clearInterval(timer);

                    window.location.replace(
                        {safe_return_url}
                    );
                }}

            }}, 1000);

    </script>

</body>
</html>
"""

    return HTMLResponse(
        content=html_content,
        status_code=200,
    )


# ============================================================
# SOCIAL UI
# ============================================================

@router.get(
    "/social/ui",
    response_class=HTMLResponse,
)
def social_connect_ui():

    ui_path = (
        Path(__file__).resolve().parents[5]
        / "frontend"
        / "social_connect.html"
    )

    if not ui_path.exists():
        raise HTTPException(
            status_code=404,
            detail="POC UI not found",
        )

    return HTMLResponse(
        ui_path.read_text(
            encoding="utf-8"
        )
    )


# ============================================================
# PUBLIC LOOKUP
# ============================================================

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
            "note": (
                "Instagram handle is verified after OAuth."
            ),
        },

        "bluesky": None,
    }

    # ----------------------------
    # YouTube
    # ----------------------------

    if youtube_handle:

        try:

            result["youtube"] = youtube_public_lookup(
                youtube_handle
            )

        except Exception as exc:

            result["youtube"] = {
                "error": str(exc)
            }

    # ----------------------------
    # Bluesky
    # ----------------------------

    if bluesky_handle:

        try:

            result["bluesky"] = lookup_bluesky(
                bluesky_handle
            )

        except Exception as exc:

            result["bluesky"] = {
                "error": str(exc)
            }

    return result


# ============================================================
# YOUTUBE PUBLIC LOOKUP
# ============================================================

@router.get("/youtube/public-lookup")
def youtube_lookup(q: str):

    try:

        return youtube_public_lookup(q)

    except Exception as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ============================================================
# YOUTUBE CONNECT
# ============================================================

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

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc



# ============================================================
# YOUTUBE CALLBACK — BACKGROUND SYNC
# ============================================================

@router.get("/youtube/callback")
def youtube_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    db: DbSession = None,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    # Connections started from the creator setup screens keep their state in the database.
    if db is not None and not is_pending_state(state):
        page = handle_connection_callback(
            db, background_tasks, platform=Platform.YOUTUBE, state=state, code=code, error=error
        )
        if page is not None:
            return page

    if error:
        return RedirectResponse(
            _social_ui_url(
                request,
                provider="youtube",
                status="error",
                message=error,
            ),
            status_code=303,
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

    actual_channel_id = authorized.get("channel_id")
    expected_channel_id = state_data.channel_id

    if not actual_channel_id:
        raise HTTPException(
            status_code=400,
            detail="Google did not return a YouTube channel ID.",
        )

    if expected_channel_id and actual_channel_id != expected_channel_id:
        raise HTTPException(
            status_code=400,
            detail=(
                "The authorized YouTube channel does not match "
                "the selected channel. Please reconnect with the "
                "correct Google account."
            ),
        )

    try:
        job = create_job(
            "youtube",
            state_data.handle or authorized.get("title"),
            {
                "channel_id": actual_channel_id,
                "handle": state_data.handle,
                "authorized_channel": authorized,
                "credentials_encrypted": encrypt_token(
                    credentials.to_json()
                ),
                # Used by the background worker for database persistence.
                "creator_id": (
                    str(state_data.creator_id)
                    if state_data.creator_id
                    else None
                ),
                "token_expires_at": (
                    credentials.expiry.isoformat()
                    if credentials.expiry
                    else None
                ),
            },
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not queue YouTube processing: {exc}",
        ) from exc

    background_tasks.add_task(run_job, job["job_id"])

    return _success_page(
        request,
        provider="youtube",
        job_id=job["job_id"],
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
# ============================================================
# BACKGROUND JOB STATUS + RETRY
# ============================================================

@router.get("/social/jobs/{job_id}")
def social_job_status(job_id: str):
    try:
        return get_job(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Processing job not found.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


@router.post("/social/jobs/{job_id}/retry")
def retry_social_job(
    job_id: str,
    background_tasks: BackgroundTasks,
):
    try:
        job = retry_job(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Processing job not found.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    background_tasks.add_task(run_job, job_id)
    return job

@router.get("/instagram/public-lookup")
def instagram_public_lookup(
    handle: str,
):

    return {
        "provider": "instagram",
        "submitted_handle": handle,
        "status": "not_available",
        "message": (
            "Arbitrary public Instagram profile lookup "
            "is not available through current Instagram "
            "Login. Use Connect with Meta."
        ),
    }


# ============================================================
# INSTAGRAM CONNECT
# ============================================================

@router.get("/instagram/connect")
def instagram_connect(
    db: DbSession,
    handle: str = "creator",
    creator_id: OptionalCreatorId = None,
):

    if creator_id and db.get(CreatorProfile, creator_id) is None:
        raise HTTPException(status_code=404, detail="Creator profile not found.")

    try:

        return {
            "provider": "instagram",
            "authorization_url":
                instagram_authorization_url(handle, creator_id=creator_id),
        }

    except Exception as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ============================================================
# INSTAGRAM CALLBACK
# ============================================================

@router.get("/instagram/callback")
def instagram_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    db: DbSession = None,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_reason: str | None = None,
    error_description: str | None = None,
):
    # Connections started from the creator setup screens keep their state in the database.
    if db is not None and not is_pending_state(state):
        page = handle_connection_callback(
            db,
            background_tasks,
            platform=Platform.INSTAGRAM,
            state=state,
            code=code,
            error=error_reason or error if (error or error_description) else None,
        )
        if page is not None:
            return page

    if error or error_description:
        err_msg = error_description or error or error_reason or "Unknown error"
        return RedirectResponse(
            _social_ui_url(request, provider="instagram", status="error", message=err_msg),
            status_code=303,
        )
    if not code:
        raise HTTPException(status_code=400, detail="Missing OAuth code from Instagram.")

    clean_code = code.split("#_")[0].strip()
    if not state:
        raise HTTPException(status_code=400, detail="Missing OAuth state.")

    clean_state = state.split("#_")[0].strip()
    state_data = consume_state(clean_state, STATE_TTL_SECONDS)
    if state_data is None or state_data.provider != "instagram":
        raise HTTPException(status_code=400, detail="Invalid or expired Instagram OAuth state.")
    submitted_handle = state_data.handle

    try:
        token_exchange = exchange_code_for_token(clean_code)
        short_token = token_exchange["access_token"]
        long_lived = exchange_for_long_lived_token(short_token)
        effective_token = long_lived.get("access_token") or short_token

        # A profile-only request verifies the connected account without starting
        # the expensive full media/insights/transcription collection in the callback.
        profile = get_profile(effective_token)
        instagram_user_id = profile.get("id") or token_exchange.get("user_id")
        if not instagram_user_id:
            raise RuntimeError("Instagram profile response did not contain an account ID.")
        if state_data.creator_id and submitted_handle and profile.get("username"):
            selected = submitted_handle.strip().lstrip("@").casefold()
            if selected != profile["username"].casefold():
                raise ValueError("Authorized Instagram account does not match the selected handle.")

        job = create_job(
            "instagram",
            submitted_handle or profile.get("username"),
            {
                "instagram_user_id": str(instagram_user_id),
                "handle": submitted_handle,
                "creator_id": str(state_data.creator_id) if state_data.creator_id else None,
                "access_token_encrypted": encrypt_token(effective_token),
                "short_token_encrypted": encrypt_token(short_token),
                "token_exchange_metadata": {
                    key: value for key, value in token_exchange.items()
                    if key != "access_token"
                },
                "long_lived_metadata": {
                    key: value for key, value in long_lived.items()
                    if key != "access_token"
                },
            },
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    background_tasks.add_task(run_job, job["job_id"])
    return _success_page(request, "Instagram", job["job_id"])


# ============================================================
# BLUESKY CONNECT
# ============================================================

@router.get("/bluesky/lookup")
@router.get("/bluesky/connect")
def bluesky_connect(
    handle: str,
):

    try:

        data = lookup_bluesky(handle)

        return {
            "provider": "bluesky",

            "handle":
                data.get("handle"),

            "did":
                data.get("did"),

            "profile_url":
                data.get("profile_url"),

            "authentication_required":
                False,

            "data_provenance":
                "PUBLIC_OBSERVABLE",

            "saved_json":
                data.get("saved_json"),

            "profile":
                data,

            "derived_creator_metrics":
                data.get(
                    "derived_creator_metrics"
                ),

            "note":
                "Public Bluesky profile and creator "
                "data collected and saved.",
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
