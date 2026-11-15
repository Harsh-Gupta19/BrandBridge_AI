"""Dependency-free caption report file helpers shared by CPU workflows."""

from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path
from typing import Any


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def spreadsheet_safe(value: Any) -> Any:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def csv_text(rows: list[dict[str, Any]]) -> str:
    stream = io.StringIO(newline="")
    if not rows:
        return ""
    fields = list(dict.fromkeys(k for row in rows for k in row))
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: spreadsheet_safe(v) for k, v in row.items()})
    return stream.getvalue()
