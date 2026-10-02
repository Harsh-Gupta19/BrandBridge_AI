"""Shared FastAPI dependencies.

``get_current_user`` is the one most of the product will use. It is deliberately
cheap: the access token already carries the user id, email and role, so the
common path does one database read to confirm the account still exists, is
active, and to load its current roles.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import InvalidTokenError, decode_token
from app.database.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.services.identity import IdentityService

bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]

_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_identity_service(db: DbSession) -> IdentityService:
    return IdentityService(db)


IdentityServiceDep = Annotated[IdentityService, Depends(get_identity_service)]


def get_current_user(credentials: Credentials, service: IdentityServiceDep) -> User:
    if credentials is None or not credentials.credentials:
        raise _UNAUTHENTICATED

    try:
        payload = decode_token(credentials.credentials, expected_type="access")
        user_id = UUID(payload["sub"])
    except (InvalidTokenError, KeyError, ValueError) as exc:
        raise _UNAUTHENTICATED from exc

    user = service.get_user(user_id)
    if user is None:
        raise _UNAUTHENTICATED
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated",
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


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
