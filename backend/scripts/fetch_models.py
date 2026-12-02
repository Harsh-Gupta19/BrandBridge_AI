"""Download a versioned content-model release from Azure Blob Storage into a verified local cache.

    cd backend
    python -m scripts.fetch_models brandbridge_models_2026-11-21 [--cache-dir DIR]

A release is every blob under ``<release>/`` in the container: the model folders (output01/,
output02/, output03/), README.md and SHA256SUMS (``<sha256>  <relative path>`` per file). It lands
in ``<cache>/<release>/``; the cache is MODEL_CACHE_DIR (default /tmp/models), or --cache-dir.

Fail closed: the blob list must match SHA256SUMS exactly (no missing and no extra file) and every
file must hash to its listed value, otherwise nothing is kept and the exit code is 1. Files are
streamed to disk and hashed on the way (never held in memory). The download goes to a hidden
partial folder that is renamed only after everything verified. If the cache already holds a copy
that verifies completely, nothing is downloaded ("cache": "hit"); a cached copy that does not
verify is deleted and downloaded again, never used.

Authentication is chosen automatically from the environment (values are never printed):
  BRANDBRIDGE_MODELS_ACCOUNT    storage account name                       (required)
  BRANDBRIDGE_MODELS_CONTAINER  container name, e.g. "models"              (required)
  BRANDBRIDGE_MODELS_SAS        read/list SAS for the container -> SAS mode (local testing,
                                standard library only)
  (no SAS)                      -> managed identity: azure-identity DefaultAzureCredential
                                with azure-storage-blob (the Azure job; worker environment)

Prints one JSON line: {"stage": "download", "status", "release", "auth", "cache", "files",
"bytes", "seconds", "paths": {OUTPUT0x_*_DIR}}; on failure {"status": "error", "reason"}.
Errors carry the exception class and HTTP status only: never a URL, a token or a SAS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, Protocol

ACCOUNT, CONTAINER, SAS = ("BRANDBRIDGE_MODELS_ACCOUNT", "BRANDBRIDGE_MODELS_CONTAINER",
                           "BRANDBRIDGE_MODELS_SAS")
ENV_KEYS = (ACCOUNT, CONTAINER, SAS)  # every setting this script reads (by key only)
REQUIRED_KEYS = (ACCOUNT, CONTAINER)
CACHE_ENV = "MODEL_CACHE_DIR"
DEFAULT_CACHE = Path("/tmp/models")
RELEASE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
CHUNK = 4 * 1024 * 1024
SUMS = "SHA256SUMS"
ATTEMPTS = 3  # per file: a dropped or short transfer is fetched again, then the run fails


class FetchError(RuntimeError):
    pass


class Store(Protocol):
    def list(self, prefix: str) -> list[str]: ...
    def chunks(self, name: str) -> Iterable[bytes]: ...


# ---- stores ---------------------------------------------------------------------------------------

class SasBlobStore:
    """Minimal Azure Blob REST client (list + streamed download) with a SAS token, standard
    library only. The token is appended to each request and never appears in an error."""

    def __init__(self, account: str, container: str, sas: str) -> None:
        self.base = f"https://{account}.blob.core.windows.net/{urllib.parse.quote(container)}"
        self._sas = sas.lstrip("?")

    def _open(self, url: str):
        try:
            return urllib.request.urlopen(f"{url}&{self._sas}" if "?" in url
                                          else f"{url}?{self._sas}", timeout=120)
        except urllib.error.HTTPError as exc:  # the status only: the URL carries the SAS
            raise FetchError(f"Blob request failed (HTTP {exc.code}).") from None
        except Exception as exc:  # noqa: BLE001 -- never echo the URL
            raise FetchError(f"Blob request failed ({type(exc).__name__}).") from None

    def list(self, prefix: str) -> list[str]:
        names, marker = [], ""
        while True:
            query = {"restype": "container", "comp": "list", "prefix": prefix}
            if marker:
                query["marker"] = marker
            with self._open(self.base + "?" + urllib.parse.urlencode(query)) as response:
                root = ET.fromstring(response.read())
            names += [e.text for e in root.iter("Name") if e.text]
            marker = (root.findtext("NextMarker") or "").strip()
            if not marker:
                return names

    def chunks(self, name: str) -> Iterator[bytes]:
        """The blob's bytes. A connection that closes early can end the read without an error,
        so the byte count is checked against Content-Length (a short read is a FetchError)."""
        response = self._open(self.base + "/" + urllib.parse.quote(name))
        length = (getattr(response, "headers", None) or {}).get("Content-Length")
        received = 0
        try:
            while True:
                try:
                    block = response.read(CHUNK)
                except Exception as exc:  # noqa: BLE001
                    raise FetchError(f"Blob read failed ({type(exc).__name__}).") from None
                if not block:
                    break
                received += len(block)
                yield block
        finally:
            response.close()
        if length is not None and received != int(length):
            raise FetchError(f"Blob read incomplete ({received} of {length} bytes).")


BlobStore = SasBlobStore  # the earlier name


def _azure_error(exc: Exception) -> FetchError:
    status = getattr(exc, "status_code", None)
    code = getattr(exc, "error_code", None)
    detail = ", ".join(str(x) for x in (type(exc).__name__, status and f"HTTP {status}", code) if x)
    return FetchError(f"Blob request failed ({detail}).")


class IdentityBlobStore:
    """Azure SDK client authenticated with DefaultAzureCredential (the job's managed identity;
    AZURE_CLIENT_ID selects a user-assigned one). Imported lazily: only the worker environment
    has azure-identity / azure-storage-blob."""

    def __init__(self, account: str, container: str) -> None:
        import logging

        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import ContainerClient

        logging.getLogger("azure").setLevel(logging.WARNING)  # no request lines in the job log
        self._client = ContainerClient(
            account_url=f"https://{account}.blob.core.windows.net", container_name=container,
            credential=DefaultAzureCredential(exclude_interactive_browser_credential=True))

    def list(self, prefix: str) -> list[str]:
        try:
            return list(self._client.list_blob_names(name_starts_with=prefix))
        except Exception as exc:  # noqa: BLE001
            raise _azure_error(exc) from None

    def chunks(self, name: str) -> Iterator[bytes]:
        try:
            yield from self._client.download_blob(name, max_concurrency=4).chunks()
        except FetchError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _azure_error(exc) from None


def store_from_env(env: Mapping[str, str]) -> tuple[Store, str]:
    """(store, auth mode): SAS when BRANDBRIDGE_MODELS_SAS is set, else managed identity."""
    missing = [k for k in REQUIRED_KEYS if not env.get(k)]
    if missing:
        raise FetchError("Set " + ", ".join(missing) + " in the environment.")
    if env.get(SAS):
        return SasBlobStore(env[ACCOUNT], env[CONTAINER], env[SAS]), "sas"
    return IdentityBlobStore(env[ACCOUNT], env[CONTAINER]), "managed_identity"


# ---- verification ---------------------------------------------------------------------------------

def _sums(text: str) -> dict[str, str]:
    sums = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line.strip())
        if not match:
            raise FetchError(f"{SUMS} has a malformed line.")
        sums[_safe(match.group(2))] = match.group(1)
    return sums


def _safe(relative: str) -> str:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not relative:
        raise FetchError("A package path leaves the release folder.")
    return relative


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def verify_release(release_dir: Path) -> str | None:
    """None if the folder holds exactly the files in its SHA256SUMS, each with its hash; else
    the reason it does not."""
    if not (release_dir / SUMS).is_file():
        return f"no {SUMS}"
    sums = _sums((release_dir / SUMS).read_text(encoding="utf-8"))
    present = {p.relative_to(release_dir).as_posix() for p in release_dir.rglob("*")
               if p.is_file() and p != release_dir / SUMS}
    if present != set(sums):
        return (f"files differ from {SUMS}: {len(present - set(sums))} extra, "
                f"{len(set(sums) - present)} missing")
    for relative, sha in sorted(sums.items()):
        if _file_sha256(release_dir / relative) != sha:
            return f"checksum mismatch: {relative}"
    return None


def runtime_paths(release_dir: Path) -> dict[str, str]:
    encoders = sorted((release_dir / "output01").glob("encoder_*"))
    paths = {
        "OUTPUT01_BUNDLE_DIR": release_dir / "output01" / "bundle",
        "OUTPUT01_ENCODER_DIR": encoders[0] if encoders else release_dir / "output01" / "encoder",
        "OUTPUT02_BUNDLE_DIR": release_dir / "output02" / "bundle",
        "OUTPUT03_BUNDLE_DIR": release_dir / "output03" / "bundle",
    }
    return {key: value.as_posix() for key, value in paths.items()}


# ---- fetch ----------------------------------------------------------------------------------------

def _download(store: Store, name: str, destination: Path) -> tuple[int, str]:
    """Stream one blob to ``destination``; returns (bytes, sha256)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    with destination.open("wb") as handle:
        for block in store.chunks(name):
            digest.update(block)
            handle.write(block)
            size += len(block)
    return size, digest.hexdigest()


