"""Bounded source inventory, explicit resolution, streaming hashes and safe staging."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import sys
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any


class ResolutionError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    path: Path
    member: str | None = None

    @property
    def display(self) -> str:
        return str(self.path) + ("::" + self.member if self.member else "")

    @property
    def name(self) -> str:
        return self.member or self.path.as_posix()

    @property
    def size(self) -> int:
        if self.member:
            with zipfile.ZipFile(self.path) as z:
                return z.getinfo(self.member).file_size
        return self.path.stat().st_size

    @contextmanager
    def open(self):
        if self.member:
            with zipfile.ZipFile(self.path) as z, z.open(self.member) as stream:
                yield stream
        else:
            with self.path.open("rb") as stream:
                yield stream

    def sha(self) -> str:
        with self.open() as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def json(self) -> dict[str, Any]:
        if self.size > 16 * 1024 * 1024:
            raise ValueError("Metadata JSON exceeds the bounded 16 MB limit")
        with self.open() as f:
            return json.load(f)

    def sibling(self, relative: str) -> Source:
        p = PurePosixPath(relative)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError("Unsafe referenced artifact path")
        if self.member:
            return Source(self.path, str(PurePosixPath(self.member).parent / p))
        target = (self.path.parent / relative).resolve()
        if not target.is_relative_to(self.path.parent.resolve()):
            raise ValueError("Artifact symlink escapes its reference directory")
        return Source(target)


def safe_member(name: str) -> None:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or "\\" in name:
        raise ValueError("Unsafe archive member: " + name)


def inventory(root: Path, *, max_depth: int, max_entries: int) -> list[Source]:
    """Only configured method roots. Never scan all Drive or follow escaping symlinks."""
    if not root.exists():
        raise ResolutionError("Configured method folder/archive not found: " + str(root))
    if root.is_file():
        if root.suffix.lower() != ".zip":
            raise ResolutionError("Explicit archives must be ZIP files")
        results = []
        with zipfile.ZipFile(root) as z:
            if len(z.infolist()) > max_entries:
                raise ResolutionError("Archive inventory limit exceeded")
            for entry in z.infolist():
                safe_member(entry.filename)
                if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ResolutionError("Archive symlinks are not accepted")
                if not entry.is_dir():
                    results.append(Source(root, entry.filename))
        return results
    results = []
    seen = 0
    pending = [(root, 0)]
    while pending:
        folder, depth = pending.pop()
        for p in sorted(folder.iterdir()):
            seen += 1
            if seen > max_entries:
                raise ResolutionError(
                    "Bounded artifact search limit exceeded; configure exact paths"
                )
            if p.is_symlink():
                if not p.exists():
                    raise ResolutionError("Broken source symlink: " + str(p))
                if not p.resolve().is_relative_to(root.resolve()):
                    raise ResolutionError("Source symlink escapes configured method folder")
            if p.is_dir():
                if p.name in {
                    ".git",
                    "__pycache__",
                    "datasets",
                    "embedding_cache",
                    "method02_embedding_cache",
                }:
                    continue
                if depth >= max_depth:
                    raise ResolutionError("Artifact search depth exceeded; configure exact paths")
                pending.append((p, depth + 1))
            elif p.is_file():
                results.append(Source(p))
    return results


def resolve(
    index: list[Source],
    registered: str,
    run_id: str | None,
    explicit: str | None,
    artifact_root: Path,
) -> Source:
    if explicit:
        raw, sep, member = explicit.partition("::")
        p = (artifact_root / raw).resolve()
        if not p.is_relative_to(artifact_root.resolve()):
            raise ResolutionError("Explicit source escapes configured artifact root")
        if sep:
            safe_member(member)
        result = Source(p, member if sep else None)
        if result.size <= 0:
            raise ResolutionError("Empty explicit artifact")
        return result
    parts = PurePosixPath(registered.replace("\\", "/")).parts
    suffixes = []
    if run_id and run_id in parts:
        suffixes.append("/".join(parts[parts.index(run_id) :]))
    if "payload" in parts:
        suffixes.append("/".join(parts[parts.index("payload") :]))
    if "method02_models" in parts:
        suffixes.append("/".join(parts[parts.index("method02_models") :]))
    if not suffixes:
        suffixes.append("/".join(parts[-3:]))
    matches = {
        s.display: s
        for s in index
        if any(s.name.endswith("/" + tail) or s.name == tail for tail in suffixes)
    }
    if not matches:
        raise ResolutionError("Missing registered artifact suffix: " + str(suffixes))
    if len(matches) != 1:
        raise ResolutionError(
            "Ambiguous artifact; provide artifact_paths override: " + json.dumps(sorted(matches))
        )
    return next(iter(matches.values()))


def inspect_file(source: Source, expected: str | None = None) -> dict[str, Any]:
    size = source.size
    if size <= 0:
        raise ValueError("Empty file: " + source.display)
    if source.member is None:
        st = source.path.stat()
        if sys.platform == "darwin" and size > 1048576 and getattr(st, "st_flags", 0) & 0x40000000:
            raise ValueError("Non-resident/sparse source placeholder: " + source.display)
    with source.open() as stream:
        prefix = stream.read(160)
    if prefix.startswith(b"version https://git-lfs.github.com/spec/"):
        raise ValueError("Git LFS pointer is not model data: " + source.display)
    actual = source.sha()
    if expected is not None and actual != expected:
        raise ValueError("Preservation checksum mismatch: " + source.display)
    return {
        "source": source.display,
        "bytes": size,
        "sha256": actual,
        "identity_evidence": "preservation_hash_verified" if expected else "source_integrity_only",
    }


def weight_header(source: Source) -> dict[str, Any]:
    with source.open() as f:
        prefix = f.read(8)
        if len(prefix) != 8:
            raise ValueError("Truncated safetensors header")
        length = struct.unpack("<Q", prefix)[0]
        if length > 32 * 1024 * 1024 or length + 8 > source.size:
            raise ValueError("Invalid safetensors header length")
        header = json.loads(f.read(length))
    for key, value in header.items():
        if key == "__metadata__":
            continue
        start, end = value["data_offsets"]
        if not 0 <= start <= end <= source.size - length - 8:
            raise ValueError("Truncated/invalid tensor payload")
    return header


def weight_sources(config_source: Source) -> list[Source]:
    """Support single and indexed safetensors; refuse missing referenced shards."""
    index = config_source.sibling("model.safetensors.index.json")
    try:
        _ = index.size
    except (FileNotFoundError, KeyError):
        single = config_source.sibling("model.safetensors")
        _ = single.size
        return [single]
    mapping = index.json().get("weight_map")
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Invalid sharded weight index")
    shards = []
    for name in sorted(set(mapping.values())):
        source = config_source.sibling(name)
        _ = source.size
        shards.append(source)
    if not shards:
        raise ValueError("Empty sharded weight index")
    return shards


def copy_verified(source: Source, destination: Path, expected: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ValueError("Refuse to overwrite staged artifacts")
    pending = destination.with_name(destination.name + ".pending")
    with source.open() as src, pending.open("xb") as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    with pending.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if actual != expected:
        raise ValueError("Staged/source hash mismatch; incomplete .pending file retained")
    os.replace(pending, destination)
