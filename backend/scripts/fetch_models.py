"""Download a versioned content-model package from Azure Blob Storage into .local/models/<release>/.

    cd backend
    python -m scripts.fetch_models brandbridge_models_2026-11-21

The package is every blob under ``<release>/`` in the container: the model folders (output01/,
output02/, output03/), README.md and SHA256SUMS (``<sha256>  <relative path>`` per file). The
download goes to a hidden temporary folder; every file must be listed in SHA256SUMS with a matching
hash and every listed file must be present, otherwise nothing is kept. Only then is the folder
renamed to .local/models/<release>/. An existing release folder is never overwritten.

Credentials come only from the environment (never from arguments, never printed):
  BRANDBRIDGE_MODELS_ACCOUNT    storage account name
  BRANDBRIDGE_MODELS_CONTAINER  container name
  BRANDBRIDGE_MODELS_SAS        read/list-only SAS token for that container
Prints the OUTPUT0x_* paths to put in .local/runtime.env. Uses only the standard library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
MODELS = REPOSITORY / ".local" / "models"
RELEASE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
ENV_KEYS = ("BRANDBRIDGE_MODELS_ACCOUNT", "BRANDBRIDGE_MODELS_CONTAINER", "BRANDBRIDGE_MODELS_SAS")


class FetchError(RuntimeError):
    pass


class BlobStore:
    """Minimal Azure Blob REST client (list + download) with a SAS token; never logs the token."""

    def __init__(self, account: str, container: str, sas: str) -> None:
        self.base = f"https://{account}.blob.core.windows.net/{urllib.parse.quote(container)}"
        self._sas = sas.lstrip("?")

    def _get(self, url: str) -> bytes:
        try:
            with urllib.request.urlopen(f"{url}&{self._sas}" if "?" in url
                                        else f"{url}?{self._sas}", timeout=120) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001 -- never echo the URL (it carries the SAS)
            raise FetchError(f"Blob request failed ({type(exc).__name__}).") from None

    def list(self, prefix: str) -> list[str]:
        names, marker = [], ""
        while True:
            query = {"restype": "container", "comp": "list", "prefix": prefix}
            if marker:
                query["marker"] = marker
            root = ET.fromstring(self._get(self.base + "?" + urllib.parse.urlencode(query)))
            names += [e.text for e in root.iter("Name") if e.text]
            marker = (root.findtext("NextMarker") or "").strip()
            if not marker:
                return names

    def download(self, name: str) -> bytes:
        return self._get(self.base + "/" + urllib.parse.quote(name))


def _sums(text: str) -> dict[str, str]:
    sums = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line.strip())
        if not match:
            raise FetchError("SHA256SUMS has a malformed line.")
        sums[match.group(2)] = match.group(1)
    return sums


def _safe(relative: str) -> str:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not relative:
        raise FetchError("A package path leaves the release folder.")
    return relative


def runtime_paths(release_dir: Path) -> dict[str, str]:
    encoders = sorted((release_dir / "output01").glob("encoder_*"))
    paths = {
        "OUTPUT01_BUNDLE_DIR": release_dir / "output01" / "bundle",
        "OUTPUT01_ENCODER_DIR": encoders[0] if encoders else release_dir / "output01" / "encoder",
        "OUTPUT02_BUNDLE_DIR": release_dir / "output02" / "bundle",
        "OUTPUT03_BUNDLE_DIR": release_dir / "output03" / "bundle",
    }
    return {key: str(value) for key, value in paths.items()}


def fetch(release: str, store: BlobStore, models: Path = MODELS,
          out: Callable[[str], None] = print) -> dict[str, str]:
    if not RELEASE.fullmatch(release):
        raise FetchError("Release names use letters, digits, '.', '_' and '-'.")
    target = models / release
    if target.exists():
        raise FetchError(f"{target} already exists; releases are never overwritten.")
    names = {_safe(n[len(release) + 1:]): n for n in store.list(release + "/")
             if n.startswith(release + "/") and not n.endswith("/")}
    if "SHA256SUMS" not in names:
        raise FetchError("The package has no SHA256SUMS.")
    sums = _sums(store.download(names["SHA256SUMS"]).decode())
    unlisted = sorted(set(names) - set(sums) - {"SHA256SUMS"})
    missing = sorted(set(sums) - set(names))
    if unlisted or missing:
        raise FetchError(f"Package and SHA256SUMS differ: {len(unlisted)} unlisted, "
                         f"{len(missing)} missing.")
    partial = models / f".{release}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    try:
        for relative in sorted(sums):
            data = store.download(names[relative])
            if hashlib.sha256(data).hexdigest() != sums[relative]:
                raise FetchError(f"Checksum mismatch: {relative}")
            destination = partial / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
            out(f"verified {relative}")
        (partial / "SHA256SUMS").write_bytes(store.download(names["SHA256SUMS"]))
        partial.rename(target)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return runtime_paths(target)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("release", help="package folder name, e.g. brandbridge_models_2026-11-21")
    args = parser.parse_args(argv)
    missing = [k for k in ENV_KEYS if not os.environ.get(k)]
    if missing:
        sys.exit("Set " + ", ".join(missing) + " in the environment.")
    store = BlobStore(*(os.environ[k] for k in ENV_KEYS))
    try:
        paths = fetch(args.release, store)
    except FetchError as error:
        sys.exit(str(error))
    print(json.dumps(paths, indent=2))


if __name__ == "__main__":
    main()
