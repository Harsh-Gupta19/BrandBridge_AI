from __future__ import annotations

import secrets
import time
from dataclasses import dataclass


@dataclass
class OAuthState:
    provider: str
    handle: str | None
    channel_id: str | None
    created_at: float


_STORE: dict[str, OAuthState] = {}


def create_state(
    provider: str,
    *,
    handle: str | None = None,
    channel_id: str | None = None,
) -> str:
    token = secrets.token_urlsafe(32)
    _STORE[token] = OAuthState(
        provider=provider,
        handle=handle,
        channel_id=channel_id,
        created_at=time.time(),
    )
    return token


def consume_state(token: str, ttl_seconds: int) -> OAuthState | None:
    item = _STORE.pop(token, None)
    if item is None:
        return None
    if time.time() - item.created_at > ttl_seconds:
        return None
    return item
