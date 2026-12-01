"""Shared FastAPI dependencies.

``get_current_user`` is the one most of the product will use. It is deliberately
cheap: the access token already carries the user id, email and role, so the
common path does one database read to confirm the account still exists, is
active, and to load its current roles.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import InvalidTokenError, decode_token
from app.database.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.observability.steps import step
from app.services.auth_service import AuthService
from app.services.profile_summary import SWITCHABLE_ROLES, stored_role

bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]

_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_auth_service(db: DbSession) -> AuthService:
    return AuthService(db)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def get_current_user(credentials: Credentials, service: AuthServiceDep) -> User:
    with step("auth"):  # HPC profiler: token check + one user read (no-op when off)
        return _current_user(credentials, service)


def _current_user(credentials: Credentials, service: AuthServiceDep) -> User:
    if credentials is None or not credentials.credentials:
        raise _UNAUTHENTICATED

    try:
        payload = decode_token(credentials.credentials, expected_type="access")
        user_id = UUID(payload["sub"])
    except (InvalidTokenError, KeyError, ValueError) as exc:
        raise _UNAUTHENTICATED from exc

    # Topic 8 E4c: end the read-only transaction only when the setting is on (the default call
    # stays get_user(user_id)).
    user = (service.get_user(user_id, end_read=True) if settings.perf_release_auth_connection
            else service.get_user(user_id))
    if user is None:
        raise _UNAUTHENTICATED
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated",
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_active_role(
    user: CurrentUser,
    header: Annotated[UserRole | None, Header(alias="X-Active-Role")] = None,
) -> UserRole | None:
    """The role this request acts in. The one place that reads ``X-Active-Role``.

    * Header sent: it must be a role the user holds, else 403. An unknown value is a 422.
    * No header: ``users.active_role`` if still held, else CREATOR if held, else BRAND if held,
      else None (an account with neither, e.g. ADMIN only).

    Membership only: each endpoint still decides which roles it serves (knowledge refuses
    ADMIN, for example). No profile or completeness read here, so no extra query per request;
    ``GET /auth/me`` (ProfileSummaryService) is where the furthest-along default lives, and the
    app sends that value as the header.
    """
    if header is not None:
        if not user.has_role(header):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="That role is not active on your account.",
            )
        return header
    stored = stored_role(user)
    if stored is not None:
        return stored
    for role in SWITCHABLE_ROLES:
        if user.has_role(role):
            return role
    return None


ActiveRole = Annotated[UserRole | None, Depends(get_active_role)]


def require_role(*roles: UserRole):
    """Dependency factory for role-gated routes. Passes if the user holds any of ``roles``.

    @router.get("/campaigns", dependencies=[Depends(require_role(UserRole.BRAND))])
    """

    def _guard(user: CurrentUser) -> User:
        if not any(user.has_role(role) for role in roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account does not have access to this resource",
            )
        return user

    return _guard
