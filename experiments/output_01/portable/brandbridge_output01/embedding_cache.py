"""Checksummed local atomic files and verified remote publication, marker last."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path

import numpy as np

from .reader import digest


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    with temp.open("w") as f:
        f.write(canonical(value) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def atomic_npy(path, vectors):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    with temp.open("wb") as f:
        np.save(f, vectors, allow_pickle=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def publish(local, remote):
    """Drive rename isn't assumed transactional: readback hashes and markers govern."""
    local, remote = Path(local), Path(remote)
    remote.parent.mkdir(parents=True, exist_ok=True)
    temp = remote.with_name(remote.name + ".partial_" + uuid.uuid4().hex)
    shutil.copyfile(local, temp)
    expected = digest(local)
    if digest(temp) != expected:
        raise OSError("remote partial copy checksum mismatch")
    os.replace(temp, remote)
    if digest(remote) != expected:
        raise OSError("remote readback checksum mismatch")
    return {"sha256": expected, "bytes": remote.stat().st_size}


def validate_vectors(value, rows):
    if value.dtype != np.float32 or value.shape != (rows, 384):
        raise ValueError("embedding dtype/dimension/row mismatch")
    if not np.isfinite(value).all():
        raise ValueError("nonfinite embedding")
    if not np.allclose(np.linalg.norm(value, axis=1), 1, atol=1e-4):
        raise ValueError(
            "embedding not L2 unit-normalized; no fake zero inputs allowed"
        )


def completed_chunk(remote, expected):
    marker = remote.with_suffix(".complete.json")
    if not marker.exists():
        return None
    meta = json.loads(marker.read_text())
    if any(meta.get(k) != v for k, v in expected.items()):
        raise ValueError("chunk identity/order mismatch; refusing reuse")
    if not remote.is_file() or digest(remote) != meta["file"]["sha256"]:
        raise ValueError("completed chunk is corrupt; refusing silent reuse")
    value = np.load(remote, mmap_mode="r", allow_pickle=False)
    validate_vectors(value, expected["stop"] - expected["start"])
    return meta


def verify_completion(root, identity):
    root = Path(root)
    path = root / "complete.json"
    if not path.exists():
        return None
    meta = json.loads(path.read_text())
    if meta["identity"] != identity:
        raise ValueError("completed cache identity mismatch")
    for name, info in meta["files"].items():
        file = (root / name).resolve()
        if not file.is_relative_to(root.resolve()) or digest(file) != info["sha256"]:
            raise ValueError("completed cache artifact corruption")
    vectors = np.load(root / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    for start in range(0, len(vectors), 512):
        validate_vectors(vectors[start : start + 512], min(512, len(vectors) - start))
    if vectors.shape != (meta["rows"], 384):
        raise ValueError("completed cache row count mismatch")
    return meta


def atomic_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    with temporary.open("w") as stream:
        for row in rows:
            stream.write(canonical(row) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
