"""Social connection service: connect Instagram, YouTube or Bluesky to a creator profile.

The flow, end to end:

1. ``start``  POST /integrations/{platform}/connections creates a social_connections row.
   OAuth platforms get a provider consent URL (state + PKCE kept in the row); Bluesky is a
   public lookup and starts reading straight away.
2. ``handle_*_callback``  The provider redirects to the redirect URI: the frontend's connect
   dialog on the site the creator started from (local or published), which posts the code to
   /oauth/complete, or the API's callback from .env (possibly through the ngrok tunnel). The
   row is found by its state, the code is exchanged for tokens (with the same redirect URI)
   and the worker is queued. The sign-in tab shows a short "connected" page and closes.
3. ``run_connection``  A background worker reads the account with the existing collectors in
   app/integrations/social_oauth, updating stage, progress and message as it goes, then
   leaves the collected data in ``payload`` (stage DONE).
4. ``import_connection``  When the creator saves (POST/PUT /creators with the connection
   id), the platform adapter in app/adapters writes social_accounts, social_metric_snapshots
   and creator_content_items.

Brands use the same flow with ``profile_kind = BRAND``: the worker reads the account's profile
only (no posts), and ``import_brand_connection`` saves it through the platform adapter's
``persist_brand_<platform>``, writing social_accounts, one follower snapshot and a sync log.

The browser polls GET /integrations/connections/{id} for steps 2-3. Because every step
reads and writes the row, the API, the callback host and the worker share no memory.

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI
imports.
"""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.brand_profile import BrandProfile
from app.models.creator_profile import CreatorProfile
from app.models.enums import DataProvenance, InitiatedBy, Platform
from app.models.social_connection import SocialConnection
from app.models.user import User
from app.repositories.social_repo import DISCONNECTED, SocialRepository
from app.schemas.creator import ApiPlatform
from app.schemas.integration import (
    FINISHED_STAGES,
    BrandAccountRead,
    ConnectionMode,
    ConnectionPreview,
    ConnectionStage,
    SocialConnectionOut,
    StartConnectionRequest,
)

logger = logging.getLogger(__name__)

# A sign-in window left open longer than this is treated as abandoned.
AUTHORIZE_TIMEOUT = timedelta(minutes=15)
# A worker that has not reported progress for this long has died (e.g. a server restart).
WORKER_TIMEOUT = timedelta(minutes=20)
# YouTube: how many of the newest videos get a transcript read.
YOUTUBE_TRANSCRIPT_LIMIT = 10

_PLATFORM_NAMES = {
    Platform.INSTAGRAM: "Instagram",
    Platform.YOUTUBE: "YouTube",
    Platform.BLUESKY: "Bluesky",
}

# The frontend's connect dialogs, the only pages a requested redirect URI may point to: creators
# and brands each come back to their own setup screen.
CONNECT_DIALOG_PATHS = {
    InitiatedBy.CREATOR.value: "/dashboard/setup/creator/accounts/connect/{platform}",
    InitiatedBy.BRAND.value: "/dashboard/setup/brand/accounts/connect/{platform}",
}
CONNECT_DIALOG_PATH = CONNECT_DIALOG_PATHS[InitiatedBy.CREATOR.value]
# Where the redirect URI used for sign-in is kept until the code is exchanged.
_REDIRECT_KEY = "oauth_redirect_uri"
# The connect dialog on the site the creator started from. When the platform sends them back to
# another site (OAUTH_REDIRECT_FROM_ENV), that site forwards the code here (see ``return_to``).
_RETURN_KEY = "oauth_return_to"

# Which ways in each platform supports. YouTube's public lookup only finds a channel id; the
# full read needs the creator's consent, so it is OAuth only. Bluesky's data is public.
SUPPORTED_MODES: dict[Platform, frozenset[ConnectionMode]] = {
    Platform.INSTAGRAM: frozenset({ConnectionMode.OAUTH}),
    Platform.YOUTUBE: frozenset({ConnectionMode.OAUTH}),
    Platform.BLUESKY: frozenset({ConnectionMode.PUBLIC_LOOKUP}),
}


# ---- Errors -------------------------------------------------------------------


class SocialConnectionError(Exception):
    """Base class for connection failures the router knows how to translate."""


class ConnectionNotFoundError(SocialConnectionError):
    pass


class ConnectionRejectedError(SocialConnectionError):
    """The request can't be served; the message is safe to show the creator."""


class ConnectionConfigurationError(SocialConnectionError):
    """A server configuration problem prevents connection setup."""


class AccountNotFoundError(SocialConnectionError):
    pass


# ---- Small helpers ------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _clean_handle(handle: str) -> str:
    return handle.strip().removeprefix("@").strip()


