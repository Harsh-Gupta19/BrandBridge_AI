from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import STATE_FILE

STATE_TTL_MINUTES = 15


def _read() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {}

    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write(data: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def create_state(provider: str, payload: dict[str, Any]) -> str:
    state = secrets.token_urlsafe(32)

    data = _read()
    data[state] = {
        "provider": provider,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    _write(data)

    return state


def consume_state(state: str, provider: str) -> dict[str, Any]:
    data = _read()
    record = data.pop(state, None)
    _write(data)

    if not record or record.get("provider") != provider:
        raise ValueError("Invalid OAuth state.")

    created_at = datetime.fromisoformat(record["created_at"])

    if datetime.now(timezone.utc) - created_at > timedelta(
        minutes=STATE_TTL_MINUTES
    ):
        raise ValueError("OAuth state expired.")

    return record["payload"]
