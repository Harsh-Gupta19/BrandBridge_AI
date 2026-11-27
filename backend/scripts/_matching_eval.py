"""Shared plumbing for scripts/evaluate_matching.py and scripts/train_matching_weights.py."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import app.models  # noqa: F401  (registers every mapper)
from scripts.content_intelligence import connection_session

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SPLITS_FILE = REPO_ROOT / ".local" / "freeze_v2_data" / "splits" / "splits_v1.json"
DEFAULT_OUT = REPO_ROOT / ".local" / "evidence" / "matching_v3" / "phase9"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def database_target() -> tuple[str | None, int | None, str]:
    """(host, port, /database) of DATABASE_URL, without the credentials."""
    from app.core.config import get_settings

    parts = urlsplit(get_settings().database_url.replace("postgresql+psycopg://",
                                                         "postgresql://", 1))
    return parts.hostname, parts.port, parts.path


@dataclass
class Deps:
    session: Callable[..., Any] = connection_session
    input: Callable[[str], str] = input
    isatty: Callable[[], bool] = lambda: sys.stdin.isatty()
    out: Callable[[str], None] = print
    target: Callable[[], tuple] = database_target


def held_out_creators(path: Path) -> set[str]:
    """The held-out (test-only) creators of the freeze split, from the SHA-checked file."""
    from app.ml.brand_split import load

    return {str(c) for c in load(path).test_only_creators}


def confirm(deps: Deps, phrase: str, report: dict[str, Any]) -> bool:
    """--apply: a local database only, an interactive terminal and the typed phrase."""
    host, port, path = deps.target()
    report["target"] = f"{host}:{port}{path}"
    if host not in LOCAL_HOSTS:
        report["refused"] = "--apply writes only to a local database (the LOCAL COPY)"
        return False
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return False
    if deps.input(f"Type '{phrase}' to continue: ").strip() != phrase:
        report["refused"] = "confirmation did not match; nothing written"
        return False
    return True


def write_json(path: Path, data: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    return str(path)


def exit_code(result: dict[str, Any]) -> int:
    return 1 if result.get("refused") else 0