def _redirect_uri(
    platform: Platform, requested: str | None, profile_kind: str = InitiatedBy.CREATOR.value
) -> str | None:
    """The redirect URI the frontend asked for, if it is allowed.

    It must be the connect dialog for this platform and profile kind on a frontend origin listed in
    CORS_ORIGINS (e.g. http://localhost:5173 locally, https://brandbridge-ai.com when
    published), so a sign-in code is only ever sent back to our own site. None means "use
    the platform's redirect URI from .env".
    """
    if not requested:
        return None
    parts = urlsplit(requested.strip())
    origin = f"{parts.scheme}://{parts.netloc}".lower()
    allowed = {item.strip().rstrip("/").lower() for item in settings.cors_origins}
    expected_path = CONNECT_DIALOG_PATHS[profile_kind].format(platform=platform.value.lower())
    if (
        parts.scheme not in {"http", "https"}
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or origin not in allowed
        or parts.path.rstrip("/") != expected_path
    ):
        logger.warning("Rejected OAuth redirect URI for %s: %s", platform.value, requested)
        raise ConnectionRejectedError(
            f"{_PLATFORM_NAMES[platform]} sign-in isn't allowed from this site. "
            "Add its address to CORS_ORIGINS on the server."
        )
    return f"{origin}{expected_path}"


def _stored_redirect_uri(connection: SocialConnection) -> str | None:
    return (connection.payload or {}).get(_REDIRECT_KEY)


def _int_or_none(value: Any) -> int | None:
    try:
        return None if value is None or isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None


def _set_progress(
    connection: SocialConnection,
    *,
    stage: ConnectionStage | None = None,
    progress: int | None = None,
    message: str | None = None,
) -> None:
    if stage is not None:
        connection.stage = stage.value
    if progress is not None:
        connection.progress = max(connection.progress or 0, min(progress, 100))
    if message is not None:
        connection.progress_message = message[:200]
    connection.updated_at = _now()


def _fail(connection: SocialConnection, message: str, *, cancelled: bool = False) -> None:
    connection.stage = (ConnectionStage.CANCELLED if cancelled else ConnectionStage.FAILED).value
    connection.error = message[:1200]
    connection.progress_message = None
    connection.oauth_state = None
    connection.pkce_verifier_ciphertext = None
    connection.credentials_ciphertext = None
    connection.updated_at = _now()


def present_connection(
    connection: SocialConnection, *, authorization_url: str | None = None
) -> SocialConnectionOut:
    return SocialConnectionOut(
        id=connection.id,
        platform=ApiPlatform(Platform(connection.platform).value),
        mode=ConnectionMode(connection.mode),
        stage=ConnectionStage(connection.stage),
        authorization_url=authorization_url,
        progress=connection.progress or 0,
        message=connection.progress_message,
        posts_read=connection.posts_read or 0,
        posts_total=connection.posts_total or 0,
        error=connection.error,
        preview=ConnectionPreview.model_validate(connection.preview or {}),
        social_account_id=connection.social_account_id,
    )


# ---- Payload trimming ---------------------------------------------------------


def _trim_bluesky(normalized: dict[str, Any]) -> dict[str, Any]:
    """Keep what the Bluesky adapter reads; drop raw API pages and follower samples, which
    are several MB per account and are not stored in the database."""
    payload = {key: value for key, value in normalized.items() if key != "raw_api_data"}
    graph = payload.get("graph") or {}
    payload["graph"] = {
        "followers_sample_count": graph.get("followers_sample_count"),
        "following_sample_count": graph.get("following_sample_count"),
    }
    diagnostics = payload.get("collection_diagnostics") or {}
    payload["collection_diagnostics"] = {
        name: (
            {key: value for key, value in block.items() if key != "raw_pages"}
            if isinstance(block, dict)
            else block
        )
        for name, block in diagnostics.items()
    }
    return payload


# ---- The service --------------------------------------------------------------


@dataclass(frozen=True)
class CallbackOutcome:
    """What an OAuth callback did, for the pop-up page."""

    connection: SocialConnection
    ok: bool
    platform_name: str
    message: str


