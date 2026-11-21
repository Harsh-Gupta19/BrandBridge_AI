"""Stdlib-only frozen asset checks, without downloading or loading any ML model."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


class AuxiliaryInitializationError(ValueError):
    pass


def selection(output):
    return json.loads(Path(__file__).with_name("output02_03_selection.json").read_text())[output]


def version(output):
    lock = selection(output)
    return lock["source_version"] + "@sha256:" + lock["bundle_manifest_sha256"]


def verify(output, bundle):
    root = Path(bundle).resolve()
    lock = selection(output)
    try:
        manifest = root / "manifest.json"
        if hashlib.sha256(manifest.read_bytes()).hexdigest() != lock["bundle_manifest_sha256"]:
            raise ValueError("manifest mismatch")
        data = json.loads(manifest.read_text())
        if {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()} != set(
            data["files"]
        ) | {"manifest.json"}:
            raise ValueError("unlisted or missing files")
        for name, info in data["files"].items():
            p = root / name
            if (
                p.is_symlink()
                or not p.resolve().is_relative_to(root)
                or p.stat().st_size != info["bytes"]
                or hashlib.sha256(p.read_bytes()).hexdigest() != info["sha256"]
            ):
                raise ValueError("asset mismatch")
        hashes = json.loads(Path(__file__).with_name("output02_03_selection.json").read_text())[
            "source_hashes"
        ]
        for name, expected in hashes.items():
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
                raise ValueError("inference source drift")
    except (OSError, ValueError, KeyError) as exc:
        raise AuxiliaryInitializationError(
            "Missing/corrupt frozen Output" + output + " assets; stage the exact offline bundle"
        ) from exc
    return data
