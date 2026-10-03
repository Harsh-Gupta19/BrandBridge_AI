"""Authentication endpoints.

POST /api/v1/auth/register   create an account and sign in
POST /api/v1/auth/login      exchange credentials for an access token
POST /api/v1/auth/refresh    exchange the refresh cookie for a new access token
POST /api/v1/auth/logout     clear the refresh cookie (see note below)
GET  /api/v1/auth/me         the signed-in user

The refresh token is never in a response body. It is set as an httpOnly cookie
scoped to these routes, so page scripts (and anything injected into the page)
cannot read it. The access token is returned in the body and kept in memory by
the client.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status

from app.api.deps import AuthServiceDep, CurrentUser
from app.core.config import settings
from app.models.user import User
from app.schemas.auth import (
    AccessTokenResponse,
    AuthResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    UserResponse,
)
from app.services.auth_service import (
    EmailAlreadyRegisteredError,
    InactiveUserError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    IssuedTokens,
)

router = APIRouter(prefix="/auth", tags=["auth"])

RefreshCookie = Annotated[str | None, Cookie(alias=settings.refresh_cookie_name)]

# One message for both "no such email" and "wrong password". Telling the two
# apart lets anyone test whether an address has an account here.
_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Incorrect email or password",
)
_INACTIVE = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="This account has been deactivated",
)
_SESSION_EXPIRED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Your session has expired. Please sign in again.",
)


def _cookie_options() -> dict:
    return {
        "path": settings.refresh_cookie_path,
        "secure": settings.refresh_cookie_is_secure,
        "httponly": True,
        "samesite": settings.refresh_cookie_samesite,
    }


def _set_refresh_cookie(response: Response, tokens: IssuedTokens) -> None:
    # Without max_age the browser drops the cookie when it closes ("remember me" off).
    max_age = settings.refresh_token_expire_days * 24 * 60 * 60 if tokens.remember else None
    response.set_cookie(
        settings.refresh_cookie_name, tokens.refresh_token, max_age=max_age, **_cookie_options()
    )


def _access_token(tokens: IssuedTokens) -> AccessTokenResponse:
    return AccessTokenResponse(access_token=tokens.access_token, expires_in=tokens.expires_in)


def _signed_in(response: Response, user: User, tokens: IssuedTokens) -> AuthResponse:
    _set_refresh_cookie(response, tokens)
    return AuthResponse(user=UserResponse.model_validate(user), tokens=_access_token(tokens))


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account and sign in",
)
def register(payload: RegisterRequest, response: Response, service: AuthServiceDep) -> AuthResponse:
    try:
        user = service.register(
            email=payload.email,
            password=payload.password,
            roles=payload.roles,
            creator_profile=payload.creator_profile,
            brand_profile=payload.brand_profile,
        )
    except EmailAlreadyRegisteredError as exc:
        # 409 rather than 400: the request was well formed, it conflicts with
        # existing state. The client shows this against the email field.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc

    # A new account gets a browser-session cookie; "remember me" is a sign-in choice.
    return _signed_in(response, user, service.issue_tokens(user, remember=False))


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="Exchange credentials for an access token",
)
def login(payload: LoginRequest, response: Response, service: AuthServiceDep) -> AuthResponse:
    try:
        user = service.authenticate(email=payload.email, password=payload.password)
    except InvalidCredentialsError as exc:
        raise _INVALID_CREDENTIALS from exc
    except InactiveUserError as exc:
        raise _INACTIVE from exc

    return _signed_in(response, user, service.issue_tokens(user, remember=payload.remember))


@router.post(
    "/refresh",
    response_model=AccessTokenResponse,
    summary="Exchange the refresh cookie for a new access token",
)
def refresh(
    response: Response, service: AuthServiceDep, refresh_token: RefreshCookie = None
) -> AccessTokenResponse:
    if not refresh_token:
        raise _SESSION_EXPIRED
    try:
        _user, tokens = service.refresh(refresh_token)
    except InvalidRefreshTokenError as exc:
        raise _SESSION_EXPIRED from exc
    except InactiveUserError as exc:
        raise _INACTIVE from exc

    _set_refresh_cookie(response, tokens)
    return _access_token(tokens)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Sign out",
)
def logout(response: Response) -> MessageResponse:
    """Clear the refresh cookie.

    No access token is required: the page cannot delete an httpOnly cookie itself,
    so a user whose access token has already expired must still be able to sign out.
    Tokens are stateless, so a copy of the refresh token taken before sign-out
    stays valid until it expires; real revocation needs a ``revoked_tokens`` table
    keyed on ``jti``.
    """
    response.delete_cookie(settings.refresh_cookie_name, **_cookie_options())
    return MessageResponse(detail="Signed out")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="The signed-in user",
)
def read_current_user(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)
