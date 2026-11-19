"""Fixture-only checks for verified I/O and the complete caption checkpoint."""

from __future__ import annotations

import csv
import fcntl
import json
import multiprocessing
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

import pytest
from test_caption_annotation_workflow import (
    annotation,
    batch_rows,
    labels_file,
    metadata,
    read_jsonl,
    record,
)

from app.ml.training.caption_annotation import execution, reporting, verified_io
from app.ml.training.caption_annotation import workspace as store
from app.ml.training.caption_annotation.contracts import file_hash, validate_annotation


@pytest.fixture
def workspace_factory(tmp_path):
    """Create only invented captions, with a completed 25+25 calibration."""

    def create(name="workspace", *, total=75):
        root = tmp_path / name
        store.init_workspace(root)
        sources = [record(i, platform="INSTAGRAM" if i < 25 else "YOUTUBE") for i in range(total)]
        store.register_snapshot(root, sources, metadata())
        calibration = store.prepare_batch(root, calibration=True)
        store.complete_batch(
            root,
            calibration["batch_id"],
            labels_file(tmp_path, batch_rows(root, calibration), name=name + "_calibration.jsonl"),
        )
        return root

    return create


def authored_checkpoint(tmp_path, root, batch, *, name="checkpoint"):
    """Reverse input order to exercise manifest ordering during validation."""
    labels = [annotation(row) for row in batch_rows(root, batch)]
    labels[-1].update(category_confidence="medium", review_note="Fixture uncertainty reviewed")
    authored = tmp_path / (name + "_labels.jsonl")
    authored.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in reversed(labels)),
        encoding="utf-8",
    )
    review = {
        "batch_id": batch["batch_id"],
        "review_type": "AI_consistency_review",
        "notes": "Invented fixture AI review; no human-review claim",
        "rows": [
            {
                "caption_id": row["caption_id"],
                "decision": "retain",
                "note": "Checked fixture subject, evidence and meaningful prose language",
            }
            for row in labels
        ],
    }
    quality = tmp_path / (name + "_quality.json")
    quality.write_text(json.dumps(review), encoding="utf-8")
    return authored, quality, labels, review


def assert_unlocked(root):
    with (root / ".workspace.lock").open("a", encoding="utf-8") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def source_path(root):
    return root / "inputs" / "pool_v1" / "records.jsonl"


def track_source_reads(monkeypatch, source):
    """Count physical read/hash operations independently of reported counters."""
    opened = []
    original = verified_io._verified_read

    def tracked(path, *, keep_bytes):
        result = original(path, keep_bytes=keep_bytes)
        if path == source:
            opened.append(result[1])
        return result

    monkeypatch.setattr(verified_io, "_verified_read", tracked)
    return opened