class SocialConnectionService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._social = SocialRepository(db)

    # ---- Start --------------------------------------------------------------

    def start(
        self,
        user: User,
        platform: Platform,
        request: StartConnectionRequest,
        creator: CreatorProfile | None,
        brand: BrandProfile | None = None,
    ) -> tuple[SocialConnection, str | None]:
        """Create the connection row. Returns it with the consent URL for OAuth platforms.

        A BRAND connection belongs to ``brand`` (None until the first brand save creates it).
        """
        mode = request.mode
        name = _PLATFORM_NAMES[platform]
        if mode not in SUPPORTED_MODES[platform]:
            raise ConnectionRejectedError(
                f"{name} can't be connected that way. "
                + (
                    "Sign in with your account instead."
                    if mode == ConnectionMode.PUBLIC_LOOKUP
                    else "Look it up by handle instead."
                )
            )
        handle = _clean_handle(request.handle)
        is_brand = request.profile_kind == InitiatedBy.BRAND.value
        connection = SocialConnection(
            user_id=user.id,
            creator_id=None if is_brand or creator is None else creator.id,
            profile_kind=request.profile_kind,
            brand_id=brand.id if is_brand and brand is not None else None,
            platform=platform,
            mode=mode.value,
            stage=ConnectionStage.AUTHORIZING.value,
            handle=handle or None,
            progress=0,
            posts_read=0,
            posts_total=0,
            preview={"handle": handle} if handle else {},
        )
        authorization_url: str | None = None

        if platform == Platform.BLUESKY:
            if not handle:
                raise ConnectionRejectedError("Enter your Bluesky handle, e.g. name.bsky.social.")
            _set_progress(
                connection,
                stage=ConnectionStage.READING_PROFILE,
                progress=5,
                message=f"Looking up @{handle} on Bluesky",
            )
        else:
            from app.integrations.social_oauth.config import OAUTH_REDIRECT_FROM_ENV

            # The profile's own site, and where the platform sends them back: the same, unless
            # the platform is pinned to the .env redirect (e.g. local Instagram returning to the
            # published site, which then forwards the code to this site).
            site_uri = _redirect_uri(platform, request.redirect_uri, request.profile_kind)
            redirect_uri = None if platform.value in OAUTH_REDIRECT_FROM_ENV else site_uri
            if platform == Platform.YOUTUBE:
                authorization_url = self._prepare_youtube(connection, handle, redirect_uri)
            else:
                authorization_url = self._prepare_instagram(connection, handle, redirect_uri)
            oauth: dict[str, str] = {}
            if redirect_uri:
                # The token exchange must send the same redirect URI as the consent URL.
                oauth[_REDIRECT_KEY] = redirect_uri
            if site_uri:
                oauth[_RETURN_KEY] = site_uri
            connection.payload = oauth or None

        self._social.add_connection(connection)
        self._db.commit()
        self._db.refresh(connection)
        return connection, authorization_url

    def _prepare_youtube(
        self, connection: SocialConnection, handle: str, redirect_uri: str | None
    ) -> str:
        from app.integrations.social_oauth.token_crypto import (
            TokenEncryptionConfigurationError,
            encrypt_token,
        )
        from app.integrations.social_oauth.youtube import (
            GoogleOAuthNotConfigured,
            YouTubeLookupNotConfigured,
            youtube_authorization_request,
            youtube_public_lookup,
        )

        if not handle:
            raise ConnectionRejectedError("Enter your YouTube handle, e.g. @yourchannel.")
        # The lookup only pre-checks the handle. Without an API key, sign-in alone decides the
        # channel: the callback reads it from the Google account that approved.
        channel: dict | None = None
        try:
            lookup = youtube_public_lookup(handle)
        except YouTubeLookupNotConfigured:
            logger.info("YOUTUBE_API_KEY not set; the channel comes from sign-in")
            lookup = None
        except Exception as exc:
            logger.warning("YouTube lookup failed for %s: %s", handle, exc)
            raise ConnectionRejectedError(
                "We couldn't reach YouTube to find your channel. Try again in a minute."
            ) from exc
        if lookup is not None:
            channel = lookup.get("selected")
            if not channel:
                raise ConnectionRejectedError(
                    f"We couldn't find a YouTube channel @{handle}. Check the handle and try again."
                )
        state = secrets.token_urlsafe(32)
        try:
            url, verifier = youtube_authorization_request(state, redirect_uri)
        except GoogleOAuthNotConfigured as exc:
            logger.warning("YouTube OAuth is not configured: %s", exc)
            raise ConnectionRejectedError(f"YouTube sign-in isn't set up yet. {exc}") from exc
        except Exception as exc:
            logger.exception("YouTube OAuth could not start")
            raise ConnectionRejectedError("YouTube sign-in couldn't start. Try again.") from exc
        connection.external_account_id = channel["channel_id"] if channel else None
        connection.oauth_state = state
        try:
            connection.pkce_verifier_ciphertext = encrypt_token(verifier)
        except TokenEncryptionConfigurationError as exc:
            logger.error("YouTube connection encryption is not configured: %s", exc)
            raise ConnectionConfigurationError(
                "YouTube sign-in is temporarily unavailable because server setup is incomplete. "
                "Please contact the administrator."
            ) from exc
        connection.preview = {
            "handle": handle,
            "display_name": channel.get("title") if channel else None,
            "profile_image_url": channel.get("thumbnail_url") if channel else None,
        }
        _set_progress(
            connection,
            stage=ConnectionStage.AUTHORIZING,
            progress=5,
            message="Waiting for you to approve in the Google window",
        )
        return url

    def _prepare_instagram(
        self, connection: SocialConnection, handle: str, redirect_uri: str | None
    ) -> str:
        from app.integrations.social_oauth.instagram import instagram_authorization_url

        state = secrets.token_urlsafe(32)
        try:
            url = instagram_authorization_url(
                handle or None, state=state, redirect_uri=redirect_uri
            )
        except RuntimeError as exc:
            logger.warning("Instagram OAuth is not configured: %s", exc)
            raise ConnectionRejectedError(f"Instagram sign-in isn't set up yet. {exc}.") from exc
        connection.oauth_state = state
        _set_progress(
            connection,
            stage=ConnectionStage.AUTHORIZING,
            progress=5,
            message="Waiting for you to approve in the Instagram window",
        )
        return url

    # ---- Read / cancel ------------------------------------------------------

    def get(self, user: User, connection_id: UUID) -> SocialConnection:
        connection = self._social.get_connection(connection_id)
        if connection is None or connection.user_id != user.id:
            raise ConnectionNotFoundError(str(connection_id))
        if self._expire_if_stale(connection):
            self._db.commit()
        return connection

    def _expire_if_stale(self, connection: SocialConnection) -> bool:
        stage = ConnectionStage(connection.stage)
        if stage in FINISHED_STAGES:
            return False
        idle = _now() - (_aware(connection.updated_at) or _now())
        if stage == ConnectionStage.AUTHORIZING and idle > AUTHORIZE_TIMEOUT:
            _fail(connection, "The sign-in window expired. Start again to connect.")
            return True
        if stage != ConnectionStage.AUTHORIZING and idle > WORKER_TIMEOUT:
            _fail(connection, "Reading the account took too long. Try connecting again.")
            return True
        return False

    def cancel(self, user: User, connection_id: UUID) -> SocialConnection:
        connection = self.get(user, connection_id)
        if ConnectionStage(connection.stage) not in FINISHED_STAGES:
            _fail(connection, "Connection cancelled.", cancelled=True)
            self._db.commit()
        return connection

    # ---- OAuth callbacks ----------------------------------------------------

    def find_by_state(self, state: str | None) -> SocialConnection | None:
        if not state:
            return None
        return self._social.get_connection_by_state(state.split("#_")[0].strip())

    def return_to(self, platform: Platform, state: str | None) -> str | None:
        """The connect dialog where this sign-in must be finished: the site the creator started
        from. The page the platform sent them back to forwards the code there when it is another
        site (e.g. the published app forwarding to http://localhost:5173). Nothing is used up."""
        connection = self.find_by_state(state)
        if (
            connection is None
            or Platform(connection.platform) != platform
            or connection.stage != ConnectionStage.AUTHORIZING
        ):
            return None
        return (connection.payload or {}).get(_RETURN_KEY)

    def handle_youtube_callback(
        self,
        connection: SocialConnection,
        *,
        code: str | None,
        error: str | None,
    ) -> CallbackOutcome:
        from app.integrations.social_oauth.token_crypto import decrypt_token, encrypt_token
        from app.integrations.social_oauth.youtube import (
            verify_authorized_channel,
            youtube_credentials_from_callback,
        )

        name = "YouTube"
        if self._expire_if_stale(connection) or connection.stage != ConnectionStage.AUTHORIZING:
            self._db.commit()
            return CallbackOutcome(connection, False, name, "This sign-in link was already used.")
        if error or not code:
            denied = error == "access_denied"
            _fail(
                connection,
                "You didn't approve access in Google." if denied else f"Google said: {error}",
                cancelled=denied,
            )
            self._db.commit()
            return CallbackOutcome(connection, False, name, connection.error or "")

        state = connection.oauth_state or ""
        connection.oauth_state = None  # single use
        try:
            credentials = youtube_credentials_from_callback(
                code=code,
                state=state,
                code_verifier=decrypt_token(connection.pkce_verifier_ciphertext),
                redirect_uri=_stored_redirect_uri(connection),
            )
            authorized = verify_authorized_channel(credentials)
        except Exception as exc:
            logger.warning("YouTube token exchange failed: %s", exc)
            _fail(connection, f"Google sign-in failed: {exc}")
            self._db.commit()
            return CallbackOutcome(connection, False, name, connection.error or "")

        actual = authorized.get("channel_id")
        if connection.external_account_id and actual != connection.external_account_id:
            _fail(
                connection,
                "You signed in with a Google account that doesn't own "
                f"@{connection.handle}. Sign in with the right account and try again.",
            )
            self._db.commit()
            return CallbackOutcome(connection, False, name, connection.error or "")

        connection.external_account_id = actual
        connection.pkce_verifier_ciphertext = None
        connection.credentials_ciphertext = encrypt_token(credentials.to_json())
        connection.token_expires_at = _aware(credentials.expiry)
        statistics = authorized.get("statistics") or {}
        connection.preview = {
            **(connection.preview or {}),
            "display_name": authorized.get("title"),
            "followers": _int_or_none(statistics.get("subscriberCount")),
        }
        # The worker re-reads this rather than calling Google again.
        connection.payload = {"authorized_channel": authorized}
        _set_progress(
            connection,
            stage=ConnectionStage.READING_PROFILE,
            progress=15,
            message="Signed in. Reading your channel",
        )
        self._db.commit()
        return CallbackOutcome(connection, True, name, "Your YouTube channel is connected.")

    def handle_instagram_callback(
        self,
        connection: SocialConnection,
        *,
        code: str | None,
        error: str | None,
    ) -> CallbackOutcome:
        from app.integrations.social_oauth.instagram import (
            exchange_code_for_token,
            exchange_for_long_lived_token,
            get_profile,
        )
        from app.integrations.social_oauth.token_crypto import encrypt_token

        name = "Instagram"
        if self._expire_if_stale(connection) or connection.stage != ConnectionStage.AUTHORIZING:
            self._db.commit()
            return CallbackOutcome(connection, False, name, "This sign-in link was already used.")
        if error or not code:
            denied = (error or "").lower() in {"access_denied", "user_denied"}
            _fail(
                connection,
                "You didn't approve access in Instagram." if denied else f"Instagram said: {error}",
                cancelled=denied,
            )
            self._db.commit()
            return CallbackOutcome(connection, False, name, connection.error or "")

        connection.oauth_state = None  # single use
        redirect_uri = _stored_redirect_uri(connection)
        connection.payload = None  # filled by the worker
        try:
            token_exchange = exchange_code_for_token(code.split("#_")[0].strip(), redirect_uri)
            short_token = token_exchange["access_token"]
            long_lived = exchange_for_long_lived_token(short_token)
            access_token = long_lived.get("access_token") or short_token
            profile = get_profile(access_token)
        except Exception as exc:
            logger.warning("Instagram token exchange failed: %s", exc)
            _fail(connection, "Instagram sign-in failed. Try connecting again.")
            self._db.commit()
            return CallbackOutcome(connection, False, name, connection.error or "")

        username = profile.get("username")
        if connection.handle and username and connection.handle.casefold() != username.casefold():
            _fail(
                connection,
                f"You signed in as @{username}, not @{connection.handle}. "
                "Sign in with the right account and try again.",
            )
            self._db.commit()
            return CallbackOutcome(connection, False, name, connection.error or "")

        expires_in = _int_or_none(long_lived.get("expires_in"))
        connection.external_account_id = str(profile.get("id") or token_exchange.get("user_id"))
        connection.handle = username or connection.handle
        connection.token_expires_at = _now() + timedelta(seconds=expires_in) if expires_in else None
        connection.credentials_ciphertext = encrypt_token(
            json.dumps(
                {
                    "access_token": access_token,
                    "short_token": short_token,
                    "token_exchange": {
                        k: v for k, v in token_exchange.items() if k != "access_token"
                    },
                    "long_lived": {k: v for k, v in long_lived.items() if k != "access_token"},
                }
            )
        )
        connection.preview = {
            "handle": username,
            "display_name": profile.get("name"),
            "profile_image_url": profile.get("profile_picture_url"),
            "followers": _int_or_none(profile.get("followers_count")),
        }
        _set_progress(
            connection,
            stage=ConnectionStage.READING_PROFILE,
            progress=20,
            message="Signed in. Reading your profile",
        )
        self._db.commit()
        return CallbackOutcome(connection, True, name, "Your Instagram account is connected.")

    # ---- Save to the profile ------------------------------------------------

    def import_connection(self, user: User, creator: CreatorProfile, connection_id: UUID) -> UUID:
        """Write a finished connection's data to the creator's tables via the platform adapter.

        Idempotent: a connection that was already saved returns its account id. The adapters
        commit their own transaction.
        """
        from app.adapters.bluesky.social_data_adapter import persist_bluesky_combined
        from app.adapters.instagram.social_data_adapter import persist_instagram_combined
        from app.adapters.youtube.social_data_adapter import persist_youtube_combined

        connection = self._social.get_connection(connection_id)
        if connection is None or connection.user_id != user.id:
            raise ConnectionNotFoundError(str(connection_id))
        if connection.social_account_id is not None:
            return connection.social_account_id
        if connection.stage != ConnectionStage.DONE or not connection.payload:
            raise ConnectionRejectedError(
                "This account hasn't finished connecting yet. Wait for it, or connect again."
            )

        platform = Platform(connection.platform)
        verified = connection.mode == ConnectionMode.OAUTH
        try:
            if platform == Platform.YOUTUBE:
                result = persist_youtube_combined(
                    self._db,
                    creator_id=creator.id,
                    payload=connection.payload,
                    verified_by_oauth=verified,
                    token_expires_at=connection.token_expires_at,
                )
            elif platform == Platform.INSTAGRAM:
                result = persist_instagram_combined(
                    self._db,
                    creator_id=creator.id,
                    payload=connection.payload,
                    verified_by_oauth=verified,
                    token_expires_at=connection.token_expires_at,
                )
            else:
                result = persist_bluesky_combined(
                    self._db, creator_id=creator.id, payload=connection.payload
                )
        except ValueError as exc:
            # e.g. "This YouTube channel is already connected to another creator."
            self._db.rollback()
            raise ConnectionRejectedError(str(exc)) from exc

        connection = self._social.get_connection(connection_id)
        assert connection is not None
        account = self._social.get_account(result.social_account_id)
        if account is not None and account.sync_status == DISCONNECTED:
            account.sync_status = "SUCCESS"
        connection.creator_id = creator.id
        connection.social_account_id = result.social_account_id
        connection.imported_at = _now()
        connection.payload = None  # the data now lives in the social tables
        connection.credentials_ciphertext = None
        self._db.flush()
        return result.social_account_id

    def import_brand_connection(self, user: User, brand: BrandProfile, connection_id: UUID):
        """Save a finished brand connection to the brand's accounts via the brand adapter.

        Returns (account id, profile read) — the profile is None when the connection was
        already saved. Idempotent like ``import_connection``; flushes, the caller commits.
        """
        from app.adapters.bluesky.social_data_adapter import persist_brand_bluesky
        from app.adapters.instagram.social_data_adapter import persist_brand_instagram
        from app.adapters.youtube.social_data_adapter import persist_brand_youtube

        persist_brand = {
            Platform.YOUTUBE: persist_brand_youtube,
            Platform.INSTAGRAM: persist_brand_instagram,
            Platform.BLUESKY: persist_brand_bluesky,
        }
        connection = self._social.get_connection(connection_id)
        if connection is None or connection.user_id != user.id:
            raise ConnectionNotFoundError(str(connection_id))
        if connection.profile_kind != InitiatedBy.BRAND.value:
            raise ConnectionRejectedError(
                "That connection was started for a creator profile. Connect it again here."
            )
        if connection.social_account_id is not None:
            return connection.social_account_id, None
        profile = BrandAccountRead.from_payload(connection.payload)
        if connection.stage != ConnectionStage.DONE or profile is None:
            raise ConnectionRejectedError(
                "This account hasn't finished connecting yet. Wait for it, or connect again."
            )
        verified = connection.mode == ConnectionMode.OAUTH
        try:
            account_id = persist_brand[Platform(connection.platform)](
                self._db,
                brand_id=brand.id,
                profile=profile,
                verified_by_oauth=verified,
                data_provenance=(
                    DataProvenance.AUTHORIZED_API if verified else DataProvenance.PUBLIC_OBSERVABLE
                ),
                token_expires_at=connection.token_expires_at,
            )
        except ValueError as exc:
            # The adapter's message: the account is already on another profile.
            raise ConnectionRejectedError(str(exc)) from exc
        connection.brand_id = brand.id
        connection.social_account_id = account_id
        connection.imported_at = _now()
        connection.payload = None
        connection.credentials_ciphertext = None
        self._db.flush()
        return account_id, profile

    # ---- Disconnect ---------------------------------------------------------

    def disconnect(
        self,
        user: User,
        creator: CreatorProfile | None,
        account_id: UUID,
        brand: BrandProfile | None = None,
    ) -> None:
        """Stop using an account. Its snapshots and posts stay, dated; tokens are dropped."""
        account = self._social.get_account(account_id)
        owned_by_creator = (
            account is not None
            and creator is not None
            and account.profile_kind == InitiatedBy.CREATOR
            and account.profile_id == creator.id
        )
        owned_by_brand = (
            account is not None
            and brand is not None
            and account.profile_kind == InitiatedBy.BRAND
            and account.profile_id == brand.id
        )
        if account is None or not (owned_by_creator or owned_by_brand):
            raise AccountNotFoundError(str(account_id))
        account.sync_status = DISCONNECTED
        account.token_ciphertext = None
        account.token_expires_at = None
        self._db.commit()


