"""Private session data, inert spreadsheet exports, and separate exploratory reviews."""

from __future__ import annotations

import csv
import io
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    atomic_json,
)
from app.ml.training.category_classification.config import digest, private_directory

MAX_FILE_BYTES = int(os.environ.get("BB_CONSOLE_MAX_FILE_BYTES", str(2 * 1024 * 1024)))
MAX_ROWS = int(os.environ.get("BB_CONSOLE_MAX_ROWS", "500"))
if not 1 <= MAX_ROWS <= 500 or not 1 <= MAX_FILE_BYTES <= 2 * 1024 * 1024:
    raise ValueError("Console limits must stay within 500 rows and 2 MB")
MAX_CAPTION_LENGTH = 20000


def spreadsheet_safe(value: Any) -> Any:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def csv_text(rows: list[dict[str, Any]]) -> str:
    stream = io.StringIO(newline="")
    if not rows:
        return ""
    fields = list(dict.fromkeys(k for r in rows for k in r))
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: spreadsheet_safe(v) for k, v in row.items()})
    return stream.getvalue()


def parse_csv(text: str, caption_column: str, user_id_column: str | None) -> list[dict[str, Any]]:
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError(f"CSV exceeds the configured {MAX_FILE_BYTES} byte limit")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("CSV needs unique column headers")
    if caption_column not in reader.fieldnames:
        raise ValueError("Select an existing caption column")
    if user_id_column and user_id_column not in reader.fieldnames:
        raise ValueError("Select an existing ID column")
    rows = []
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise ValueError(f"CSV exceeds the configured {MAX_ROWS} row limit")
        caption = row.get(caption_column) or ""
        if len(caption) > MAX_CAPTION_LENGTH:
            raise ValueError("A caption exceeds 20,000 characters")
        rows.append(
            {
                "position": i,
                "user_id": row.get(user_id_column) if user_id_column else None,
                "caption": caption,
            }
        )
    if not rows:
        raise ValueError("CSV has no data rows")
    return rows


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def directory(self, session_id: str) -> Path:
        try:
            if str(uuid.UUID(session_id)) != session_id:
                raise ValueError
        except ValueError as error:
            raise ValueError("Invalid session ID") from error
        path = self.root / session_id
        if not path.is_dir():
            raise ValueError("Session not found")
        return path

    def create(self, rows: list[dict[str, Any]], metadata: dict[str, Any]) -> str:
        key = str(uuid.uuid4())
        path = self.root / key
        private_directory(path)
        for row in rows:
            row["row_id"] = f"{key}:{row['position']:06d}"
            row["caption_sha256"] = digest(row["caption"])
        atomic_json(path / "inputs.json", rows)
        atomic_json(
            path / "session.json",
            {
                "session_id": key,
                "created_utc": datetime.now(UTC).isoformat(),
                "status": "queued",
                "rows": len(rows),
                **metadata,
            },
        )
        return key

    def metadata(self, key: str) -> dict[str, Any]:
        return json.loads((self.directory(key) / "session.json").read_text())

    def update(self, key: str, **values: Any) -> None:
        metadata = self.metadata(key)
        metadata.update(values)
        atomic_json(self.directory(key) / "session.json", metadata)

    def predictions(self, key: str) -> list[dict[str, Any]]:
        rows = []
        for path in sorted(self.directory(key).glob("candidate_*.jsonl")):
            with path.open() as stream:
                for line in stream:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue  # Interrupted final append is not a completed result.
        unique = {}
        for row in rows:
            unique.setdefault((row["row_id"], row["candidate_id"]), row)
        return sorted(unique.values(), key=lambda r: (r["row_position"], r["candidate_position"]))

    def reviews(self, key: str) -> list[dict[str, Any]]:
        return [
            json.loads(p.read_text())
            for p in sorted((self.directory(key) / "reviews").glob("*.json"))
        ]

    def save_review(self, key: str, review: dict[str, Any]) -> dict[str, Any]:
        rows = json.loads((self.directory(key) / "inputs.json").read_text())
        row = next((r for r in rows if r["row_id"] == review["row_id"]), None)
        if row is None:
            raise ValueError("Review row does not belong to this session")
        record = {
            "review_id": str(uuid.uuid4()),
            "session_id": key,
            "caption_sha256": row["caption_sha256"],
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "prediction_reference": "session candidate result files / row_id",
            **review,
        }
        folder = self.directory(key) / "reviews"
        folder.mkdir(exist_ok=True, mode=0o700)
        atomic_json(folder / (record["review_id"] + ".json"), record)
        return record