def test_checkpoint_preserves_labels_exports_qc_and_pending_coverage(workspace_factory, tmp_path):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10, seed=17)
    authored, quality, labels, review = authored_checkpoint(tmp_path, root, batch)
    result = execution.finish_checkpoint(root, batch["batch_id"], authored, quality, next_size=500)

    assert set(result) >= {
        "completion",
        "combined",
        "review",
        "next_batch",
        "io_statistics",
        "timings",
    }
    assert result["completion"]["record_count"] == 10
    committed = read_jsonl(root / "batches" / batch["batch_id"] / "annotations.jsonl")
    source_lookup = {row["caption_id"]: row for row in batch_rows(root, batch)}
    assert committed == [
        validate_annotation(row, source_lookup[row["caption_id"]]) for row in labels
    ]
    assert [row["caption_id"] for row in committed] == batch["caption_ids"]
    assert result["completion"]["human_review_status"] == "not_reviewed"

    combined = result["combined"]
    assert (combined["source_total"], combined["completed_rows"], combined["pending_rows"]) == (
        75,
        60,
        15,
    )
    directory = Path(combined["output_directory"])
    exported = read_jsonl(directory / "annotations.jsonl")
    assert len(exported) == 60
    assert all(row["human_review_status"] == "not_reviewed" for row in exported)
    assert {row["caption_id"] for row in committed} <= {row["caption_id"] for row in exported}
    with (directory / "pending.csv").open(encoding="utf-8-sig", newline="") as stream:
        pending_ids = {row["caption_id"] for row in csv.DictReader(stream)}
    assert len(pending_ids) == 15
    assert pending_ids == set(result["next_batch"]["caption_ids"])
    assert pending_ids.isdisjoint(row["caption_id"] for row in exported)
    for name, digest in combined["files"].items():
        assert file_hash(directory / name) == digest

    review_directory = Path(result["review"]["output_directory"])
    assert json.loads((review_directory / "ai_consistency_review.json").read_text()) == review
    assert result["review"]["ai_reviewed_rows"] == 10
    with (review_directory / "human_review_template.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        human = list(csv.DictReader(stream))
    assert all(row["human_category"] == row["human_review_status"] == "" for row in human)
    assert "60" in (root / "START_HERE.html").read_text()
    assert result["next_batch"]["requested_size"] == 500
    assert result["next_batch"]["record_count"] == 15
    assert all(
        isinstance(seconds, (int, float)) and seconds >= 0 for seconds in result["timings"].values()
    )
    assert_unlocked(root)


@pytest.mark.parametrize(
    "invalid", ["missing_uncertain", "missing_clear", "wrong_batch", "human", "duplicate"]
)
def test_checkpoint_invalid_qc_is_rejected_before_any_completion(
    workspace_factory, tmp_path, invalid
):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10)
    authored, quality, _, review = authored_checkpoint(tmp_path, root, batch)
    if invalid == "missing_uncertain":
        review["rows"].pop()
    elif invalid == "missing_clear":
        review["rows"].pop(0)
    elif invalid == "wrong_batch":
        review["batch_id"] = "another-batch"
    elif invalid == "human":
        review["review_type"] = "human_review"
    else:
        review["rows"].append(deepcopy(review["rows"][0]))
    quality.write_text(json.dumps(review))
    with pytest.raises(ValueError):
        execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    folder = root / "batches" / batch["batch_id"]
    assert not (folder / "completion.json").exists()
    assert not (folder / "annotations.jsonl").exists()
    assert len(list((root / "batches").iterdir())) == 2
    assert not list((root / "reviews").iterdir())
    assert not list((root / "combined").iterdir())
    assert store.status(root)["current_complete"] == 50
    assert_unlocked(root)


def test_checkpoint_invalid_labels_leave_existing_active_batch_untouched(
    workspace_factory, tmp_path
):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10)
    authored, quality, labels, _ = authored_checkpoint(tmp_path, root, batch)
    labels[-1]["evidence"] = "Evidence absent from all invented captions"
    authored.write_text("\n".join(json.dumps(row) for row in labels))
    with pytest.raises(ValueError):
        execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    assert not (root / "batches" / batch["batch_id"] / "completion.json").exists()
    assert store.status(root)["active_batch"] == batch["batch_id"]
    assert len(list((root / "batches").iterdir())) == 2
    assert_unlocked(root)


def test_checkpoint_failure_releases_lock_and_resumes_committed_completion(
    workspace_factory, tmp_path, monkeypatch
):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10)
    authored, quality, _, _ = authored_checkpoint(tmp_path, root, batch)
    original = reporting.publish_review

    def interrupted(*args, **kwargs):
        raise OSError("Fixture publication interruption")

    monkeypatch.setattr(reporting, "publish_review", interrupted)
    with pytest.raises(OSError, match="Fixture publication interruption"):
        execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    completion_path = root / "batches" / batch["batch_id"] / "completion.json"
    completion_bytes = completion_path.read_bytes()
    assert_unlocked(root)
    assert store.status(root)["current_complete"] == 60
    monkeypatch.setattr(reporting, "publish_review", original)
    result = execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    assert completion_path.read_bytes() == completion_bytes
    assert result["combined"]["completed_rows"] == 60
    assert result["next_batch"]["record_count"] == 15
    assert_unlocked(root)


def test_completed_checkpoint_resumes_existing_200_batch_with_original_seed(
    workspace_factory, tmp_path
):
    root = workspace_factory(total=570)
    completed = store.prepare_batch(root, size=10)
    authored, quality, _, _ = authored_checkpoint(tmp_path, root, completed)
    store.complete_batch(root, completed["batch_id"], authored)
    active = store.prepare_batch(root, size=200, seed=97)
    manifest = root / "batches" / active["batch_id"] / "manifest.json"
    # Historical manifests predate policy versioning and remain valid on resume.
    old_manifest = json.loads(manifest.read_text())
    old_manifest.pop("batch_policy_version", None)
    manifest.write_text(json.dumps(old_manifest))
    before = manifest.read_bytes()
    result = execution.finish_checkpoint(
        root, completed["batch_id"], authored, quality, next_size=500, seed=42
    )
    assert result["next_batch"] == old_manifest
    assert result["next_batch"]["requested_size"] == 200
    assert result["next_batch"]["seed"] == 97
    assert manifest.read_bytes() == before
    assert len(list((root / "batches").iterdir())) == 3