# ---- Background worker ---------------------------------------------------------


def run_connection(
    connection_id: UUID, session_factory: Callable[[], Session] | None = None
) -> None:
    """Read a connected account and leave the data on the connection row (stage DONE).

    Runs after the HTTP response (FastAPI BackgroundTasks), with its own session. Every
    progress step is committed so the polling browser sees it.
    """
    if session_factory is None:
        from app.database.session import SessionLocal

        session_factory = SessionLocal

    with session_factory() as db:
        connection = db.get(SocialConnection, connection_id)
        if connection is None or ConnectionStage(connection.stage) in FINISHED_STAGES:
            return

        def cancelled() -> bool:
            # Read the stored stage without touching the in-memory row and its unsaved fields.
            stored = db.scalar(
                select(SocialConnection.stage).where(SocialConnection.id == connection_id)
            )
            return stored == ConnectionStage.CANCELLED

        def report(
            stage: ConnectionStage | None = None,
            progress: int | None = None,
            message: str | None = None,
        ) -> None:
            if cancelled():
                raise _Cancelled
            _set_progress(connection, stage=stage, progress=progress, message=message)
            db.commit()

        try:
            platform = Platform(connection.platform)
            if connection.profile_kind == InitiatedBy.BRAND.value:
                _read_brand_profile(connection, report)
            elif platform == Platform.BLUESKY:
                _read_bluesky(connection, report)
            elif platform == Platform.YOUTUBE:
                _read_youtube(connection, report)
            else:
                _read_instagram(connection, report)
            if cancelled():
                return
            connection.credentials_ciphertext = None
            _set_progress(
                connection,
                stage=ConnectionStage.DONE,
                progress=100,
                message="Finished reading your account",
            )
            db.commit()
        except _Cancelled:
            db.rollback()
        except Exception as exc:  # the worker must always leave a final state
            logger.exception("Social connection %s failed", connection_id)
            db.rollback()
            connection = db.get(SocialConnection, connection_id)
            if connection is not None:
                _fail(connection, _friendly_error(connection.platform, exc))
                db.commit()


