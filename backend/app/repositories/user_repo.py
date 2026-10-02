"""Repository for users and user_roles.

Layer rule (Build Manual §3.1): the only place SQL is written; never commits and
never calls another repository or a service.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.enums import UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow


def normalize_email(email: str) -> str:
    return email.strip().lower()


class UserRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_id(self, user_id: UUID) -> User | None:
        stmt = select(User).options(selectinload(User.roles)).where(User.id == user_id)
        return self._db.execute(stmt).scalar_one_or_none()

    def get_by_email(self, email: str) -> User | None:
        """Look up by email, case-insensitively.

        Emails are stored lower-cased by ``create``, so normalising the input is
        enough for an exact match.
        """
        stmt = (
            select(User)
            .options(selectinload(User.roles))
            .where(User.email == normalize_email(email))
        )
        return self._db.execute(stmt).scalar_one_or_none()

    def email_exists(self, email: str) -> bool:
        return self.get_by_email(email) is not None

    def create(self, *, email: str, hashed_password: str, role: UserRole) -> User:
        """Add a user with one activated role. Flushes; the caller commits."""
        user = User(
            email=normalize_email(email),
            hashed_password=hashed_password,
            is_active=True,
            roles=[UserRoleRow(role=role)],
        )
        self._db.add(user)
        self._db.flush()  # populate generated ids without committing
        return user