def test_regular_500_allocation_is_disjoint_and_records_policy_version(workspace_factory):
    root = workspace_factory(total=560)
    manifest = store.prepare_batch(root, size=500, seed=11)
    assert manifest["requested_size"] == manifest["record_count"] == 500
    assert manifest["batch_policy_version"] == "v2_500"
    assert len(set(manifest["caption_ids"])) == 500
    progress = store.status(root)
    assert (progress["current_complete"], progress["remaining"]) == (50, 510)
    assert store.prepare_batch(root, size=500, seed=11) == manifest


@pytest.mark.parametrize("size", [0, 501, True, 1.5])
def test_invalid_regular_size_refused_before_allocation(workspace_factory, size):
    root = workspace_factory()
    with pytest.raises(ValueError):
        store.prepare_batch(root, size=size)
    assert len(list((root / "batches").iterdir())) == 1


def test_calibration_remains_50_with_a_500_requested_size(tmp_path):
    root = tmp_path / "calibration"
    store.init_workspace(root)
    sources = [record(i, platform="INSTAGRAM" if i < 30 else "YOUTUBE") for i in range(60)]
    store.register_snapshot(root, sources, metadata())
    batch = store.prepare_batch(root, size=500, calibration=True)
    assert batch["requested_size"] == batch["record_count"] == 50
    assert batch["platform_counts"] == {"INSTAGRAM": 25, "YOUTUBE": 25}


def test_invalid_next_size_does_not_commit_current_batch(workspace_factory, tmp_path):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10)
    authored, quality, _, _ = authored_checkpoint(tmp_path, root, batch)
    with pytest.raises(ValueError):
        execution.finish_checkpoint(root, batch["batch_id"], authored, quality, next_size=501)
    assert not (root / "batches" / batch["batch_id"] / "completion.json").exists()
    assert len(list((root / "batches").iterdir())) == 2


def test_mutable_working_files_cannot_change_the_validated_checkpoint(
    workspace_factory, tmp_path, monkeypatch
):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10)
    authored, quality, labels, review = authored_checkpoint(tmp_path, root, batch)
    original_complete = store.complete_batch

    def change_working_files_then_complete(*args, **kwargs):
        authored.write_text("[]")
        quality.write_text('{"review_type": "human_review"}')
        return original_complete(*args, **kwargs)

    monkeypatch.setattr(store, "complete_batch", change_working_files_then_complete)
    result = execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    committed = read_jsonl(root / "batches" / batch["batch_id"] / "annotations.jsonl")
    assert [row["caption_id"] for row in committed] == [row["caption_id"] for row in labels]
    assert committed[-1]["review_note"] == labels[-1]["review_note"]
    published = Path(result["review"]["output_directory"]) / "ai_consistency_review.json"
    assert json.loads(published.read_text()) == review


def test_final_checkpoint_has_no_next_batch(workspace_factory, tmp_path):
    root = workspace_factory(total=60)
    batch = store.prepare_batch(root, size=10)
    authored, quality, _, _ = authored_checkpoint(tmp_path, root, batch)
    result = execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    assert result["next_batch"] is None
    assert result["combined"]["pending_rows"] == 0
    assert result["combined"]["completed_rows"] == 60
    assert store.status(root)["fully_annotated"] is True
    assert store.status(root)["active_batch"] is None
    assert len(list((root / "batches").iterdir())) == 2


def test_checkpoint_physically_reads_and_validates_source_once_across_all_stages(
    workspace_factory, tmp_path, monkeypatch
):
    root = workspace_factory()
    batch = store.prepare_batch(root, size=10)
    authored, quality, _, _ = authored_checkpoint(tmp_path, root, batch)
    opened = track_source_reads(monkeypatch, source_path(root))
    result = execution.finish_checkpoint(root, batch["batch_id"], authored, quality)
    assert len(opened) == 1
    statistics = result["io_statistics"]
    assert statistics["snapshot_validations"] == 1
    assert statistics["snapshot_cache_hits"] >= 3
    assert statistics["cache_hits"] > 0
    assert statistics["lock_acquisitions"] == 1


