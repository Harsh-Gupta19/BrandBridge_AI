"""Password hashing and JWT issuing / verification.

New passwords use PBKDF2; legacy bcrypt records remain verifiable without database writes.

Design notes
------------
* Access tokens are short-lived (30 min) and carry the user id, email and roles,
  so that ``get_current_user`` can authorise most requests cheaply.
* Refresh tokens are long-lived (14 days), carry only the subject, a unique
  ``jti`` and the remember-me choice, are delivered only as an httpOnly cookie
  (never in a response body), and are marked ``typ="refresh"`` so a refresh
  token cannot be presented where an access token is expected (or the reverse).
* Refresh is **stateless**: there is no server-side token store, so
  ``POST /auth/logout`` cannot revoke a refresh token before it expires. When
  revocation is needed, add a ``revoked_tokens`` table keyed on ``jti`` and check
  it in ``decode_token``.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import bcrypt
import jwt
from jwt import InvalidTokenError

from app.core.config import settings

TokenType = Literal["access", "refresh"]


# --------------------------------------------------------------------------- #
# Passwords                                                                     #
# --------------------------------------------------------------------------- #


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    iterations = 210_000
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    )
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        # Legacy Supabase seed accounts; successful login never rewrites their hashes.
        try:
            encoded = password.encode("utf-8")
            return len(encoded) <= 72 and bcrypt.checkpw(encoded, password_hash.encode("ascii"))
        except (ValueError, UnicodeError):
            return False
    try:
        algorithm, iterations_raw, salt, expected = password_hash.split("$", 3)
    except ValueError:
        return False

    if algorithm != "pbkdf2_sha256":
        return False

    iterations = int(iterations_raw)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    )
    return hmac.compare_digest(digest.hex(), expected)


# --------------------------------------------------------------------------- #
# Tokens                                                                        #
# --------------------------------------------------------------------------- #


def _create_token(
    subject: str,
    token_type: TokenType,
    expires_delta: timedelta,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    if extra_claims:
        payload.update(extra_claims)
    secret = settings.jwt_secret.get_secret_value()
    return jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)


def create_access_token(subject: str, *, email: str, roles: Iterable[str]) -> str:
    """Short-lived token sent as ``Authorization: Bearer <token>``."""
    return _create_token(
        subject,
        "access",
        timedelta(minutes=settings.access_token_expire_minutes),
        {"email": email, "roles": sorted(roles)},
    )


def create_refresh_token(subject: str, *, remember: bool) -> str:
    """Long-lived token used only against ``POST /auth/refresh``.

    ``rem`` records whether the cookie should outlive the browser session, so a
    rotated cookie keeps the choice made at sign-in.
    """
    return _create_token(
        subject,
        "refresh",
        timedelta(days=settings.refresh_token_expire_days),
        {"rem": remember},
    )


def decode_token(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    """Decode and validate a token.

    Raises ``InvalidTokenError`` when the signature is bad, the token has
    expired, or the ``typ`` claim does not match ``expected_type``.
    """
    secret = settings.jwt_secret.get_secret_value()
    payload = jwt.decode(token, secret, algorithms=[settings.jwt_algorithm])
    if payload.get("typ") != expected_type:
        raise InvalidTokenError(f"expected a {expected_type} token")
    if not payload.get("sub"):
        raise InvalidTokenError("token is missing a subject")
    return payload


__all__ = [
    "InvalidTokenError",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "hash_password",
    "verify_password",
]
