"""Authentication endpoints.

POST /api/v1/auth/register   create an account and sign in
POST /api/v1/auth/login      exchange credentials for a token pair
POST /api/v1/auth/refresh    exchange a refresh token for a new pair
POST /api/v1/auth/logout     client-side token disposal (see note below)
GET  /api/v1/auth/me         the signed-in user
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, IdentityServiceDep
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
    UserResponse,
)
from app.services.identity import (
    EmailAlreadyRegisteredError,
    InactiveUserError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
)

router = APIRouter(prefix="/auth", tags=["auth"])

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


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account and sign in",
)
def register(payload: RegisterRequest, service: IdentityServiceDep) -> AuthResponse:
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

    return AuthResponse(
        user=UserResponse.model_validate(user),
        tokens=service.issue_tokens(user),
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="Exchange credentials for a token pair",
)
def login(payload: LoginRequest, service: IdentityServiceDep) -> AuthResponse:
    try:
        user = service.authenticate(email=payload.email, password=payload.password)
    except InvalidCredentialsError as exc:
        raise _INVALID_CREDENTIALS from exc
    except InactiveUserError as exc:
        raise _INACTIVE from exc

    return AuthResponse(
        user=UserResponse.model_validate(user),
        tokens=service.issue_tokens(user),
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    summary="Exchange a refresh token for a new pair",
)
def refresh(payload: RefreshRequest, service: IdentityServiceDep) -> TokenPairResponse:
    try:
        _user, tokens = service.refresh(payload.refresh_token)
    except InvalidRefreshTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has expired. Please sign in again.",
        ) from exc
    except InactiveUserError as exc:
        raise _INACTIVE from exc

    return tokens


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Sign out",
)
def logout(_user: CurrentUser) -> MessageResponse:
    """Acknowledge a sign-out.

    Tokens are stateless in this slice, so the server cannot invalidate the
    refresh token the client is holding; the client discards both tokens and
    they expire on their own. This endpoint exists so the client has one call to
    make, and so that adding real revocation later does not change the contract.
    """
    return MessageResponse(detail="Signed out")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="The signed-in user",
)
def read_current_user(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)