def test_verified_reads_reuse_hashes_and_return_independent_json(workspace_factory, monkeypatch):
    root = workspace_factory()
    source = source_path(root)
    opened = track_source_reads(monkeypatch, source)
    with store.verified_session(root) as session:
        _, manifest = store._snapshot(root)
        first = store._read_json(root / "inputs" / "pool_v1" / "manifest.json")
        first["source_metadata"]["user"] = "changed-by-caller"
        first["platform_counts"].clear()
        rows = store._read_jsonl(source)
        rows[0]["caption"] = "Changed only in caller memory"
        baseline = deepcopy(session.statistics)
        store._file_matches(source, manifest["records_sha256"])
        store._snapshot(root)
        second = store._read_json(root / "inputs" / "pool_v1" / "manifest.json")
        restored = store._read_jsonl(source)
        assert second["source_metadata"]["user"] == "trainer"
        assert second["platform_counts"]
        assert restored[0]["caption"] != "Changed only in caller memory"
        assert session.statistics["hashes_computed"] == baseline["hashes_computed"]
        assert session.statistics["files_read"] == baseline["files_read"]
    assert len(opened) == 1
    assert_unlocked(root)


def test_expected_hash_change_cannot_reuse_a_previous_success(workspace_factory):
    root = workspace_factory()
    source = source_path(root)
    with store.verified_session(root):
        _, manifest = store._snapshot(root)
        store._file_matches(source, manifest["records_sha256"])
        with pytest.raises(ValueError):
            store._file_matches(source, "0" * 64)


@pytest.mark.parametrize("artifact", ["source", "guide", "batch_input", "annotations"])
def test_cached_artifact_tampering_blocks_completion_and_new_allocation(
    workspace_factory, tmp_path, artifact
):
    root = workspace_factory()
    completed = store.prepare_batch(root, size=5)
    store.complete_batch(
        root,
        completed["batch_id"],
        labels_file(tmp_path, batch_rows(root, completed), name="earlier_labels.jsonl"),
    )
    batch = store.prepare_batch(root, size=10)
    authored, _, _, _ = authored_checkpoint(tmp_path, root, batch)
    target = {
        "source": source_path(root),
        "guide": root / "guides" / "v1" / "annotation_guide.json",
        "batch_input": root / "batches" / batch["batch_id"] / "input.jsonl",
        "annotations": root / "batches" / completed["batch_id"] / "annotations.jsonl",
    }[artifact]
    with store.verified_session(root):
        records, snapshot = store._snapshot(root)
        store._batches(root, records, snapshot)
        target.write_bytes(target.read_bytes() + b"\n")
        with pytest.raises(ValueError):
            store.complete_batch(root, batch["batch_id"], authored)
        with pytest.raises(ValueError):
            store.prepare_batch(root, size=10)
    assert not (root / "batches" / batch["batch_id"] / "completion.json").exists()
    assert len(list((root / "batches").iterdir())) == 3
    assert_unlocked(root)


def test_same_size_and_restored_mtime_tampering_invalidates_source(workspace_factory):
    root = workspace_factory()
    source = source_path(root)
    with store.verified_session(root) as session:
        store._snapshot(root)
        before = source.stat()
        raw = source.read_bytes()
        changed = raw.replace(b"Phone setting tip", b"Ph0ne setting tip", 1)
        assert changed != raw and len(changed) == len(raw)
        source.write_bytes(changed)
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert source.stat().st_size == before.st_size
        assert source.stat().st_mtime_ns == before.st_mtime_ns
        with pytest.raises(ValueError):
            store._snapshot(root)
        assert session.statistics["cache_invalidations"] >= 1


def test_inode_replacement_with_identical_bytes_is_reverified(workspace_factory):
    root = workspace_factory()
    source = source_path(root)
    original_bytes = source.read_bytes()
    with store.verified_session(root) as session:
        store._snapshot(root)
        baseline = deepcopy(session.statistics)
        before = source.stat()
        replacement = source.with_name("replacement.jsonl")
        replacement.write_bytes(original_bytes)
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(replacement, source)
        assert source.stat().st_ino != before.st_ino
        store._snapshot(root)
        assert session.statistics["files_read"] > baseline["files_read"]
        assert session.statistics["hashes_computed"] > baseline["hashes_computed"]
        assert session.statistics["cache_invalidations"] > baseline["cache_invalidations"]


