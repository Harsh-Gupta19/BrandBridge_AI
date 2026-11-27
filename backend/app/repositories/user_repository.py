"""Repository for users and user_roles.

Layer rule: repositories own SQL; they do not commit or call other layers.
never calls another repository or a service.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.brand_profile import BrandProfile
from app.models.creator_profile import CreatorProfile
from app.models.enums import UserRole
from app.models.user import User
from app.models.user_role import UserRoleRow
from app.schemas.auth import BrandRegistrationProfile, CreatorRegistrationProfile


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

    def set_active_role(self, user: User, role: UserRole) -> None:
        """Store the role last chosen in the role switcher, in the caller's transaction."""
        user.active_role = role.value
        self._db.flush()

    def email_exists(self, email: str) -> bool:
        return self.get_by_email(email) is not None

    def create(
        self,
        *,
        email: str,
        hashed_password: str,
        roles: list[UserRole],
        creator_profile: CreatorRegistrationProfile | None = None,
        brand_profile: BrandRegistrationProfile | None = None,
    ) -> User:
        """Add an account, selected roles and profiles in the caller's transaction."""
        user = User(
            email=normalize_email(email),
            hashed_password=hashed_password,
            is_active=True,
            roles=[UserRoleRow(role=role) for role in roles],
        )
        if creator_profile is not None:
            user.creator_profile = CreatorProfile(**creator_profile.model_dump())
        if brand_profile is not None:
            user.brand_profile = BrandProfile(**brand_profile.model_dump())
        self._db.add(user)
        self._db.flush()  # populate generated ids without committing
        return user
