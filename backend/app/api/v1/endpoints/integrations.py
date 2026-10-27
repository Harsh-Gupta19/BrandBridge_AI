"""Social connection endpoints used by creator setup (B01/B02) and brand setup (D01).

POST   /api/v1/integrations/{platform}/connections        start connecting a platform
GET    /api/v1/integrations/connections/{connection_id}   poll its progress
POST   /api/v1/integrations/connections/{id}/cancel       stop it
DELETE /api/v1/integrations/{platform}/{account_id}       disconnect a saved account
POST   /api/v1/integrations/{platform}/oauth/complete     finish sign-in (from the dialog)

Where the provider sends the creator back is the redirect URI in .env:

- the frontend connect dialog, http://localhost:5173/dashboard/setup/creator/accounts/connect/
  {platform}: the dialog posts the code and state to ``/oauth/complete`` below;
- or the API, /integrations/{youtube|instagram}/callback (e.g. through an ngrok tunnel), handled
  in app/api/v1/endpoints/social_connect.py, which hands our connections to ``callback_page``.
"""

from __future__ import annotations

import html
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse

from app.api.deps import DbSession, require_role
from app.models.enums import Platform, UserRole
from app.models.user import User
from app.schemas.integration import (
    ConnectionStage,
    OAuthCompleteRequest,
    OAuthCompleteResponse,
    OAuthReturnToResponse,
    PlatformSlug,
    SocialConnectionOut,
    StartConnectionRequest,
)
from app.services.brand import BrandService
from app.services.creator import CreatorService
from app.services.social_connection import (
    AccountNotFoundError,
    CallbackOutcome,
    ConnectionConfigurationError,
    ConnectionNotFoundError,
    ConnectionRejectedError,
    SocialConnectionService,
    present_connection,
    run_connection,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])

# Creators connect accounts to their creator profile, brands to their brand profile.
Member = Annotated[User, Depends(require_role(UserRole.CREATOR, UserRole.BRAND))]


def get_connection_service(db: DbSession) -> SocialConnectionService:
    return SocialConnectionService(db)


ConnectionServiceDep = Annotated[SocialConnectionService, Depends(get_connection_service)]


@router.post(
    "/{platform}/connections",
    response_model=SocialConnectionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start connecting a social account",
)
def start_connection(
    platform: PlatformSlug,
    body: StartConnectionRequest,
    user: Member,
    db: DbSession,
    service: ConnectionServiceDep,
    background_tasks: BackgroundTasks,
) -> SocialConnectionOut:
    as_brand = body.profile_kind == "BRAND"
    if not user.has_role(UserRole.BRAND if as_brand else UserRole.CREATOR):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Your account does not have access to this resource"
        )
    creator = None if as_brand else CreatorService(db).get_profile_for(user)
    brand = BrandService(db).get_profile_for(user) if as_brand else None
    try:
        connection, authorization_url = service.start(
            user, Platform(platform.platform.value), body, creator, brand
        )
    except ConnectionConfigurationError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except ConnectionRejectedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    if connection.stage == ConnectionStage.READING_PROFILE:
        # Public lookups need no sign-in: start reading now.
        background_tasks.add_task(run_connection, connection.id)
    return present_connection(connection, authorization_url=authorization_url)


@router.get(
    "/connections/{connection_id}",
    response_model=SocialConnectionOut,
    summary="Progress of a social connection",
)
def read_connection(
    connection_id: UUID, user: Member, service: ConnectionServiceDep
) -> SocialConnectionOut:
    try:
        return present_connection(service.get(user, connection_id))
    except ConnectionNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found.") from error


@router.post(
    "/connections/{connection_id}/cancel",
    response_model=SocialConnectionOut,
    summary="Cancel a social connection",
)
def cancel_connection(
    connection_id: UUID, user: Member, service: ConnectionServiceDep
) -> SocialConnectionOut:
    try:
        return present_connection(service.cancel(user, connection_id))
    except ConnectionNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found.") from error


@router.delete(
    "/{platform}/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Disconnect a social account",
)
def disconnect_account(
    platform: PlatformSlug,
    account_id: UUID,
    user: Member,
    db: DbSession,
    service: ConnectionServiceDep,
) -> Response:
    creator = CreatorService(db).get_profile_for(user)
    brand = BrandService(db).get_profile_for(user) if user.has_role(UserRole.BRAND) else None
    try:
        service.disconnect(user, creator, account_id, brand)
    except AccountNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found.") from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{platform}/oauth/return-to",
    response_model=OAuthReturnToResponse,
    summary="Where a platform sign-in must be finished",
)
def oauth_return_to(
    platform: PlatformSlug,
    db: DbSession,
    state: Annotated[str, Query(min_length=1, max_length=256)],
) -> OAuthReturnToResponse:
    """No bearer token needed (the creator may not be signed in on the page the platform sent
    them to). Only says where to go; the state stays usable for /oauth/complete there."""
    return OAuthReturnToResponse(
        return_to=SocialConnectionService(db).return_to(Platform(platform.platform.value), state)
    )