class _Cancelled(Exception):
    """The creator cancelled while the worker was running."""


def _friendly_error(platform: str, exc: Exception) -> str:
    """A message for the creator; the details stay in the server log."""
    name = _PLATFORM_NAMES.get(Platform(platform), platform.title())
    text = str(exc).lower()
    if any(
        marker in text
        for marker in ("not found", "could not find", "invalid handle", "must be a valid")
    ):
        return f"We couldn't find that {name} account. Check the handle and try again."
    if "does not match" in text:
        return f"The {name} account you signed in with doesn't match. Try connecting again."
    return f"We couldn't read your {name} account right now. Try again in a few minutes."


Report = Callable[..., None]


def _read_brand_profile(connection: SocialConnection, report: Report) -> None:
    """A brand's account: its public profile and followers only — no posts are read."""
    from app.adapters.bluesky.social_data_adapter import brand_profile_from_bluesky
    from app.adapters.instagram.social_data_adapter import brand_profile_from_instagram
    from app.adapters.youtube.social_data_adapter import brand_profile_from_youtube

    platform = Platform(connection.platform)
    report(ConnectionStage.READING_PROFILE, 40, "Reading your profile")
    if platform == Platform.BLUESKY:
        from app.integrations.social_oauth.bluesky import get_profile

        profile = brand_profile_from_bluesky(get_profile(connection.handle or ""))
    elif platform == Platform.YOUTUBE:
        # Read at sign-in (verify_authorized_channel); no further calls to Google.
        authorized = (connection.payload or {}).get("authorized_channel") or {}
        profile = brand_profile_from_youtube(authorized, connection.handle)
    else:
        from app.integrations.social_oauth.instagram import get_profile as instagram_profile
        from app.integrations.social_oauth.token_crypto import decrypt_token

        secrets_blob = json.loads(decrypt_token(connection.credentials_ciphertext) or "{}")
        profile = brand_profile_from_instagram(instagram_profile(secrets_blob["access_token"]))
    if not profile.external_account_id:
        raise ValueError(f"Could not find that {platform.value.title()} account (not found).")
    connection.external_account_id = profile.external_account_id
    connection.handle = profile.handle or connection.handle
    connection.preview = {
        "handle": profile.handle,
        "display_name": profile.display_name,
        "profile_image_url": profile.picture_url,
        "followers": profile.followers,
    }
    connection.posts_read = 0
    connection.posts_total = 0
    connection.payload = profile.to_payload()
    report(progress=95, message="Read your profile")


