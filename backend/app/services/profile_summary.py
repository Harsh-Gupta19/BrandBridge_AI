"""Who am I right now: the active role and one profile summary per held role (A03).

``GET /auth/me`` returns ``MeResponse`` built here; ``PUT /auth/me/active-role`` stores the
choice in ``users.active_role`` (0019). The stored value is a preference only: every request
still sends ``X-Active-Role`` and ``deps.get_active_role`` checks it against ``user_roles``.

Completeness is worked out afresh by the creator and brand services (the same numbers as
``GET /creators/me`` and ``GET /brands/me``), never copied: the stored ``completeness_score``
columns can lag behind the profile. Nothing is read for a role the user doesn't hold.

Layer rule: services own the transaction; repositories hold the SQL and never commit.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models.enums import UserRole
from app.models.user import User
from app.repositories.brand_repo import BrandRepository
from app.repositories.creator_repo import CreatorRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import MeResponse, RoleProfileSummary, UserResponse
from app.services import brand_setup, creator_setup
from app.services.brand import BrandService
from app.services.creator import CreatorService

# The roles that have a profile and can be switched to. ADMIN is granted out of band.
SWITCHABLE_ROLES = (UserRole.CREATOR, UserRole.BRAND)  # order = the tie-break
PUBLISHED = "PUBLISHED"
NOT_STARTED = "NOT_STARTED"


class RoleNotHeldError(Exception):
    """The user asked for a role their account doesn't have."""


@dataclass(frozen=True)
class _Rank:
    published: bool
    completeness: float


def initials(name: str | None, fallback: str = "") -> str:
    """Up to two capital letters from the name's first words, else from ``fallback``."""
    words = [word for word in (name or "").split() if word[:1].isalnum()]
    letters = "".join(word[0] for word in words[:2]).upper()
    return letters or fallback[:1].upper()


def held_switchable(user: User) -> list[UserRole]:
    return [role for role in SWITCHABLE_ROLES if user.has_role(role)]


def stored_role(user: User) -> UserRole | None:
    """``users.active_role`` while the user still holds it, else None."""
    value = getattr(user, "active_role", None)  # stand-in users in tests may not have it
    if value is None:
        return None
    try:
        role = UserRole(value)
    except ValueError:
        return None
    return role if role in SWITCHABLE_ROLES and user.has_role(role) else None


def pick_default(ranks: dict[UserRole, _Rank]) -> UserRole | None:
    """Published before unpublished, then higher completeness; CREATOR before BRAND on a tie."""
    best: UserRole | None = None
    for role in SWITCHABLE_ROLES:  # a later role must beat the earlier one strictly
        if role not in ranks:
            continue
        rank = ranks[role]
        if best is None or (rank.published, rank.completeness) > (
            ranks[best].published,
            ranks[best].completeness,
        ):
            best = role
    return best


class ProfileSummaryService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._users = UserRepository(db)

    # ---- Queries ------------------------------------------------------------

    def summaries(self, user: User) -> list[RoleProfileSummary]:
        """One entry per held CREATOR / BRAND role, CREATOR first."""
        out: list[RoleProfileSummary] = []
        for role in held_switchable(user):
            out.append(self._creator(user) if role == UserRole.CREATOR else self._brand(user))
        return out

    def resolve_active_role(
        self, user: User, summaries: list[RoleProfileSummary] | None = None
    ) -> UserRole | None:
        """Where the user lands after sign-in or a refresh.

        1. ``users.active_role`` if still held; 2. the role whose profile is furthest along
        (published first, then higher completeness); 3. on a tie, CREATOR before BRAND.
        None when the user holds neither role (e.g. an ADMIN-only account).
        """
        stored = stored_role(user)
        if stored is not None:
            return stored
        if summaries is None:
            summaries = self.summaries(user)
        ranks = {
            s.role: _Rank(published=s.status == PUBLISHED, completeness=s.completeness)
            for s in summaries
        }
        return pick_default(ranks)

    def me(self, user: User) -> MeResponse:
        summaries = self.summaries(user)
        base = UserResponse.model_validate(user)
        return MeResponse(
            **base.model_dump(),
            active_role=self.resolve_active_role(user, summaries),
            profiles=summaries,
        )

    # ---- Commands -----------------------------------------------------------

    def set_active_role(self, user: User, role: UserRole) -> MeResponse:
        """Store ``role`` as the user's active role. Idempotent."""
        if role not in SWITCHABLE_ROLES or not user.has_role(role):
            raise RoleNotHeldError(role.value)
        try:
            if user.active_role != role.value:
                self._users.set_active_role(user, role)
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return self.me(user)

    # ---- Per role -----------------------------------------------------------

    def _creator(self, user: User) -> RoleProfileSummary:
        profile = CreatorRepository(self._db).get_by_user(user.id)
        if profile is None or profile.status == NOT_STARTED:
            return _not_started(UserRole.CREATOR, user, creator_setup.PUBLISH_THRESHOLD,
                                row=profile is not None,
                                name=profile.display_name if profile else None)
        score = CreatorService(self._db).completeness(profile).score
        return RoleProfileSummary(
            role=UserRole.CREATOR,
            profile_id=profile.id,
            display_name=profile.display_name or None,
            initials=initials(profile.display_name, user.email),
            status=profile.status,
            completeness=score,
            publish_threshold=creator_setup.PUBLISH_THRESHOLD,
            setup_step=profile.setup_step,
        )

    def _brand(self, user: User) -> RoleProfileSummary:
        profile = BrandRepository(self._db).get_by_user(user.id)
        # Like GET /brands/me: a profile made at registration counts as not started until its
        # first setup save.
        if profile is None or profile.status == NOT_STARTED:
            return _not_started(UserRole.BRAND, user, brand_setup.PUBLISH_THRESHOLD,
                                row=profile is not None,
                                name=profile.brand_name if profile else None)
        score = BrandService(self._db).completeness(profile).score
        return RoleProfileSummary(
            role=UserRole.BRAND,
            profile_id=profile.id,
            display_name=profile.brand_name or None,
            initials=initials(profile.brand_name, user.email),
            status=profile.status,
            completeness=score,
            publish_threshold=brand_setup.PUBLISH_THRESHOLD,
            setup_step=profile.setup_step,
        )


def _not_started(
    role: UserRole, user: User, threshold: float, *, row: bool = False, name: str | None = None
) -> RoleProfileSummary:
    """No profile row (status None), or a row still NOT_STARTED (status kept, name from
    registration kept): no id, 0 % complete, no step."""
    return RoleProfileSummary(
        role=role,
        profile_id=None,
        display_name=name or None,
        initials=initials(name, user.email),
        status=NOT_STARTED if row else None,
        completeness=0.0,
        publish_threshold=threshold,
        setup_step=None,
    )
