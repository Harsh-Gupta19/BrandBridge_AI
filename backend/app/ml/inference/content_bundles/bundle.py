"""Bundle files: every file against SHA256SUMS and the manifest; only bundles v1.1 load here."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

KIND = "content_understanding_bundle_v1_1"
NAMES = ("output01", "commercial_intent", "language")


class BundleError(RuntimeError):
    """A bundle (or the pinned base encoder) does not match its recorded hashes: nothing runs."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_sums(folder: Path) -> dict[str, str]:
    sums = {}
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        sums[name] = digest
    return sums


def verify_bundle(folder: Path) -> dict:
    """SHA256SUMS covers exactly the files present, every file matches it, and the manifest's
    component hashes agree. Returns the manifest."""
    folder = Path(folder)
    if not (folder / "SHA256SUMS").is_file():
        raise BundleError(f"{folder.name}: no SHA256SUMS")
    sums = read_sums(folder)
    present = {str(p.relative_to(folder)) for p in folder.rglob("*")
               if p.is_file() and p != folder / "SHA256SUMS" and not p.name.startswith(".")}
    if present != set(sums):
        raise BundleError(f"{folder.name}: the files differ from SHA256SUMS")
    for name, digest in sums.items():
        if sha256(folder / name) != digest:
            raise BundleError(f"{folder.name}: {name} changed")
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest.get("kind") != KIND:
        raise BundleError(f"{folder.name}: not a {KIND}")
    for comp in manifest["components"]:
        for name, digest in comp["files"].items():
            if sums.get(name) != digest:
                raise BundleError(f"{folder.name}: manifest hash differs for {name}")
    return manifest


def verify_set(root: Path) -> dict[str, dict]:
    """The three v1.1 bundles under `root`, built from the same record addendum, with identical
    preprocess config files. Returns name -> manifest."""
    manifests = {name: verify_bundle(Path(root) / name) for name in NAMES}
    addenda = {m.get("addendum_sha256") for m in manifests.values()}
    if len(addenda) != 1 or None in addenda:
        raise BundleError("the bundles were built from different record addenda")
    first = Path(root) / NAMES[0] / "preprocess_v2"
    for name in NAMES[1:]:
        for fn in ("preprocess_v2.json", "link_domains_v1.yaml", "hashtag_stoplist_v1.json"):
            if sha256(Path(root) / name / "preprocess_v2" / fn) != sha256(first / fn):
                raise BundleError(f"{name}: preprocess file {fn} differs between bundles")
    return manifests