def _read_bluesky(connection: SocialConnection, report: Report) -> None:
    from app.adapters.bluesky.social_data_adapter import _own_posts as own_bluesky_posts
    from app.integrations.social_oauth.bluesky import (
        BLUESKY_MAX_POSTS,
        collect_bluesky_data,
        get_profile,
    )

    handle = connection.handle or ""
    profile = get_profile(handle)
    connection.external_account_id = profile.get("did")
    connection.preview = {
        "handle": profile.get("handle") or handle,
        "display_name": profile.get("displayName"),
        "profile_image_url": profile.get("avatar"),
        "followers": _int_or_none(profile.get("followersCount")),
    }
    connection.posts_total = min(_int_or_none(profile.get("postsCount")) or 0, BLUESKY_MAX_POSTS)
    report(ConnectionStage.READING_POSTS, 30, "Reading your recent posts")

    collected = collect_bluesky_data(handle)
    payload = _trim_bluesky(collected.get("normalized") or {})
    # Count what will be saved: the creator's own posts, reposts left out (as the adapter does).
    did = (payload.get("profile") or {}).get("did") or connection.external_account_id or ""
    posts = len(own_bluesky_posts(payload, did)) if did else len(payload.get("posts") or [])
    connection.posts_read = posts
    connection.posts_total = posts
    connection.payload = payload
    report(progress=95, message=f"Read {posts} posts")