def test_symlink_replacement_is_rejected_even_with_identical_target_bytes(workspace_factory):
    root = workspace_factory()
    source = source_path(root)
    with store.verified_session(root):
        store._snapshot(root)
        moved = source.with_name("moved_source.jsonl")
        source.rename(moved)
        source.symlink_to(moved)
        with pytest.raises(ValueError):
            store._snapshot(root)


def test_source_replaced_during_physical_read_is_not_cached(workspace_factory, monkeypatch):
    root = workspace_factory()
    source = source_path(root)
    original_bytes = source.read_bytes()
    replacement = source.with_name("replacement.jsonl")
    replacement.write_bytes(original_bytes)
    before = source.stat()
    original_read = verified_io.os.read
    replaced = False

    def replacing_read(descriptor, size):
        nonlocal replaced
        content = original_read(descriptor, size)
        current = os.fstat(descriptor)
        if (
            content
            and not replaced
            and (current.st_dev, current.st_ino) == (before.st_dev, before.st_ino)
        ):
            replaced = True
            os.replace(replacement, source)
        return content

    monkeypatch.setattr(verified_io.os, "read", replacing_read)
    with store.verified_session(root):
        with pytest.raises(ValueError):
            store._snapshot(root)
        assert replaced
    monkeypatch.setattr(verified_io.os, "read", original_read)
    # A failed read must leave a subsequent independent session usable.
    with store.verified_session(root):
        records, _ = store._snapshot(root)
        assert len(records) == 75
    assert_unlocked(root)


def test_verified_session_cache_does_not_survive_context_exit(workspace_factory, monkeypatch):
    root = workspace_factory()
    opened = track_source_reads(monkeypatch, source_path(root))
    with store.verified_session(root) as first:
        store._snapshot(root)
        store._snapshot(root)
    with store.verified_session(root) as second:
        store._snapshot(root)
    assert len(opened) == 2
    assert first is not second
    assert first.statistics["snapshot_validations"] == 1
    assert second.statistics["snapshot_validations"] == 1


def test_session_for_one_root_does_not_cache_another_roots_reads(workspace_factory, monkeypatch):
    first = workspace_factory("first")
    second = workspace_factory("second", total=80)
    opened = track_source_reads(monkeypatch, source_path(second))
    with store.verified_session(first):
        store._snapshot(first)
        assert len(store._snapshot(second)[0]) == 80
        assert len(store._snapshot(second)[0]) == 80
    assert len(opened) >= 2


def test_session_cache_is_not_shared_with_a_worker_thread(workspace_factory, monkeypatch):
    root = workspace_factory()
    opened = track_source_reads(monkeypatch, source_path(root))
    with store.verified_session(root):
        store._snapshot(root)
        with ThreadPoolExecutor(max_workers=1) as executor:
            assert len(executor.submit(store._snapshot, root).result(timeout=5)[0]) == 75
        store._snapshot(root)
    assert len(opened) >= 2
    assert_unlocked(root)


def test_forked_process_cannot_use_the_parents_verified_session(workspace_factory):
    root = workspace_factory()
    context = multiprocessing.get_context("fork")

    def inspect_in_child(connection):
        try:
            store._snapshot(root)
        except ValueError:
            connection.send("ownership_rejected")
        else:
            connection.send("inherited_cache_used")
        finally:
            connection.close()

    with store.verified_session(root):
        store._snapshot(root)
        receive, send = context.Pipe(duplex=False)
        process = context.Process(target=inspect_in_child, args=(send,))
        process.start()
        send.close()
        try:
            assert receive.poll(5), "Child must fail closed without waiting on the parent lock"
            assert receive.recv() == "ownership_rejected"
            process.join(timeout=5)
            assert process.exitcode == 0
        finally:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            receive.close()
        assert len(store._snapshot(root)[0]) == 75
    assert_unlocked(root)


def test_standalone_calls_keep_verifying_instead_of_reusing_session_state(
    workspace_factory, monkeypatch
):
    root = workspace_factory()
    source = source_path(root)
    opened = track_source_reads(monkeypatch, source)
    first, _ = store._snapshot(root)
    second, _ = store._snapshot(root)
    assert len(first) == len(second) == 75
    assert len(opened) >= 2
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        store.status(root)


def test_verified_session_exception_releases_lock_and_discards_cached_bytes(workspace_factory):
    root = workspace_factory()
    with pytest.raises(RuntimeError, match="Fixture interrupted session"):
        with store.verified_session(root):
            store._snapshot(root)
            raise RuntimeError("Fixture interrupted session")
    assert_unlocked(root)
    source = source_path(root)
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        store.status(root)
