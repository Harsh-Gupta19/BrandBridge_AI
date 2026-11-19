"""First-read timestamp movement never permits changed data or identity to pass."""

from __future__ import annotations

import hashlib
import os
import stat

import pytest

from app.ml.training.caption_annotation import verified_io as io


@pytest.fixture
def artifact(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    path = root / "workspace.json"
    raw = b'{"value":"original"}'
    path.write_bytes(raw)
    return root, path, raw


def alter_after_read(monkeypatch, path, mutation, *, repeat=False):
    original_read = os.read
    inode = path.stat().st_ino
    reads = []

    def read(descriptor, length):
        raw = original_read(descriptor, length)
        if raw and os.fstat(descriptor).st_ino == inode:
            reads.append(raw)
            if repeat or len(reads) == 1:
                mutation()
        return raw

    monkeypatch.setattr(io.os, "read", read)
    return reads


@pytest.mark.parametrize("mtime_shift_ns", [0, -108])
def test_timestamp_tick_requires_matching_stable_reread_and_counts_both_reads(
    artifact, monkeypatch, mtime_shift_ns
):
    root, path, raw = artifact
    original = path.stat()
    reads = alter_after_read(
        monkeypatch,
        path,
        lambda: os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns + mtime_shift_ns)),
    )
    attempts = []
    original_attempt = io._read_attempt

    def attempt(*args, **kwargs):
        result = original_attempt(*args, **kwargs)
        attempts.append(result)
        return result

    monkeypatch.setattr(io, "_read_attempt", attempt)
    with io.verified_session(root) as session:
        assert io.read_json(path, hashlib.sha256(raw).hexdigest()) == {"value": "original"}
        assert io.read_json(path) == {"value": "original"}
        assert session.statistics["metadata_retries"] == 1
        assert session.statistics["files_read"] == 2
        assert session.statistics["hashes_computed"] == 2
        assert session.statistics["bytes_read"] == 2 * len(raw)
        assert session.statistics["cache_misses"] == 1
        assert session.statistics["cache_hits"] == 1
    assert reads == [raw, raw]
    assert attempts[0].raw is None
    assert attempts[1].raw == raw
    assert attempts[0].before[:4] == attempts[0].after_path[:4]
    assert attempts[0].after_path[4] == original.st_mtime_ns + mtime_shift_ns
    assert attempts[0].before[-1] != attempts[0].after_path[-1]


@pytest.mark.parametrize("mtime_shift_ns", [0, -108])
def test_same_size_content_change_with_timestamp_movement_is_rejected(
    artifact, monkeypatch, mtime_shift_ns
):
    root, path, raw = artifact
    original = path.stat()

    def mutate():
        path.write_bytes(raw.replace(b"original", b"modified"))
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns + mtime_shift_ns))

    reads = alter_after_read(monkeypatch, path, mutate)
    with io.verified_session(root) as session:
        with pytest.raises(ValueError, match="changed"):
            io.read_json(path)
        assert session.statistics["metadata_retries"] == 1
        assert session.statistics["files_read"] == 2
        assert session.statistics["hashes_computed"] == 2
        assert not session._entries
    assert reads == [raw, raw.replace(b"original", b"modified")]
    assert path.stat().st_size == original.st_size
    assert path.stat().st_mtime_ns == original.st_mtime_ns + mtime_shift_ns


def test_second_ctime_tick_is_rejected_without_another_retry(artifact, monkeypatch):
    root, path, raw = artifact
    original = path.stat()
    reads = alter_after_read(
        monkeypatch,
        path,
        lambda: os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns)),
        repeat=True,
    )
    with io.verified_session(root) as session:
        with pytest.raises(ValueError, match="changed while reading"):
            io.read_json(path)
        assert session.statistics["metadata_retries"] == 1
        assert session.statistics["files_read"] == 2
        assert not session._entries
    assert reads == [raw, raw]


@pytest.mark.parametrize("mutation", ["identity", "mode"])
def test_other_fingerprint_changes_are_rejected_without_retry(artifact, monkeypatch, mutation):
    root, path, raw = artifact
    original = path.stat()

    def mutate():
        if mutation == "identity":
            replacement = path.with_name("replacement.json")
            replacement.write_bytes(raw)
            os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
            os.replace(replacement, path)
        else:
            path.chmod(stat.S_IMODE(original.st_mode) ^ stat.S_IXUSR)

    reads = alter_after_read(monkeypatch, path, mutate)
    with io.verified_session(root) as session:
        with pytest.raises(ValueError, match="changed while reading"):
            io.read_json(path)
        assert session.statistics["metadata_retries"] == 0
        assert session.statistics["files_read"] == 1
        assert not session._entries
    assert reads == [raw]


def test_metadata_recovery_still_requires_current_expected_hash(artifact, monkeypatch):
    root, path, _ = artifact
    original = path.stat()
    alter_after_read(
        monkeypatch,
        path,
        lambda: os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns)),
    )
    with io.verified_session(root) as session:
        with pytest.raises(ValueError, match="modified committed artifact"):
            io.read_json(path, "0" * 64)
        assert session.statistics["metadata_retries"] == 1
