"""Request and response schemas for the auth endpoints.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from app.models.enums import UserRole

# Roles a person may choose for themselves at sign-up. ADMIN is deliberately
# excluded: it is granted out of band, never self-selected.
SELF_SERVICE_ROLES = {UserRole.CREATOR, UserRole.BRAND}

_HAS_LETTER = re.compile(r"[A-Za-z]")
_HAS_DIGIT = re.compile(r"\d")


class CreatorRegistrationProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    display_name: str = Field(min_length=1, max_length=255)
    bio: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=120)


class BrandRegistrationProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    brand_name: str = Field(min_length=1, max_length=255)
    industry: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=5000)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: UserRole | None = Field(default=None, description="Legacy single-role registration.")
    roles: list[UserRole] = Field(default_factory=list, max_length=2)
    creator_profile: CreatorRegistrationProfile | None = None
    brand_profile: BrandRegistrationProfile | None = None
    accepted_terms: StrictBool = Field(
        description="Must be true. The checkbox on the sign-up form maps to this.",
    )

    @field_validator("password")
    @classmethod
    def password_is_strong_enough(cls, value: str) -> str:
        """Mirror of the zod rule in frontend/src/pages/register (keep both in step).

        Client-side validation is a convenience; the client can be bypassed.
        """
        if not _HAS_LETTER.search(value):
            raise ValueError("Password must contain at least one letter")
        if not _HAS_DIGIT.search(value):
            raise ValueError("Password must contain at least one number")
        return value

    @field_validator("role")
    @classmethod
    def role_is_self_selectable(cls, value: UserRole | None) -> UserRole | None:
        if value is not None and value not in SELF_SERVICE_ROLES:
            raise ValueError("Role must be CREATOR or BRAND")
        return value

    @model_validator(mode="after")
    def validate_profiles_and_roles(self) -> RegisterRequest:
        legacy = self.role is not None
        if legacy:
            if self.roles:
                raise ValueError("Provide roles or the legacy role, not both")
            self.roles = [self.role]
        if not self.roles or any(role not in SELF_SERVICE_ROLES for role in self.roles):
            raise ValueError("Choose at least one role: CREATOR or BRAND")
        if len(set(self.roles)) != len(self.roles):
            raise ValueError("Roles must not contain duplicates")
        for role, profile in (
            (UserRole.CREATOR, self.creator_profile),
            (UserRole.BRAND, self.brand_profile),
        ):
            if profile is not None and role not in self.roles:
                raise ValueError(f"Profile details require the {role.value} role")
            if not legacy and role in self.roles and profile is None:
                raise ValueError(f"Profile details are required for {role.value}")
        return self

    @field_validator("accepted_terms")
    @classmethod
    def terms_must_be_accepted(cls, value: bool) -> bool:
        if not value:
            raise ValueError("You must accept the terms to create an account")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)
    remember: bool = Field(
        default=True,
        description="Keep the refresh cookie after the browser closes.",
    )


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    roles: list[UserRole]
    is_active: bool

    @field_validator("roles", mode="before")
    @classmethod
    def roles_from_memberships(cls, value: Any) -> list[Any]:
        """Accept plain role values or ORM membership rows (anything with ``.role``)."""
        return sorted(getattr(item, "role", item) for item in value)


class RoleProfileSummary(BaseModel):
    """One held role's profile, as the role switcher shows it (v9 A03)."""

    role: UserRole
    # None while that role's profile hasn't been created yet.
    profile_id: UUID | None
    display_name: str | None
    initials: str
    status: str | None
    completeness: float = Field(ge=0, le=1)
    publish_threshold: float = Field(ge=0, le=1)
    setup_step: str | None


class MeResponse(UserResponse):
    """GET /auth/me and PUT /auth/me/active-role: the user, the active role and one summary
    per held CREATOR / BRAND role. Register, login and refresh keep returning UserResponse."""

    active_role: UserRole | None
    profiles: list[RoleProfileSummary]


class ActiveRoleUpdate(BaseModel):
    """Body of PUT /auth/me/active-role. Only CREATOR or BRAND; anything else is a 422."""

    model_config = ConfigDict(extra="forbid")

    role: Literal[UserRole.CREATOR, UserRole.BRAND]


class AccessTokenResponse(BaseModel):
    """The access token only. The refresh token is set as an httpOnly cookie."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access-token lifetime in seconds.")


class AuthResponse(BaseModel):
    """What /auth/register and /auth/login return: the user and an access token."""

    user: UserResponse
    tokens: AccessTokenResponse


class MessageResponse(BaseModel):
    detail: str
