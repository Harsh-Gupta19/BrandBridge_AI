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
from typing import Any, Literal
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


class OAuthReturnToResponse(BaseModel):
    """Where the sign-in must be finished: the connect dialog on the site the creator started
    from, or None when unknown (finish it on the page that received it)."""

    return_to: str | None = None


class OAuthCompleteResponse(BaseModel):
    connection_id: UUID
    ok: bool
    message: str


class BrandAccountRead(BaseModel):
    """What a platform adapter read from a brand's account: its public profile and numbers.

    Each adapter (app/adapters/<platform>/social_data_adapter.py) builds it with
    ``brand_profile_from_<platform>`` and saves it with ``persist_brand_<platform>``. Between
    reading and saving it waits on ``social_connections.payload`` (``to_payload``).
    """

    model_config = ConfigDict(extra="ignore")

    platform: str
    external_account_id: str | None
    handle: str | None
    display_name: str | None = None
    description: str | None = None
    website_url: str | None = None
    picture_url: str | None = None
    country_code: str | None = None
    followers: int | None = None
    total_content: int | None = None
    total_views: int | None = None
    profile_url: str | None = None
    account_type: str | None = None
    # The platform's own extras, kept on the snapshot (social_metric_snapshots.platform_specific).
    platform_specific: dict[str, Any] = Field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {"brand_profile": self.model_dump(mode="json")}

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None) -> BrandAccountRead | None:
        data = (payload or {}).get("brand_profile")
        return cls.model_validate(data) if isinstance(data, dict) else None

    def prefill_values(self) -> dict[str, str | None]:
        """The brand_profiles fields this account can fill in (D02)."""
        return {
            "brand_name": self.display_name,
            "logo_uri": self.picture_url,
            "description": self.description,
            "website_url": self.website_url,
            "country_code": self.country_code,
        }
