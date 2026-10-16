from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class TokenEncryptionConfigurationError(RuntimeError):
    """The server token encryption key is missing or invalid."""


def _get_key() -> bytes:
    value = os.getenv("SOCIAL_TOKEN_ENCRYPTION_KEY")
    if not value:
        raise TokenEncryptionConfigurationError("SOCIAL_TOKEN_ENCRYPTION_KEY is not configured")
    try:
        key = base64.urlsafe_b64decode(value + "===")
    except Exception as exc:
        raise TokenEncryptionConfigurationError(
            "SOCIAL_TOKEN_ENCRYPTION_KEY must be URL-safe base64"
        ) from exc
    if len(key) != 32:
        raise TokenEncryptionConfigurationError(
            "SOCIAL_TOKEN_ENCRYPTION_KEY must decode to exactly 32 bytes"
        )
    return key


def encrypt_token(token: str | None) -> str | None:
    if not token:
        return None
    nonce = os.urandom(12)
    ciphertext = AESGCM(_get_key()).encrypt(nonce, token.encode("utf-8"), None)
    return (
        "aes256gcm:"
        + base64.urlsafe_b64encode(nonce).decode()
        + ":"
        + base64.urlsafe_b64encode(ciphertext).decode()
    )


def decrypt_token(value: str | None) -> str | None:
    if not value:
        return None
    if not value.startswith("aes256gcm:"):
        raise ValueError("Unsupported encrypted token format")
    _, nonce_b64, ciphertext_b64 = value.split(":", 2)
    plaintext = AESGCM(_get_key()).decrypt(
        base64.urlsafe_b64decode(nonce_b64),
        base64.urlsafe_b64decode(ciphertext_b64),
        None,
    )
    return plaintext.decode("utf-8")
