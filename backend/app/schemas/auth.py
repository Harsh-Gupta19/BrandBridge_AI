"""Request and response schemas for the auth endpoints.

Layer rule (Build Manual §3.1): must not import SQLAlchemy models.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, field_validator

from app.models.enums import UserRole

# Roles a person may choose for themselves at sign-up. ADMIN is deliberately
# excluded: it is granted out of band, never self-selected.
SELF_SERVICE_ROLES = {UserRole.CREATOR, UserRole.BRAND}

_HAS_LETTER = re.compile(r"[A-Za-z]")
_HAS_DIGIT = re.compile(r"\d")


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = Field(description="The first role for the account. More can be added later.")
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
    def role_is_self_selectable(cls, value: UserRole) -> UserRole:
        if value not in SELF_SERVICE_ROLES:
            raise ValueError("Role must be CREATOR or BRAND")
        return value

    @field_validator("accepted_terms")
    @classmethod
    def terms_must_be_accepted(cls, value: bool) -> bool:
        if not value:
            raise ValueError("You must accept the terms to create an account")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class RefreshRequest(BaseModel):
    refresh_token: str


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


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access-token lifetime in seconds.")


class AuthResponse(BaseModel):
    """What /auth/register and /auth/login return: the user and both tokens."""

    user: UserResponse
    tokens: TokenPairResponse


class MessageResponse(BaseModel):
    detail: str