def _read_youtube(connection: SocialConnection, report: Report) -> None:
    from google.oauth2.credentials import Credentials

    from app.integrations.social_oauth.token_crypto import decrypt_token
    from app.integrations.social_oauth.youtube import (
        collect_youtube_analytics_for_videos,
        collect_youtube_data,
        collect_youtube_transcripts,
        save_youtube_combined,
    )

    credentials = Credentials.from_authorized_user_info(
        json.loads(decrypt_token(connection.credentials_ciphertext) or "{}")
    )
    channel_id = connection.external_account_id or ""
    authorized = (connection.payload or {}).get("authorized_channel") or {}

    report(ConnectionStage.READING_PROFILE, 20, "Reading your channel and videos")
    data_api = collect_youtube_data(credentials, channel_id)
    videos = [video for video in data_api.get("videos", []) if isinstance(video, dict)]
    connection.posts_total = len(videos)
    connection.posts_read = len(videos)
    report(
        ConnectionStage.READING_POSTS, 45, f"Read {len(videos)} videos. Reading YouTube Analytics"
    )

    analytics = collect_youtube_analytics_for_videos(
        credentials, [video["id"] for video in videos if video.get("id")]
    )
    report(progress=65, message="Reading captions of your newest videos")
    transcripts = collect_youtube_transcripts(credentials, videos, limit=YOUTUBE_TRANSCRIPT_LIMIT)

    report(progress=85, message="Putting your numbers together")
    output_path = save_youtube_combined(
        channel_id,
        handle=connection.handle,
        authorized_channel=authorized,
        data_api=data_api,
        analytics=analytics,
        transcripts=transcripts,
        credentials=credentials,
    )
    connection.payload = json.loads(output_path.read_text(encoding="utf-8"))
    report(progress=95, message=f"Read {len(videos)} videos")