def _download_verified(store: Store, name: str, destination: Path, expected: str,
                       relative: str) -> tuple[int, int]:
    """Download one file until it hashes to ``expected``, at most ATTEMPTS times; returns
    (bytes, retries). A slow or flaky link can drop a transfer (an error or a short read): that
    file alone is fetched again. Still fail closed: after ATTEMPTS bad copies, nothing is kept."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            size, sha = _download(store, name, destination)
        except FetchError:
            if attempt == ATTEMPTS:
                raise
            continue
        if sha == expected:
            return size, attempt - 1
    raise FetchError(f"Checksum mismatch: {relative} ({ATTEMPTS} attempts).")


def fetch(release: str, store: Store, cache: Path = DEFAULT_CACHE) -> dict[str, Any]:
    """Make ``<cache>/<release>`` a verified copy of the release; returns cache / files / bytes /
    paths. Raises FetchError (nothing kept) when the release is missing or does not verify."""
    if not RELEASE.fullmatch(release):
        raise FetchError("Release names use letters, digits, '.', '_' and '-'.")
    cache = Path(cache)
    target = cache / release
    if target.exists():
        if verify_release(target) is None:
            files = len(_sums((target / SUMS).read_text(encoding="utf-8")))
            return {"cache": "hit", "files": files, "bytes": 0, "paths": runtime_paths(target)}
        shutil.rmtree(target)  # a cached copy that does not verify is never used

    names = {_safe(n[len(release) + 1:]): n for n in store.list(release + "/")
             if n.startswith(release + "/") and not n.endswith("/")}
    if not names:
        raise FetchError(f"Release {release} not found: no blobs under {release}/.")
    if SUMS not in names:
        raise FetchError(f"Release {release} has no {SUMS}.")
    partial = cache / f".{release}.partial-{os.getpid()}"
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    try:
        total, _ = _download(store, names[SUMS], partial / SUMS)
        sums = _sums((partial / SUMS).read_text(encoding="utf-8"))
        unlisted = sorted(set(names) - set(sums) - {SUMS})
        missing = sorted(set(sums) - set(names))
        if unlisted or missing:
            raise FetchError(f"Release {release} and its {SUMS} differ: {len(unlisted)} unlisted, "
                             f"{len(missing)} missing.")
        retries = 0
        for relative in sorted(sums):
            size, again = _download_verified(store, names[relative], partial / relative,
                                             sums[relative], relative)
            total += size
            retries += again
        try:
            partial.rename(target)
        except OSError:  # another job finished the same release first: keep its verified copy
            if verify_release(target) is not None:
                raise FetchError(f"{target.name} appeared meanwhile and does not verify.") from None
            shutil.rmtree(partial, ignore_errors=True)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return {"cache": "miss", "files": len(sums), "bytes": total, "retries": retries,
            "paths": runtime_paths(target)}


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("release", help="release folder name, e.g. brandbridge_models_2026-11-21")
    parser.add_argument("--cache-dir", type=Path, default=None,
                        help=f"default: ${CACHE_ENV}, else {DEFAULT_CACHE}")
    args = parser.parse_args(argv)
    cache = args.cache_dir or Path(env.get(CACHE_ENV) or DEFAULT_CACHE)
    started = time.perf_counter()
    report: dict[str, Any] = {"stage": "download", "release": args.release, "auth": None}
    try:
        store, report["auth"] = store_from_env(env)
        result = fetch(args.release, store, cache)
    except FetchError as error:
        report.update(status="error", reason=str(error),
                      seconds=round(time.perf_counter() - started, 3))
        print(json.dumps(report), flush=True)
        return 1
    report.update(status="ok", **result, seconds=round(time.perf_counter() - started, 3))
    print(json.dumps(report), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
