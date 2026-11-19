"""Read only an explicit training package, verify checksums before loading rows."""

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

from .schema import HEADS, normalize_legacy, schema


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            result.update(block)
    return result.hexdigest()


def verify_package(root):
    root = Path(root).resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    declared = set(manifest["files"]) | {"manifest.json"}
    actual = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
    if actual != declared:
        raise ValueError("unexpected/missing package files")
    for name, info in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or path.is_symlink():
            raise ValueError("unsafe manifest path")
        if digest(path) != info["sha256"] or path.stat().st_size != info["bytes"]:
            raise ValueError("package checksum mismatch: " + name)
    return manifest


def read_partition(root, split):
    if split not in ("train", "validation"):
        raise ValueError("training reader accepts train/validation only")
    verify_package(root)
    table = pq.read_table(Path(root) / (split + ".parquet"))
    if not table.schema.equals(schema(), check_metadata=True):
        raise ValueError("canonical Parquet schema mismatch")
    for batch in table.to_batches(max_chunksize=1024):
        for row in batch.to_pylist():
            if row["split"] != split:
                raise ValueError("partition membership mismatch")
            if split != "train" and any(row[h + "_train_eligible"] for h in HEADS):
                raise ValueError("held-out training leakage")
            yield row


def read_legacy_records(records):
    """Explicit formatting adapter; never a fallback to a different data source."""
    for row in records:
        yield normalize_legacy(row)
