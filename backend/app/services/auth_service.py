"""Authentication service: register, login, refresh and the current user.

Raises domain errors; the router turns them into HTTP responses. Nothing in here
imports FastAPI, so the rules can be unit-tested without a request.

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI imports.
transaction; no raw SQL, no fastapi import.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    InvalidTokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import BrandRegistrationProfile, CreatorRegistrationProfile


class AuthError(Exception):
    """Base class for auth failures the router knows how to translate."""


class EmailAlreadyRegisteredError(AuthError):
    pass


class InvalidCredentialsError(AuthError):
    pass


class InactiveUserError(AuthError):
    pass


class InvalidRefreshTokenError(AuthError):
    pass


@dataclass(frozen=True)
class IssuedTokens:
    """A fresh token pair. The router puts ``refresh_token`` in a cookie, never a body."""

    access_token: str
    refresh_token: str
    expires_in: int
    remember: bool


class AuthService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    # ----------------------------------------------------------------- #
    # Commands                                                           #
    # ----------------------------------------------------------------- #

    def register(
        self,
        *,
        email: str,
        password: str,
        roles: list[UserRole],
        creator_profile: CreatorRegistrationProfile | None = None,
        brand_profile: BrandRegistrationProfile | None = None,
    ) -> User:
        if self._users.email_exists(email):
            raise EmailAlreadyRegisteredError(email)

        try:
            user = self._users.create(
                email=email,
                hashed_password=hash_password(password),
                roles=roles,
                creator_profile=creator_profile,
                brand_profile=brand_profile,
            )
            self._db.commit()
        except IntegrityError as exc:
            # Two sign-ups racing for the same address: the unique constraint wins.
            self._db.rollback()
            raise EmailAlreadyRegisteredError(email) from exc

        self._db.refresh(user)
        return user

    def authenticate(self, *, email: str, password: str) -> User:
        user = self._users.get_by_email(email)

        # Verify against a dummy hash when the user does not exist, so a missing
        # account and a wrong password take roughly the same time. A fast
        # "no such user" reply is an account-enumeration oracle.
        if user is None:
            verify_password(password, _DUMMY_HASH)
            raise InvalidCredentialsError(email)

        if not verify_password(password, user.hashed_password):
            raise InvalidCredentialsError(email)

        if not user.is_active:
            raise InactiveUserError(email)

        return user

    def issue_tokens(self, user: User, *, remember: bool) -> IssuedTokens:
        return IssuedTokens(
            access_token=create_access_token(
                str(user.id),
                email=user.email,
                roles=[membership.role.value for membership in user.roles],
            ),
            refresh_token=create_refresh_token(str(user.id), remember=remember),
            expires_in=settings.access_token_expire_minutes * 60,
            remember=remember,
        )

    def refresh(self, refresh_token: str) -> tuple[User, IssuedTokens]:
        """Exchange a valid refresh token for a new pair.

        A new refresh token is issued alongside the access token, keeping the
        remember-me choice it was signed with. Previously issued tokens remain
        valid until expiry because this implementation is stateless.
        """
        try:
            payload = decode_token(refresh_token, expected_type="refresh")
            user_id = UUID(payload["sub"])
        except (InvalidTokenError, KeyError, ValueError) as exc:
            raise InvalidRefreshTokenError(str(exc)) from exc

        user = self._users.get_by_id(user_id)
        if user is None:
            raise InvalidRefreshTokenError("user no longer exists")
        if not user.is_active:
            raise InactiveUserError(user.email)

        return user, self.issue_tokens(user, remember=bool(payload.get("rem")))

    # ----------------------------------------------------------------- #
    # Queries                                                            #
    # ----------------------------------------------------------------- #

    def get_user(self, user_id: UUID, *, end_read: bool = False) -> User | None:
        user = self._users.get_by_id(user_id)
        if end_read and user is not None:
            self._end_read_transaction(keep=user)
        return user

    def _end_read_transaction(self, *, keep: User) -> None:
        """Give the connection back to the pool without losing ``keep`` (Topic 8 E4c).

        A rollback ends the transaction and returns the connection, but it would also expire
        every loaded object, so the next access to the user would query again. Detaching the
        user (and its loaded roles) first leaves nothing to expire; re-adding it afterwards
        makes it persistent again with its loaded state, so lazy relationships still work.
        Skipped when the session holds changes that a rollback would discard.
        """
        if self._db.new or self._db.dirty or self._db.deleted:
            return
        self._db.expunge(keep)
        self._db.rollback()
        self._db.add(keep)


# A real pbkdf2 hash of a value nobody will guess, used only to burn the same CPU
# time as a genuine verification when the account does not exist.
_DUMMY_HASH = hash_password("bb-timing-equaliser-not-a-real-password")
