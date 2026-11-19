"""Session-local, fingerprint-bound reads of immutable annotation inputs.

The cache is an optimisation of physical reads, never a cached integrity decision:
callers still compare each actual digest to their current manifest binding.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

_STATE = threading.local()
_UNPARSED = object()


def _absolute(path: Path) -> Path:
    # Do not resolve the file itself: that would hide a symlink before lstat.
    return Path(os.path.abspath(Path(path).expanduser()))


def _fingerprint(value: os.stat_result) -> tuple[int, ...]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _ordinary_stat(path: Path) -> tuple[int, ...]:
    value = path.lstat()
    if not stat.S_ISREG(value.st_mode):
        raise ValueError("Workspace artifacts must be ordinary files: " + str(path))
    return _fingerprint(value)


@dataclass
class _ReadAttempt:
    before: tuple[int, ...]
    after_descriptor: tuple[int, ...]
    after_path: tuple[int, ...]
    digest: str
    raw: bytes | None

    @property
    def stable(self) -> bool:
        return self.before == self.after_descriptor == self.after_path


def _changed_read(path: Path, attempt: _ReadAttempt) -> ValueError:
    return ValueError(
        "Workspace artifact changed while reading: " + str(path)
        + "; fingerprints (device, inode, mode, size, mtime_ns, ctime_ns): "
        + f"before={attempt.before}, descriptor={attempt.after_descriptor}, path={attempt.after_path}"
    )


def _read_attempt(path: Path, *, keep_bytes: bool) -> _ReadAttempt:
    """Read one descriptor; retain payload only when its full fingerprint is stable."""
    before = _ordinary_stat(path)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    descriptor = os.open(path, flags)
    digest = hashlib.sha256()
    chunks = [] if keep_bytes else None
    byte_count = 0
    try:
        opened = _fingerprint(os.fstat(descriptor))
        if opened != before:
            raise ValueError(
                "Workspace artifact changed before reading: " + str(path)
                + "; fingerprints (device, inode, mode, size, mtime_ns, ctime_ns): "
                + f"before={before}, descriptor={opened}"
            )
        while block := os.read(descriptor, 8 * 1024 * 1024):
            digest.update(block)
            byte_count += len(block)
            if chunks is not None:
                chunks.append(block)
        session = _session(path)
        if session is not None:
            session.statistics["files_read"] += 1
            session.statistics["bytes_read"] += byte_count
            session.statistics["hashes_computed"] += 1
        after_descriptor = _fingerprint(os.fstat(descriptor))
        after_path = _ordinary_stat(path)
    finally:
        os.close(descriptor)
    stable = before == after_descriptor == after_path
    return _ReadAttempt(
        before,
        after_descriptor,
        after_path,
        digest.hexdigest(),
        b"".join(chunks) if chunks is not None and stable else None,
    )


def _verified_read(path: Path, *, keep_bytes: bool) -> tuple[tuple[int, ...], str, bytes | None]:
    """Reject data/identity changes; verify timestamp movement with one reread.

    Some local Documents files change ctime and fractional mtime on first read.
    That read's payload is discarded. Accept only a fully stable immediate reread
    of the same device/inode/mode/size with exactly the same SHA-256, starting at
    the first read's final exact timestamps. A second metadata change, any content
    change, or any other fingerprint change is an integrity failure.
    """
    first = _read_attempt(path, keep_bytes=keep_bytes)
    if first.stable:
        return first.before, first.digest, first.raw
    if first.after_descriptor != first.after_path or first.before[:4] != first.after_path[:4]:
        raise _changed_read(path, first)
    session = _session(path)
    if session is not None:
        session.statistics["metadata_retries"] += 1
    second = _read_attempt(path, keep_bytes=keep_bytes)
    if (
        not second.stable
        or second.before != first.after_path
        or second.before[:4] != first.before[:4]
        or second.digest != first.digest
    ):
        raise _changed_read(path, second)
    return second.before, second.digest, second.raw


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _copy(value: Any) -> Any:
    if isinstance(value, MappingProxyType):
        return {key: _copy(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_copy(item) for item in value]
    return value


@dataclass
class _Entry:
    fingerprint: tuple[int, ...]
    digest: str
    raw: bytes | None
    parsed: Any = _UNPARSED
    parser: str | None = None
    validated_source: bool = False


class VerifiedSession:
    """One owning thread/process/root and one disposable immutable-input cache."""

    def __init__(self, root: Path):
        self.root = root
        self._pid = os.getpid()
        self._thread = threading.get_ident()
        self._closed = False
        self._entries: dict[Path, _Entry] = {}
        self.statistics = dict.fromkeys(
            (
                "files_read",
                "bytes_read",
                "hashes_computed",
                "json_parses",
                "jsonl_parses",
                "cache_hits",
                "cache_misses",
                "cache_invalidations",
                "snapshot_validations",
                "snapshot_cache_hits",
                "lock_acquisitions",
                "metadata_retries",
            ),
            0,
        )

    def _check_owner(self) -> None:
        if self._closed or self._pid != os.getpid() or self._thread != threading.get_ident():
            raise ValueError("Verified session is closed or belongs to another thread/process")

    def _cacheable(self, path: Path) -> bool:
        if not path.is_relative_to(self.root):
            return False
        parts = path.relative_to(self.root).parts
        if parts == ("workspace.json",):
            return True
        if len(parts) != 3 or any(part.startswith(".") for part in parts):
            return False
        return (
            parts[:2] == ("inputs", "pool_v1")
            and parts[2] in {"manifest.json", "records.jsonl"}
            or parts[:2] == ("guides", "v1")
            and parts[2] in {"taxonomy.json", "annotation_guide.json"}
            or parts[:2] == ("legacy", "v1_2000")
            and parts[2]
            in {
                "manifest.json",
                "annotated_captions.json",
                "annotated_captions.csv",
                "annotated_caption_reading_page.html",
                "annotation_summary.json",
                "annotation_manifest.json",
            }
        )

    def _entry(self, path: Path, *, keep_bytes: bool = True) -> _Entry:
        self._check_owner()
        cacheable = self._cacheable(path)
        previous = self._entries.get(path) if cacheable else None
        if previous is not None:
            try:
                current = _ordinary_stat(path)
            except (OSError, ValueError):
                self._entries.pop(path, None)
                self.statistics["cache_invalidations"] += 1
                raise
            if current == previous.fingerprint:
                self.statistics["cache_hits"] += 1
                return previous
            self._entries.pop(path, None)
            self.statistics["cache_invalidations"] += 1
        self.statistics["cache_misses"] += 1
        # Only parseable immutable inputs retain bytes for a later parse. Bulk
        # legacy CSV/HTML hash checks need no in-memory duplicate of the file.
        keep_bytes = keep_bytes or cacheable and path.suffix in {".json", ".jsonl"}
        fingerprint, actual, raw = _verified_read(path, keep_bytes=keep_bytes)
        entry = _Entry(fingerprint, actual, raw)
        if cacheable:
            self._entries[path] = entry
        return entry

    def _parse(self, entry: _Entry, parser: str) -> Any:
        self._check_owner()
        if entry.parsed is _UNPARSED:
            if entry.raw is None:
                raise ValueError("Verified parse requires the same verified file bytes")
            # TextIO's UTF-8 read_text historically normalised CRLF/CR to LF;
            # retain that behaviour while splitting JSONL only on literal LF.
            text = entry.raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            value = (
                json.loads(text)
                if parser == "json"
                else [json.loads(line) for line in text.split("\n") if line]
            )
            entry.parsed = _freeze(value)
            entry.parser = parser
            entry.raw = None
            self.statistics["json_parses" if parser == "json" else "jsonl_parses"] += 1
        elif entry.parser != parser:
            raise ValueError("Workspace artifact was requested using inconsistent JSON formats")
        return entry.parsed

    def _close(self) -> None:
        self._check_owner()
        self._entries.clear()
        self._closed = True


def _sessions() -> dict[Path, VerifiedSession]:
    if not hasattr(_STATE, "sessions"):
        _STATE.sessions = {}
    return _STATE.sessions


def _session(path: Path) -> VerifiedSession | None:
    sessions = _sessions()
    for root in sorted(sessions, key=lambda item: len(item.parts), reverse=True):
        if path.is_relative_to(root):
            session = sessions[root]
            session._check_owner()
            return session
    return None


@contextmanager
def workspace_lock(root: Path):
    """Reuse an outer advisory lock only for its owning thread/process/root."""
    root = Path(root).expanduser().resolve()
    if not hasattr(_STATE, "locks"):
        _STATE.locks = {}
    locks = _STATE.locks
    existing = locks.get(root)
    if existing is not None:
        if existing[0] != os.getpid():
            raise ValueError("Workspace lock belongs to another process")
        yield
        return
    root.mkdir(parents=True, exist_ok=True)
    path = root / ".workspace.lock"
    descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("Workspace lock must be an ordinary file")
        if _fingerprint(os.fstat(descriptor)) != _ordinary_stat(path):
            raise ValueError("Workspace lock changed before acquisition")
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        locks[root] = (os.getpid(), descriptor)
        try:
            yield
        finally:
            locks.pop(root, None)
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


@contextmanager
def verified_session(root: Path):
    """Hold one workspace lock and discard all cached inputs at outermost exit."""
    root = Path(root).expanduser().resolve()
    existing = _sessions().get(root)
    if existing is not None:
        existing._check_owner()
        yield existing
        return
    already_locked = root in getattr(_STATE, "locks", {})
    with workspace_lock(root):
        session = VerifiedSession(root)
        session.statistics["lock_acquisitions"] = 0 if already_locked else 1
        _sessions()[root] = session
        try:
            yield session
        finally:
            _sessions().pop(root, None)
            session._close()


def digest(path: Path) -> str:
    path = _absolute(path)
    session = _session(path)
    if session is not None:
        return session._entry(path, keep_bytes=False).digest
    return _verified_read(path, keep_bytes=False)[1]


def read_json(path: Path, expected: str | None = None) -> Any:
    path = _absolute(path)
    session = _session(path)
    if session is not None:
        entry = session._entry(path)
        if expected is not None and entry.digest != expected:
            raise ValueError("Missing or modified committed artifact: " + str(path))
        return _copy(session._parse(entry, "json"))
    _, actual, raw = _verified_read(path, keep_bytes=True)
    if expected is not None and actual != expected:
        raise ValueError("Missing or modified committed artifact: " + str(path))
    return json.loads(raw.decode("utf-8"))


def read_jsonl(path: Path, expected: str | None = None) -> list[dict]:
    path = _absolute(path)
    session = _session(path)
    if session is not None:
        entry = session._entry(path)
        if expected is not None and entry.digest != expected:
            raise ValueError("Missing or modified committed artifact: " + str(path))
        return _copy(session._parse(entry, "jsonl"))
    _, actual, raw = _verified_read(path, keep_bytes=True)
    if expected is not None and actual != expected:
        raise ValueError("Missing or modified committed artifact: " + str(path))
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return [json.loads(line) for line in text.split("\n") if line]


def read_text(path: Path) -> str:
    # Authored labels, mutable reviews and journals always get a fresh read.
    path = _absolute(path)
    _, _, raw = _verified_read(path, keep_bytes=True)
    return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def source_records(path: Path, expected: str, count: int, validator):
    """Return immutable validated source rows, rebound to the current manifest."""
    path = _absolute(path)
    session = _session(path)
    if session is None:
        records = [validator(row) for row in read_jsonl(path, expected)]
    else:
        entry = session._entry(path)
        if entry.digest != expected:
            raise ValueError("Missing or modified committed artifact: " + str(path))
        if entry.validated_source:
            session.statistics["snapshot_cache_hits"] += 1
            records = entry.parsed
        else:
            parsed = session._parse(entry, "jsonl")
            records = tuple(MappingProxyType(validator(_copy(row))) for row in parsed)
            # Replace the parsed source with its validated immutable equivalent;
            # retain neither duplicate parsed rows nor the bulk raw bytes.
            entry.parsed = records
            entry.validated_source = True
            session.statistics["snapshot_validations"] += 1
    if len(records) != count or len({row["caption_id"] for row in records}) != len(records):
        raise ValueError("Source snapshot count or unique IDs differ")
    return records
