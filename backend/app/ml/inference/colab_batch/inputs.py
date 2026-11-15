"""Strict text CSV parsing and source-byte/parsed-position row identities."""

from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from pydantic import Field, model_validator

from app.ml.inference.colab_readiness.config import ReadinessConfig


class BatchConfig(ReadinessConfig):
    input_csv: str
    encoding: str = "utf-8-sig"
    caption_column: str = "caption"
    id_column: str | None = None
    metadata_columns: list[str] = Field(default_factory=list)
    row_limit: int | None = Field(default=100, ge=1)
    purpose: str = "exploratory"
    batch_size: int = Field(default=1, ge=1, le=128)
    persistence_chunk_size: int = Field(default=25, ge=1, le=1000)
    readiness_runs: dict[str, str] = Field(default_factory=dict)
    resume_run: str | None = None
    retry_failed: bool = False
    max_input_bytes: int = Field(default=50 * 1024**2, ge=1)
    max_input_rows: int = Field(default=100000, ge=1)

    @model_validator(mode="after")
    def exploratory_only(self):
        if self.purpose != "exploratory":
            raise ValueError(
                "Only exploratory inputs are permitted; reserved Test inputs are prohibited"
            )
        if len(set(self.metadata_columns)) != len(self.metadata_columns):
            raise ValueError("Choose unique metadata columns")
        if not set(self.candidate_ids) <= set(self.readiness_runs):
            raise ValueError(
                "Provide an explicit successful readiness run for each selected candidate"
            )
        return self


def load_input(config: BatchConfig) -> tuple[list[dict], dict]:
    path = Path(config.input_csv).expanduser()
    if path.stem.lower() in {"test", "test_only", "reserved_test", "pair_labels"} or any(
        part.lower() in {"test", "test_only", "reserved_test"} for part in path.parts
    ):
        raise ValueError("Input path explicitly identifies reserved Test data")
    if path.stat().st_size > config.max_input_bytes:
        raise ValueError("Input exceeds configured byte limit")
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode(config.encoding)
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        columns = next(reader)
        if not columns or len(columns) != len(set(columns)) or any(not c for c in columns):
            raise ValueError("CSV needs unique non-empty headers")
        selected = [config.caption_column, *config.metadata_columns]
        if config.id_column:
            selected.append(config.id_column)
        if not set(selected) <= set(columns):
            raise ValueError(f"Unknown selected CSV columns; available: {columns}")
        rows = []
        total = 0
        for position, values in enumerate(reader):
            total += 1
            if total > config.max_input_rows:
                raise ValueError("Input exceeds configured parsed-row limit")
            if len(values) != len(columns):
                raise ValueError(
                    f"Malformed CSV data row {position}: field count differs from header"
                )
            source = dict(zip(columns, values, strict=True))
            if any(
                source.get(k, "").strip().lower()
                in {"test", "test_only", "reserved_test", "reserved test"}
                for k in ["purpose", "dataset_purpose", "split", "creator_role"]
            ):
                raise ValueError(f"Data row {position} explicitly marks reserved Test input")
            if config.row_limit is not None and position >= config.row_limit:
                continue
            caption = source[config.caption_column]
            rows.append(
                {
                    "row_id": f"{sha}:{position}",
                    "row_position": position,
                    "supplied_id": source[config.id_column] if config.id_column else None,
                    "caption": caption,
                    "caption_sha256": hashlib.sha256(caption.encode()).hexdigest(),
                    "metadata": {k: source[k] for k in config.metadata_columns},
                    "input_status": "skipped_blank" if not caption.strip() else "pending",
                }
            )
    except (csv.Error, UnicodeError, StopIteration) as error:
        raise ValueError(f"Cannot parse CSV with encoding {config.encoding}: {error}") from error
    if not rows:
        raise ValueError("CSV has no selected data rows")
    return rows, {
        "source_path": str(path),
        "source_sha256": sha,
        "source_bytes": len(raw),
        "columns": columns,
        "total_rows": total,
        "selected_rows": len(rows),
        "blank_rows": sum(r["input_status"] == "skipped_blank" for r in rows),
        "row_ids": [r["row_id"] for r in rows],
        "purpose": "exploratory",
        "parsing": {
            "encoding": config.encoding,
            "caption_column": config.caption_column,
            "id_column": config.id_column,
            "metadata_columns": config.metadata_columns,
            "row_limit": config.row_limit,
            "csv_dialect": "excel",
            "keep_text": True,
        },
    }


def input_view(record: dict) -> dict:
    """Present initial eligibility separately from per-candidate execution progress.

    Historical snapshots/chunks keep their original fields for integrity/resume.
    Only the consolidated/report view renames the initial validation state.
    """
    row = dict(record)
    initial = row.pop("input_status", None)
    if initial is not None:
        row["input_validation_status"] = {
            "pending": "valid_caption",
            "skipped_blank": "skipped_blank",
        }[initial]
    return row
