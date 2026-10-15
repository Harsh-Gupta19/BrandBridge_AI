"""Pydantic v2 request/response models for social connections.

The frontend never builds a provider URL or sees a token:

    POST   /integrations/{platform}/connections       -> SocialConnectionOut (+ authorization_url)
    GET    /integrations/connections/{connection_id}  -> SocialConnectionOut (poll for progress)
    POST   /integrations/connections/{id}/cancel      -> SocialConnectionOut
    DELETE /integrations/{platform}/{account_id}      -> 204

The frontend mirror is frontend/src/services/Integrations/types.ts.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.creator import ApiPlatform


class PlatformSlug(StrEnum):
    """The platform as it appears in a URL path."""

    INSTAGRAM = "instagram"
    YOUTUBE = "youtube"
    BLUESKY = "bluesky"

    @property
    def platform(self) -> ApiPlatform:
        return ApiPlatform(self.value.upper())


class ConnectionMode(StrEnum):
    """OAUTH: sign in on the platform, numbers are verified.
    PUBLIC_LOOKUP: look the account up by handle, public numbers only."""

    OAUTH = "OAUTH"
    PUBLIC_LOOKUP = "PUBLIC_LOOKUP"


class ConnectionStage(StrEnum):
    """Where a connection is. The connect dialog shows one progress row per stage."""

    AUTHORIZING = "AUTHORIZING"
    READING_PROFILE = "READING_PROFILE"
    READING_POSTS = "READING_POSTS"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


FINISHED_STAGES = frozenset(
    {ConnectionStage.DONE, ConnectionStage.FAILED, ConnectionStage.CANCELLED}
)


class StartConnectionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    handle: str = Field(default="", max_length=253)
    mode: ConnectionMode
    # Accepted for compatibility; the server uses the signed-in creator's profile.
    creator_id: UUID | None = None
    # Whose account this is. BRAND connections read the account's profile only (no posts)
    # and need the BRAND role; the server uses the signed-in user's own brand profile.
    profile_kind: Literal["CREATOR", "BRAND"] = "CREATOR"
    # The frontend's profile id, for information; ownership comes from the signed-in user.
    profile_id: UUID | None = None
    # OAuth only: the frontend's connect dialog on the site the creator is using, e.g.
    # https://brandbridge-ai.com/dashboard/setup/creator/accounts/connect/youtube. Its origin
    # must be in CORS_ORIGINS. Without it the platform's *_OAUTH_REDIRECT_URI from .env is used.
    redirect_uri: str | None = Field(default=None, max_length=2048)


class ConnectionPreview(BaseModel):
    """What the dialog shows once the account is found. Never a token."""

    handle: str | None = None
    display_name: str | None = None
    profile_image_url: str | None = None
    followers: int | None = None


class SocialConnectionOut(BaseModel):
    id: UUID
    platform: ApiPlatform
    mode: ConnectionMode
    stage: ConnectionStage
    # Open this in a pop-up while ``stage`` is AUTHORIZING. Only returned when starting.
    authorization_url: str | None = None
    # 0-100, and a short line describing the current step.
    progress: int
    message: str | None
    posts_read: int
    posts_total: int
    error: str | None
    preview: ConnectionPreview
    # Set once the connection has been saved to the creator profile.
    social_account_id: UUID | None


class OAuthCompleteRequest(BaseModel):
    """What the provider sent back to the frontend connect dialog after sign-in."""

    state: str = Field(min_length=1, max_length=256)
    code: str | None = Field(default=None, max_length=4096)
    error: str | None = Field(default=None, max_length=500)


class OAuthCompleteResponse(BaseModel):
    connection_id: UUID
    ok: bool
    message: str
