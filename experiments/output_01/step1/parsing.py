"""Strict source parsing, preserving unknown separately from reviewed empty."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def boolean(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
    raise ValueError("invalid boolean; expected true/false, yes/no, 1/0 or blank")


def post_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError("post_id must be a nonempty string without surrounding spaces")
    return value


def strings(value: Any, *, encoding: str, unique: bool = True) -> list[str] | None:
    if value is None or (encoding == "json" and value == ""):
        return None
    if encoding == "json":
        parsed = json.loads(value) if isinstance(value, str) else value
        if parsed is None:
            return None
        if not isinstance(parsed, list):
            raise ValueError("JSON label/hashtag field must be an array")
    elif not isinstance(value, str):
        raise ValueError("workbook list must be a string")
    elif not value:
        return []
    elif encoding == "pipe":
        if not value.startswith("|") or not value.endswith("|"):
            raise ValueError("tags must be pipe-wrapped")
        parsed = value[1:-1].split("|")
    elif encoding == "styles":
        parsed = value.split("; ")
        if any(";" in x for x in parsed):
            raise ValueError("editorial formats must be separated by '; '")
    else:
        raise ValueError("unsupported explicit list encoding")
    if any(not isinstance(x, str) or not x or x != x.strip() for x in parsed):
        raise ValueError(
            "list elements must be nonempty strings without surrounding spaces"
        )
    if encoding == "styles" and len(parsed) > 2:
        raise ValueError("more than two editorial formats")
    if unique and len(parsed) != len(set(parsed)):
        raise ValueError("duplicate list elements")
    return parsed


class UniqueJoin:
    """Detect both duplicate identical rows and conflicting duplicate records."""

    def __init__(self) -> None:
        self.rows: dict[str, str] = {}
        self.duplicates = 0
        self.conflicts = 0

    def add(self, record: dict[str, Any], id_column: str = "post_id") -> bool:
        ident = post_id(record.get(id_column))
        serial = hashlib.sha256(
            json.dumps(record, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        if ident in self.rows:
            self.duplicates += 1
            self.conflicts += int(self.rows[ident] != serial)
            return False
        self.rows[ident] = serial
        return True


def state(value: Any, assessed: bool) -> str:
    """Known-empty is not a single-label None class."""
    if value is not None and value != "" and value != []:
        return "known"
    return "known_empty" if assessed else "unknown"
