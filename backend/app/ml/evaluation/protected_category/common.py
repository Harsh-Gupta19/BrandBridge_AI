"""Versioned private outputs, identities and append-only exposure records."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.ml.inference.category_files import csv_text as csv_text
from app.ml.inference.category_files import file_hash
from app.ml.inference.colab_batch.persistence import json_verified, read_json, write_verified

ROOT = Path(__file__).resolve().parents[5]


def now():
    return datetime.now(UTC).isoformat()


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def directory(root: Path, kind: str):
    root = root.expanduser().resolve()
    if root.is_relative_to(ROOT) and not root.is_relative_to(
        ROOT / "experiments/category_classification/outputs"
    ):
        raise ValueError(
            "Private outputs must be in ignored experiment outputs or outside repository"
        )
    path = root / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + kind + "_" + uuid.uuid4().hex[:8]
    )
    path.mkdir(parents=True, exist_ok=False, mode=0o700)
    return path


def exposure(
    root, cohort, purpose, *, labels=False, predictions=False, results=False, details=None
):
    path = Path(root) / "exposure_events"
    path.mkdir(parents=True, exist_ok=True)
    record = {
        "cohort": cohort,
        "purpose": purpose,
        "labels_exposed": labels,
        "predictions_exposed": predictions,
        "results_exposed": results,
        "timestamp": now(),
        "details": details or {},
    }
    json_verified(path / (uuid.uuid4().hex + ".json"), record)
    return record


def seal(path: Path):
    record = {
        str(p.relative_to(path)): file_hash(p)
        for p in path.rglob("*")
        if p.is_file() and p.name not in {"COMPLETE", "checksums.json"}
    }
    json_verified(path / "checksums.json", record)
    write_verified(
        path / "COMPLETE",
        "Files verified; inspect readiness, this is not permission for inference\n",
    )


def verify_seal(path):
    if not (path / "COMPLETE").is_file():
        raise ValueError("Incomplete package")
    for name, sha in read_json(path / "checksums.json").items():
        file = (path / name).resolve()
        if not file.is_relative_to(path.resolve()) or not file.is_file() or file_hash(file) != sha:
            raise ValueError("Package checksum mismatch: " + name)
