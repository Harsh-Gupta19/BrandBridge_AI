"""Write and read dataset_v1: train+validation in one Parquet file, test sealed in another.

The test file is read only with ``allow_test=True`` (the Phase 9 one-time test script).
Every read checks the file's SHA-256 against ``manifest.json``.
"""

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

TRAINVAL_FILE = "dataset_v1_trainval.parquet"
TEST_FILE = "dataset_v1_test.parquet"
MANIFEST_FILE = "manifest.json"


class SealedTestError(PermissionError):
    """The test split was requested without allow_test=True."""


class ManifestError(ValueError):
    """A dataset file does not match its manifest."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def split_parts(frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """The two files: train+validation, and the sealed test split."""
    return {
        TRAINVAL_FILE: frame[frame["split"].isin(["train", "validation"])],
        TEST_FILE: frame[frame["split"] == "test"],
    }


def frame_sha256(part: pd.DataFrame) -> str:
    """SHA-256 of a frame serialised exactly as write_dataset writes it (no file kept)."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "part.parquet"
        part.sort_values("post_id").reset_index(drop=True).to_parquet(path, index=False)
        return sha256_file(path)


def label_columns(frame: pd.DataFrame) -> list[str]:
    """post_id plus every label, field-state and mask-reason column."""
    from app.ml.training.content_understanding.dataset_rows import LABEL_COLUMNS

    cols = ["post_id"]
    for dim in LABEL_COLUMNS:
        cols += [dim, f"{dim}_state", f"{dim}_mask_reason"]
    return [c for c in cols if c in frame.columns]


def label_columns_sha256(part: pd.DataFrame) -> str:
    return frame_sha256(part[label_columns(part)])


def write_dataset(
    rows: list[dict[str, Any]], out_dir: Path, metadata: dict[str, Any]
) -> dict[str, Any]:
    """Write both Parquet files and manifest.json; return the manifest. Refuses to overwrite."""
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = [out_dir / TRAINVAL_FILE, out_dir / TEST_FILE, out_dir / MANIFEST_FILE]
    if any(p.exists() for p in targets):
        raise FileExistsError(f"{out_dir} already holds a dataset; write a new version instead")
    frame = pd.DataFrame(rows)
    parts = split_parts(frame)
    files = {}
    for name, part in parts.items():
        part = part.sort_values("post_id").reset_index(drop=True)
        part.to_parquet(out_dir / name, index=False)
        files[name] = {
            "sha256": sha256_file(out_dir / name),
            "rows": len(part),
            "rows_by_split": dict(Counter(part["split"])),
            "sealed": name == TEST_FILE,
            "label_columns_sha256": label_columns_sha256(part),
        }
    manifest = {**metadata, "files": files, "columns": list(frame.columns)}
    (out_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    return manifest


def read_manifest(data_dir: Path) -> dict[str, Any]:
    return json.loads((data_dir / MANIFEST_FILE).read_text())


def _checked(data_dir: Path, name: str, manifest: dict[str, Any]) -> pd.DataFrame:
    path = data_dir / name
    if sha256_file(path) != manifest["files"][name]["sha256"]:
        raise ManifestError(f"{name} does not match manifest.json")
    return pd.read_parquet(path)


def load_dataset(
    data_dir: Path,
    splits: tuple[str, ...] = ("train", "validation"),
    *,
    allow_test: bool = False,
) -> pd.DataFrame:
    """Load the requested splits. "test" needs allow_test=True (Phase 9 only)."""
    unknown = set(splits) - {"train", "validation", "test"}
    if unknown:
        raise ValueError(f"unknown split(s): {sorted(unknown)}")
    if "test" in splits and not allow_test:
        raise SealedTestError("The test split is sealed until the one-time Phase 9 test run")
    manifest = read_manifest(data_dir)
    frames = []
    if {"train", "validation"} & set(splits):
        trainval = _checked(data_dir, TRAINVAL_FILE, manifest)
        frames.append(trainval[trainval["split"].isin(splits)])
    if "test" in splits:
        frames.append(_checked(data_dir, TEST_FILE, manifest))
    return pd.concat(frames, ignore_index=True)


def exported_at_now() -> datetime:
    return datetime.now(UTC)
