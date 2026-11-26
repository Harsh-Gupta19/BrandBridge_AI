"""Pseudonymous creator ids: HMAC-SHA256 of the creator id with a local secret salt.

The salt lives outside the repository and outside Drive (default
``~/.config/brandbridge/content_understanding_salt``, or ``BB_CU_SALT_FILE``). The same
salt always gives the same ids, so exports stay joinable; without it the ids cannot be
linked back to creators.
"""

import hashlib
import hmac
import os
import secrets
from pathlib import Path

DEFAULT_SALT_FILE = Path.home() / ".config" / "brandbridge" / "content_understanding_salt"
PREFIX = "c_"


def salt_path() -> Path:
    return Path(os.environ.get("BB_CU_SALT_FILE", DEFAULT_SALT_FILE)).expanduser()


def load_or_create_salt(path: Path | None = None) -> bytes:
    path = path or salt_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    value = path.read_text().strip()
    if len(value) < 32:
        raise ValueError("Salt file is too short")
    return value.encode()


def pseudonymise(creator_id: object, salt: bytes) -> str:
    digest = hmac.new(salt, str(creator_id).encode(), hashlib.sha256).hexdigest()
    return PREFIX + digest[:16]
