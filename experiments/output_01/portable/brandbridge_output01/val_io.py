"""Read-only manifests, unique validation artifacts and append-only event records."""

import csv
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .embedding_cache import atomic_json, canonical, publish
from .reader import digest


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def seal(root, metadata):
    root = Path(root)
    files = {
        str(p.relative_to(root)): {"sha256": digest(p), "bytes": p.stat().st_size}
        for p in sorted(root.rglob("*"))
        if p.is_file() and p != root / "manifest.json"
    }
    atomic_json(root / "manifest.json", {"metadata": metadata, "files": files})
    return digest(root / "manifest.json")


def verified(root):
    root = Path(root).resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    actual = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
    if actual != set(manifest["files"]) | {"manifest.json"}:
        raise ValueError("incomplete/unlisted validation artifact set")
    for name, info in manifest["files"].items():
        path = (root / name).resolve()
        if (
            not path.is_relative_to(root)
            or digest(path) != info["sha256"]
            or path.stat().st_size != info["bytes"]
        ):
            raise ValueError("validation artifact checksum mismatch")
    return manifest


def event(root, kind, details):
    path = (
        Path(root)
        / "events"
        / (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            + "_"
            + uuid.uuid4().hex
            + ".json"
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    with temporary.open("x") as f:
        json.dump(
            {
                "event": kind,
                "at_utc": datetime.now(UTC).isoformat(),
                "details": details,
            },
            f,
            sort_keys=True,
        )
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        raise ValueError("append-only event identity collision")
    os.replace(temporary, path)
    return path


def csv_file(path, rows, fields):
    def safe(value):
        return (
            "'" + value
            if isinstance(value, str)
            and value.lstrip().startswith(("=", "+", "-", "@"))
            else value
        )

    path = Path(path)
    temporary = path.with_name(path.name + ".partial_" + uuid.uuid4().hex)
    with temporary.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: safe(row.get(key)) for key in fields} for row in rows)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


def copy_sealed(local, destination):
    local, destination = Path(local), Path(destination)
    if destination.exists():
        verified(destination)
        if digest(local / "manifest.json") != digest(destination / "manifest.json"):
            raise ValueError("immutable artifact destination already differs")
        return
    destination.mkdir(parents=True)
    for path in sorted(local.rglob("*")):
        if path.is_file() and path != local / "manifest.json":
            publish(path, destination / path.relative_to(local))
    publish(local / "manifest.json", destination / "manifest.json")
    verified(destination)


def committed_run(run):
    root = Path(run).resolve()
    pointer = json.loads((root / "latest.json").read_text())
    commit = (root / pointer["manifest"]).resolve()
    if not commit.is_relative_to(root) or digest(commit) != pointer["sha256"]:
        raise ValueError("training generation pointer/checksum mismatch")
    meta = json.loads(commit.read_text())
    if meta["status"]["stage"] != "complete":
        raise ValueError(
            "only fully completed training runs can produce selectable validation reports"
        )
    artifacts = {}
    for name, info in meta["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or digest(path) != info["sha256"]:
            raise ValueError("training artifact corruption")
        base = path.name
        if base in artifacts:
            raise ValueError("ambiguous model artifact basename")
        artifacts[base] = path
    return meta, artifacts


def separate_outputs(local_root, output_root, sources):
    for value in (local_root, output_root):
        destination = Path(value).resolve()
        if any(
            destination.is_relative_to(Path(source).resolve()) for source in sources
        ):
            raise ValueError(
                "validation outputs must remain separate from immutable source artifacts"
            )