def _read_instagram(connection: SocialConnection, report: Report) -> None:
    from app.integrations.social_oauth.instagram import (
        collect_instagram_data,
        save_instagram_combined,
    )
    from app.integrations.social_oauth.token_crypto import decrypt_token

    secrets_blob = json.loads(decrypt_token(connection.credentials_ciphertext) or "{}")
    access_token = secrets_blob["access_token"]

    report(ConnectionStage.READING_POSTS, 35, "Reading your posts, reels and insights")
    data = collect_instagram_data(access_token, submitted_handle=connection.handle)
    profile_id = str((data.get("profile") or {}).get("id") or "")
    if connection.external_account_id and profile_id != connection.external_account_id:
        raise ValueError("Collected Instagram profile does not match the authorized account.")
    media = data.get("media") or []
    if isinstance(media, dict):
        media = media.get("data") or []
    connection.posts_total = len(media)
    connection.posts_read = len(media)
    report(progress=80, message=f"Read {len(media)} posts. Putting your numbers together")

    token_exchange = {
        **(secrets_blob.get("token_exchange") or {}),
        "access_token": secrets_blob.get("short_token") or access_token,
    }
    long_lived = {**(secrets_blob.get("long_lived") or {}), "access_token": access_token}
    output_path = save_instagram_combined(
        profile_id,
        handle=connection.handle,
        token_exchange=token_exchange,
        long_lived_exchange=long_lived,
        data=data,
    )
    connection.payload = json.loads(output_path.read_text(encoding="utf-8"))
    report(progress=95, message=f"Read {len(media)} posts")