@router.post(
    "/{platform}/oauth/complete",
    response_model=OAuthCompleteResponse,
    summary="Finish a platform sign-in from the frontend callback page",
)
def complete_oauth(
    platform: PlatformSlug,
    body: OAuthCompleteRequest,
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> OAuthCompleteResponse:
    """No bearer token needed: the single-use state is what proves the request belongs to the
    connection that was started."""
    model_platform = Platform(platform.platform.value)
    if model_platform == Platform.BLUESKY:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bluesky has no sign-in.")
    service = SocialConnectionService(db)
    connection = service.find_by_state(body.state)
    if connection is None or Platform(connection.platform) != model_platform:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "This sign-in link has expired or was already used. Start connecting again.",
        )
    if model_platform == Platform.YOUTUBE:
        outcome = service.handle_youtube_callback(connection, code=body.code, error=body.error)
    else:
        outcome = service.handle_instagram_callback(connection, code=body.code, error=body.error)
    if outcome.ok:
        background_tasks.add_task(run_connection, outcome.connection.id)
    return OAuthCompleteResponse(
        connection_id=outcome.connection.id, ok=outcome.ok, message=outcome.message
    )


# ---- OAuth callback page -------------------------------------------------------


def callback_page(outcome: CallbackOutcome) -> HTMLResponse:
    """What the sign-in pop-up shows after the provider redirects back.

    It tells the BrandBridge tab (window.opener) and closes itself; the tab is already
    polling the connection, so the message is only a hint. Inline and self-contained: the
    page is served from the API host, not the frontend.
    """
    title = (
        f"{outcome.platform_name} connected"
        if outcome.ok
        else f"{outcome.platform_name} not connected"
    )
    detail = (
        "BrandBridge is reading your account. You can close this window."
        if outcome.ok
        else outcome.message
    )
    message = json.dumps(
        {
            "source": "brandbridge",
            "type": "social-connect",
            "connectionId": str(outcome.connection.id),
            "ok": outcome.ok,
        }
    )
    accent = "#16a34a" if outcome.ok else "#dc2626"
    mark = "&#10003;" if outcome.ok else "!"
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · BrandBridge</title>
<style>
  :root {{ color-scheme: light dark; --bg: #f8fafc; --card: #ffffff; --text: #0f172a;
           --muted: #64748b; --accent: {accent}; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg: #0b1120; --card: #111827; --text: #e5e7eb; --muted: #94a3b8; }}
  }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 16px;
          background: var(--bg); color: var(--text);
          font-family: Inter, -apple-system, "Segoe UI", Roboto, sans-serif; }}
  main {{ max-width: 380px; padding: 32px 28px; border-radius: 16px; background: var(--card);
          text-align: center; box-shadow: 0 10px 30px rgb(0 0 0 / 0.08); }}
  .mark {{ width: 56px; height: 56px; margin: 0 auto 16px; border-radius: 50%;
           display: grid; place-items: center; font-size: 28px; font-weight: 700;
           color: #fff; background: var(--accent); }}
  h1 {{ margin: 0 0 8px; font-size: 20px; }}
  p {{ margin: 0; color: var(--muted); line-height: 1.5; font-size: 14px; }}
</style>
</head>
<body>
<main role="status">
  <div class="mark" aria-hidden="true">{mark}</div>
  <h1>{html.escape(title)}</h1>
  <p>{html.escape(detail)}</p>
</main>
<script>
  try {{ if (window.opener) window.opener.postMessage({message}, "*"); }} catch (e) {{}}
  setTimeout(function () {{ window.close(); }}, {1500 if outcome.ok else 4000});
</script>
</body>
</html>"""
    return HTMLResponse(page)


def handle_connection_callback(
    db: DbSession,
    background_tasks: BackgroundTasks,
    *,
    platform: Platform,
    state: str | None,
    code: str | None,
    error: str | None,
) -> HTMLResponse | None:
    """Finish a creator-setup connection, or return None when ``state`` isn't one of ours
    (then the callback falls back to the original social-connect POC flow)."""
    service = SocialConnectionService(db)
    connection = service.find_by_state(state)
    if connection is None or Platform(connection.platform) != platform:
        return None
    if platform == Platform.YOUTUBE:
        outcome = service.handle_youtube_callback(connection, code=code, error=error)
    else:
        outcome = service.handle_instagram_callback(connection, code=code, error=error)
    if outcome.ok:
        background_tasks.add_task(run_connection, outcome.connection.id)
    return callback_page(outcome)
