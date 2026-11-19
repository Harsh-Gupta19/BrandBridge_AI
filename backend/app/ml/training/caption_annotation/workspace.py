"""Immutable local workspaces for direct, caption-only Codex annotation.

No inference, external API, database write or human-label claim occurs here. Each
committed package is verified before it contributes to allocation or coverage.
"""

from __future__ import annotations

import json
import os
import uuid
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .contracts import (
    GUIDE_VERSION,
    caption_hash,
    csv_text,
    extract_hashtags,
    file_hash,
    validate_annotation,
    validate_source_metadata,
    validate_source_record,
)
from .verified_io import (
    digest,
    read_json,
    read_jsonl,
    read_text,
    source_records,
    workspace_lock,
)
from .verified_io import (
    verified_session as verified_session,
)

MARKER = "caption_annotation_workspace_v1"
FOLDERS = ("inputs", "guides", "batches", "reviews", "combined", "progress", "legacy", "logs")
ASSET_NAMES = ("taxonomy.json", "annotation_guide.json")
LEGACY_NAMES = (
    "annotated_captions.json",
    "annotated_captions.csv",
    "annotated_caption_reading_page.html",
    "annotation_summary.json",
    "annotation_manifest.json",
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _unique(prefix: str) -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + prefix + "_" + uuid.uuid4().hex[:8]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def _jsonl(rows: list[dict]) -> str:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n" for row in rows
    )


def _read_json(path: Path, expected: str | None = None) -> Any:
    try:
        return read_json(path, expected)
    except (OSError, ValueError) as error:
        raise ValueError(
            "Missing or invalid workspace JSON: " + str(path) + "; " + str(error)
        ) from error


def _read_jsonl(path: Path, expected: str | None = None) -> list[dict]:
    try:
        # Split on LF only: Unicode paragraph separators are valid caption data.
        return read_jsonl(path, expected)
    except (OSError, ValueError) as error:
        raise ValueError(
            "Missing or invalid workspace JSONL: " + str(path) + "; " + str(error)
        ) from error


def _new_file(path: Path, content: str | bytes) -> None:
    """Commit a complete file without ever replacing an existing different file."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.is_symlink() or path.read_bytes() != raw:
            raise ValueError("Refusing to overwrite an existing artifact: " + str(path))
        return
    pending = path.with_name("." + path.name + ".pending_" + uuid.uuid4().hex)
    with pending.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        # Link is exclusive, unlike os.replace, which can overwrite a concurrent writer.
        os.link(pending, path)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != raw:
            raise ValueError("Concurrent artifact write differs: " + str(path)) from None
    finally:
        pending.unlink(missing_ok=True)
    if path.read_bytes() != raw:
        raise OSError("Artifact readback differs: " + str(path))


_locked = workspace_lock


def _root(root: Path) -> Path:
    return Path(root).expanduser().resolve()


def _file_matches(path: Path, expected: str) -> None:
    try:
        actual = digest(path)
    except (OSError, ValueError) as error:
        raise ValueError(
            "Missing or modified committed artifact: " + str(path) + "; " + str(error)
        ) from error
    # An unchanged file can be bound to a changed manifest. Never cache this
    # comparison or replace the actual digest with a previous expected value.
    if actual != expected:
        raise ValueError("Missing or modified committed artifact: " + str(path))


def _workspace(root: Path) -> dict:
    marker = _read_json(root / "workspace.json")
    if (
        marker.get("marker") != MARKER
        or marker.get("allowed_creator_roles") != ["pool"]
        or marker.get("guide_version") != GUIDE_VERSION
    ):
        raise ValueError("Workspace marker or protected-data policy differs")
    for name, expected in marker["guide_hashes"].items():
        if name not in ASSET_NAMES:
            raise ValueError("Unknown guide binding")
        _file_matches(root / "guides" / GUIDE_VERSION / name, expected)
    if set(marker["guide_hashes"]) != set(ASSET_NAMES):
        raise ValueError("Workspace guide bindings are incomplete")
    return marker


def _legacy_ids(root: Path) -> set[str]:
    folder = root / "legacy" / "v1_2000"
    if not folder.exists():
        return set()
    manifest = _read_json(folder / "manifest.json")
    for name, expected in manifest["files"].items():
        if name not in LEGACY_NAMES:
            raise ValueError("Unexpected legacy artifact binding")
        _file_matches(folder / name, expected)
    rows = _read_json(
        folder / "annotated_captions.json", manifest["files"].get("annotated_captions.json")
    )
    if not isinstance(rows, list):
        raise ValueError("Legacy annotation input must be a list")
    identities = [row.get("caption_id", row.get("post_id")) for row in rows]
    if any(not isinstance(value, str) or not value for value in identities):
        raise ValueError("Legacy caption identifiers are missing")
    if len(set(identities)) != len(identities) or len(rows) != manifest["record_count"]:
        raise ValueError("Legacy identifiers or record count differ")
    return set(identities)


def init_workspace(root: Path, *, legacy_dir: Path | None = None) -> dict:
    """Create versioned guides and optionally preserve the earlier 2000-row draft."""
    root = _root(root)
    with _locked(root):
        if (root / "workspace.json").exists():
            marker = _workspace(root)
            _legacy_ids(root)
            if legacy_dir is not None:
                legacy_source = Path(legacy_dir).expanduser().resolve()
                legacy_manifest = root / "legacy" / "v1_2000" / "manifest.json"
                if not legacy_manifest.exists() or _read_json(legacy_manifest)[
                    "source_directory"
                ] != str(legacy_source):
                    raise ValueError(
                        "Workspace already initialised with a different legacy binding"
                    )
            return marker
        allowed_names = set(FOLDERS) | {".workspace.lock"}
        if any(path.name not in allowed_names for path in root.iterdir()):
            raise ValueError("Destination contains unrelated files; use an empty workspace")
        for name in FOLDERS:
            (root / name).mkdir(exist_ok=True)
        assets = Path(__file__).parent / "assets"
        guide_hashes = {}
        for name in ASSET_NAMES:
            raw = (assets / name).read_bytes()
            _new_file(root / "guides" / GUIDE_VERSION / name, raw)
            guide_hashes[name] = file_hash(root / "guides" / GUIDE_VERSION / name)
        if legacy_dir is not None:
            legacy_source = Path(legacy_dir).expanduser().resolve()
            if not (legacy_source / "annotated_captions.json").is_file():
                raise ValueError("Legacy directory needs annotated_captions.json")
            legacy_rows = _read_json(legacy_source / "annotated_captions.json")
            if not isinstance(legacy_rows, list) or any(
                not isinstance(row, dict) or row.get("creator_role") != "pool"
                for row in legacy_rows
            ):
                raise ValueError("Legacy import accepts explicit pool-only caption records")
            folder = root / "legacy" / "v1_2000"
            folder.mkdir(exist_ok=True)
            copied = {}
            for name in LEGACY_NAMES:
                file = legacy_source / name
                if file.is_file():
                    if file.is_symlink():
                        raise ValueError("Legacy artifacts must be ordinary files")
                    _new_file(folder / name, file.read_bytes())
                    copied[name] = file_hash(folder / name)
            rows = _read_json(folder / "annotated_captions.json")
            _new_file(
                folder / "manifest.json",
                _json(
                    {
                        "source_directory": str(legacy_source),
                        "record_count": len(rows),
                        "status": "legacy_draft_not_aligned",
                        "human_review_status": "not_reviewed",
                        "files": copied,
                    }
                ),
            )
            _legacy_ids(root)
        marker = {
            "marker": MARKER,
            "created_at": _now(),
            "guide_version": GUIDE_VERSION,
            "guide_hashes": guide_hashes,
            "allowed_creator_roles": ["pool"],
            "excluded_creator_roles": ["test_only"],
            "execution": "direct_codex",
            "database_writes": False,
            "external_api_calls": False,
            "deduplication_policy": "row-wise; exact hashes recorded; no automatic semantic reuse",
            "legacy_policy": "Preserved draft; current-guide completion requires reannotation",
        }
        _new_file(root / "workspace.json", _json(marker))
        return _workspace(root)


def register_snapshot(root: Path, records: list[dict], metadata: dict) -> dict:
    """Bind one immutable pool-only snapshot after source and identity validation."""
    root = _root(root)
    with _locked(root):
        _workspace(root)
        validate_source_metadata(metadata)
        if not records:
            raise ValueError("Source snapshot must contain at least one pool caption")
        checked = [validate_source_record(record) for record in records]
        checked.sort(key=lambda record: record["caption_id"])
        if len({record["caption_id"] for record in checked}) != len(checked):
            raise ValueError("Duplicate caption IDs in source snapshot")
        legacy_ids = _legacy_ids(root)
        legacy_folder = root / "legacy" / "v1_2000"
        if legacy_ids:
            source_lookup = {record["caption_id"]: record for record in checked}
            for row in _read_json(legacy_folder / "annotated_captions.json"):
                key = row.get("caption_id", row.get("post_id"))
                if key not in source_lookup or row.get("caption") != source_lookup[key]["caption"]:
                    raise ValueError("Legacy captions do not match the current pool snapshot")
        raw = _jsonl(checked)
        digest = caption_hash(raw)
        target = root / "inputs" / "pool_v1"
        if target.exists():
            old = _read_json(target / "manifest.json")
            _file_matches(target / "records.jsonl", old["records_sha256"])
            if old["records_sha256"] != digest:
                raise ValueError("A different source snapshot is already registered")
            return old
        manifest = {
            "snapshot_id": "pool_v1",
            "created_at": _now(),
            "record_count": len(checked),
            "records_sha256": digest,
            "source_metadata": metadata,
            "provenance_counts": dict(Counter(row["data_provenance"] for row in checked)),
            "platform_counts": dict(Counter(row["platform"] for row in checked)),
            "exact_unique_captions": len({row["caption_sha256"] for row in checked}),
            "reserved_test_captions": "excluded",
        }
        pending = root / "inputs" / (".pending_" + uuid.uuid4().hex)
        pending.mkdir()
        _new_file(pending / "records.jsonl", raw)
        _new_file(pending / "manifest.json", _json(manifest))
        os.rename(pending, target)
        return manifest


def _snapshot(root: Path) -> tuple[Sequence[Mapping[str, Any]], dict]:
    _workspace(root)
    folder = root / "inputs" / "pool_v1"
    manifest = _read_json(folder / "manifest.json")
    validate_source_metadata(manifest["source_metadata"])
    records = source_records(
        folder / "records.jsonl",
        manifest["records_sha256"],
        manifest["record_count"],
        validate_source_record,
    )
    return records, manifest


def _batches(root: Path, records: Sequence[Mapping[str, Any]], snapshot: dict) -> list[dict]:
    marker = _workspace(root)
    lookup = {row["caption_id"]: row for row in records}
    allocated = set()
    batches = []
    for folder in sorted((root / "batches").iterdir()):
        if folder.name.startswith("."):
            continue
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError("Unexpected batch artifact: " + str(folder))
        manifest = _read_json(folder / "manifest.json")
        if (
            manifest["batch_id"] != folder.name
            or manifest["snapshot_sha256"] != snapshot["records_sha256"]
            or manifest["guide_version"] != GUIDE_VERSION
            or manifest["guide_hashes"] != marker["guide_hashes"]
        ):
            raise ValueError("Batch source or guide binding differs")
        if (
            type(manifest["requested_size"]) is not int
            or not 1 <= manifest["requested_size"] <= 500
        ):
            raise ValueError("Batch size or allocation policy differs")
        policy = "v2_500" if manifest["requested_size"] > 200 else "v1_200"
        if manifest.get("batch_policy_version", "v1_200") != policy:
            raise ValueError("Batch size or allocation policy differs")
        inputs = _read_jsonl(folder / "input.jsonl", manifest["input_sha256"])
        ids = manifest["caption_ids"]
        if len(ids) != manifest["record_count"] or len(set(ids)) != len(ids):
            raise ValueError("Batch IDs or count differ")
        if [row.get("caption_id") for row in inputs] != ids:
            raise ValueError("Batch input IDs differ from manifest")
        if allocated.intersection(ids):
            raise ValueError("Caption ID allocated to more than one batch")
        for row in inputs:
            if set(row) != {"caption_id", "caption", "caption_sha256", "guide_version"}:
                raise ValueError("Batch input must be caption-only and blinded")
            source = lookup.get(row["caption_id"])
            if (
                not source
                or row["caption"] != source["caption"]
                or row["caption_sha256"] != source["caption_sha256"]
                or row["guide_version"] != GUIDE_VERSION
            ):
                raise ValueError("Batch caption input differs from source")
        source_rows = [lookup[key] for key in ids]
        platform_counts = dict(Counter(row["platform"] for row in source_rows))
        provenance_counts = dict(Counter(row["data_provenance"] for row in source_rows))
        if (
            manifest["platform_counts"] != platform_counts
            or manifest["provenance_counts"] != provenance_counts
        ):
            raise ValueError("Batch platform or provenance counts differ from source")
        if manifest["calibration"] and (
            platform_counts != {"INSTAGRAM": 25, "YOUTUBE": 25}
            or provenance_counts != {"PUBLIC_OBSERVABLE": 50}
        ):
            raise ValueError("Calibration membership differs from its declared platform policy")
        allocated.update(ids)
        completed = None
        annotations = []
        if (folder / "completion.json").exists():
            completed = _read_json(folder / "completion.json")
            if (
                completed.get("batch_id") != folder.name
                or completed.get("input_sha256") != manifest["input_sha256"]
                or completed.get("human_review_status") != "not_reviewed"
                or completed.get("guide_version") != GUIDE_VERSION
                or completed.get("annotation_provenance") != "AI-generated exploratory draft"
            ):
                raise ValueError("Completion identity or review status differs")
            annotations = _read_jsonl(folder / "annotations.jsonl", completed["annotations_sha256"])
            if [row.get("caption_id") for row in annotations] != ids or completed[
                "record_count"
            ] != len(ids):
                raise ValueError("Completed annotation coverage differs")
            annotations = [
                validate_annotation(row, lookup[row["caption_id"]], GUIDE_VERSION)
                for row in annotations
            ]
        batches.append(
            {
                "manifest": manifest,
                "inputs": inputs,
                "completion": completed,
                "annotations": annotations,
            }
        )
    if sum(batch["completion"] is None for batch in batches) > 1:
        raise ValueError("Multiple active batches require explicit resolution")
    return batches


def _spread(records: list[dict], count: int, seed: int) -> list[dict]:
    groups = defaultdict(list)
    for row in records:
        groups[row["creator_id"]].append(row)
    for values in groups.values():
        values.sort(key=lambda row: caption_hash(str(seed) + ":post:" + row["caption_id"]))
    creators = sorted(groups, key=lambda key: caption_hash(str(seed) + ":creator:" + key))
    result = []
    depth = 0
    while len(result) < count:
        added = False
        for creator in creators:
            if depth < len(groups[creator]):
                result.append(groups[creator][depth])
                added = True
                if len(result) == count:
                    break
        if not added:
            break
        depth += 1
    return result


def prepare_batch(
    root: Path, *, size: int = 100, calibration: bool = False, seed: int = 42
) -> dict:
    """Allocate full, blinded captions; reuse an identical active allocation on resume."""
    if type(size) is not int or not 1 <= size <= 500 or type(seed) is not int:
        raise ValueError("Choose a batch size between 1 and 500 and an integer seed")
    if calibration:
        size = 50
    root = _root(root)
    with _locked(root):
        records, snapshot = _snapshot(root)
        batches = _batches(root, records, snapshot)
        active = [batch for batch in batches if batch["completion"] is None]
        if active:
            manifest = active[0]["manifest"]
            if (manifest["requested_size"], manifest["calibration"], manifest["seed"]) != (
                size,
                calibration,
                seed,
            ):
                raise ValueError("An active batch exists; resume it before changing the allocation")
            return manifest
        if calibration and any(batch["manifest"]["calibration"] for batch in batches):
            raise ValueError("Calibration is already complete; prepare a regular batch")
        if not calibration and not any(
            batch["manifest"]["calibration"] and batch["completion"] for batch in batches
        ):
            raise ValueError("Complete the calibration batch before preparing regular batches")
        allocated = {key for batch in batches for key in batch["manifest"]["caption_ids"]}
        legacy = _legacy_ids(root)
        remaining = [row for row in records if row["caption_id"] not in allocated]
        chosen = []
        if calibration:
            for platform in ("INSTAGRAM", "YOUTUBE"):
                pool = [
                    row
                    for row in remaining
                    if row["caption_id"] not in legacy
                    and row["platform"] == platform
                    and row["data_provenance"] == "PUBLIC_OBSERVABLE"
                ]
                selected = _spread(pool, 25, seed)
                if len(selected) != 25:
                    raise ValueError("Calibration requires 25 new public captions per platform")
                chosen.extend(selected)
        else:
            # Public material always precedes synthetic; legacy rows remain eligible
            # for a version-alignment pass after newer material in each provenance.
            for provenance in ("PUBLIC_OBSERVABLE", "SYNTHETIC"):
                for legacy_pass in (False, True):
                    pool = [
                        row
                        for row in remaining
                        if row["data_provenance"] == provenance
                        and (row["caption_id"] in legacy) == legacy_pass
                    ]
                    chosen.extend(_spread(pool, size - len(chosen), seed))
                    if len(chosen) == size:
                        break
                if len(chosen) == size:
                    break
        if not chosen:
            raise ValueError("No unallocated captions remain in this snapshot")
        inputs = [
            {
                "caption_id": row["caption_id"],
                "caption": row["caption"],
                "caption_sha256": row["caption_sha256"],
                "guide_version": GUIDE_VERSION,
            }
            for row in chosen
        ]
        raw = _jsonl(inputs)
        batch_id = _unique("calibration" if calibration else "batch")
        manifest = {
            "batch_id": batch_id,
            "created_at": _now(),
            "caption_ids": [row["caption_id"] for row in chosen],
            "record_count": len(chosen),
            "requested_size": size,
            "batch_policy_version": "v2_500" if size > 200 else "v1_200",
            "calibration": calibration,
            "seed": seed,
            "input_sha256": caption_hash(raw),
            "guide_version": GUIDE_VERSION,
            "guide_hashes": _workspace(root)["guide_hashes"],
            "snapshot_sha256": snapshot["records_sha256"],
            "selection": "seeded creator round-robin; public first; prior legacy drafts need alignment",
            "platform_counts": dict(Counter(row["platform"] for row in chosen)),
            "provenance_counts": dict(Counter(row["data_provenance"] for row in chosen)),
            "input_fields": ["caption_id", "caption", "caption_sha256", "guide_version"],
        }
        pending = root / "batches" / (".pending_" + uuid.uuid4().hex)
        pending.mkdir()
        _new_file(pending / "input.jsonl", raw)
        _new_file(pending / "manifest.json", _json(manifest))
        os.rename(pending, root / "batches" / batch_id)
        return manifest


def _load_annotations(
    annotations_path: Path, records: Sequence[Mapping[str, Any]], manifest: dict
) -> list[dict]:
    """Validate authored rows and return exact manifest order before committing."""
    text = read_text(Path(annotations_path))
    authored = (
        json.loads(text)
        if text.lstrip().startswith("[")
        else [json.loads(line) for line in text.split("\n") if line]
    )
    if not isinstance(authored, list):
        raise ValueError("Authored annotations must be a JSON list or JSONL")
    ids = [row.get("caption_id") if isinstance(row, dict) else None for row in authored]
    expected = manifest["caption_ids"]
    if any(not isinstance(key, str) for key in ids):
        raise ValueError("Authored annotation IDs must be strings")
    if len(ids) != len(set(ids)) or set(ids) != set(expected):
        raise ValueError("Authored labels must cover every allocated ID exactly once")
    lookup = {row["caption_id"]: row for row in records}
    labels = {
        row["caption_id"]: validate_annotation(row, lookup[row["caption_id"]], GUIDE_VERSION)
        for row in authored
    }
    return [labels[key] for key in expected]


def complete_batch(root: Path, batch_id: str, annotations_path: Path) -> dict:
    """Commit fully validated AI-authored labels, recovering identical interrupted writes."""
    if not batch_id or Path(batch_id).name != batch_id or batch_id.startswith("."):
        raise ValueError("Choose a batch ID from this workspace")
    root = _root(root)
    with _locked(root):
        records, snapshot = _snapshot(root)
        batches = _batches(root, records, snapshot)
        matches = [batch for batch in batches if batch["manifest"]["batch_id"] == batch_id]
        if len(matches) != 1:
            raise ValueError("Batch ID is not allocated in this workspace")
        batch = matches[0]
        manifest = batch["manifest"]
        checked = _load_annotations(annotations_path, records, manifest)
        raw = _jsonl(checked)
        folder = root / "batches" / batch_id
        if batch["completion"]:
            if read_text(folder / "annotations.jsonl") != raw:
                raise ValueError(
                    "Completed annotations are immutable; record a separate review correction"
                )
            return batch["completion"]
        _new_file(folder / "annotations.jsonl", raw)
        completion = {
            "batch_id": batch_id,
            "completed_at": _now(),
            "record_count": len(checked),
            "input_sha256": manifest["input_sha256"],
            "annotations_sha256": caption_hash(raw),
            "annotation_provenance": "AI-generated exploratory draft",
            "human_review_status": "not_reviewed",
            "guide_version": GUIDE_VERSION,
        }
        _new_file(folder / "completion.json", _json(completion))
        return completion


def _progress(root: Path, records: list[dict], batches: list[dict]) -> dict:
    completed = {
        key for batch in batches if batch["completion"] for key in batch["manifest"]["caption_ids"]
    }
    legacy = _legacy_ids(root)
    source_ids = {row["caption_id"] for row in records}
    active = [batch["manifest"]["batch_id"] for batch in batches if batch["completion"] is None]
    return {
        "source_total": len(records),
        "current_complete": len(completed),
        "remaining": len(records) - len(completed),
        "legacy_drafts": len(legacy),
        "legacy_pending": len((legacy & source_ids) - completed),
        "batches_complete": sum(batch["completion"] is not None for batch in batches),
        "active_batch": active[0] if active else None,
        "reserved_test_captions": "excluded",
        "guide_version": GUIDE_VERSION,
        "fully_annotated": len(completed) == len(records),
        "provenance_counts": dict(Counter(row["data_provenance"] for row in records)),
        "completed_provenance_counts": dict(
            Counter(row["data_provenance"] for row in records if row["caption_id"] in completed)
        ),
        "deduplication_policy": "row-wise; exact hashes recorded; no automatic semantic reuse",
        "calibration_complete": any(
            batch["manifest"]["calibration"] and batch["completion"] for batch in batches
        ),
    }


def status(root: Path) -> dict:
    """Derive current coverage from verified source, guide and completion bindings."""
    root = _root(root)
    with _locked(root):
        if not (root / "inputs" / "pool_v1").exists():
            _workspace(root)
            legacy = _legacy_ids(root)
            return {
                "source_total": 0,
                "current_complete": 0,
                "remaining": 0,
                "legacy_drafts": len(legacy),
                "legacy_pending": len(legacy),
                "batches_complete": 0,
                "active_batch": None,
                "fully_annotated": False,
                "reserved_test_captions": "excluded",
                "guide_version": GUIDE_VERSION,
                "source_status": "not_registered",
            }
        records, snapshot = _snapshot(root)
        return _progress(root, records, _batches(root, records, snapshot))


def _replace_derived(path: Path, content: str) -> None:
    """Replace one explicitly regenerable file after a complete durable write."""
    temporary = path.with_name(".refresh_" + uuid.uuid4().hex)
    _new_file(temporary, content)
    os.replace(temporary, path)


def _publish_current(staging: Path, target: Path, snapshot_hash: str) -> None:
    """Refresh a bounded export, recovering known partial writes without hiding edits.

    A small journal binds both generations before replacement. If execution stops
    midway, only those known file hashes are accepted on retry. Human edits or
    unrelated files are refused. Immutable source/batch records are never replaced.
    """
    names = ("annotations.csv", "annotations.jsonl", "pending.csv", "report.json")
    marker_name = ".derived_export.json"
    marker_path = target / marker_name
    previous = {}
    if target.exists() or target.is_symlink():
        if target.is_symlink() or not target.is_dir() or marker_path.is_symlink():
            raise ValueError("Current export must be an owned ordinary directory")
        state = _read_json(marker_path)
        if (
            state.get("marker") != "caption_annotation_current_export_v1"
            or state.get("snapshot_sha256") != snapshot_hash
            or state.get("state") not in {"writing", "committed"}
            or set(state.get("next_hashes", {})) != set(names)
            or not set(state.get("previous_hashes", {})) <= set(names)
        ):
            raise ValueError("Current export journal or snapshot binding differs")
        if any(path.name not in {*names, marker_name} for path in target.iterdir()):
            raise ValueError("Current export contains unrelated files; preserve them separately")
        for name in names:
            file = target / name
            if file.is_symlink():
                raise ValueError("Current export files must not be symlinks")
            if file.exists():
                actual = file_hash(file)
                allowed = {state["next_hashes"][name]}
                if state["state"] == "writing":
                    allowed.add(state["previous_hashes"].get(name))
                if actual not in allowed:
                    raise ValueError("Current export was edited; keep human changes separately")
                previous[name] = actual
            elif state["state"] == "committed":
                raise ValueError("Committed current export file is missing")
    else:
        target.mkdir()
    state = {
        "marker": "caption_annotation_current_export_v1",
        "snapshot_sha256": snapshot_hash,
        "state": "writing",
        "previous_hashes": previous,
        "next_hashes": {name: file_hash(staging / name) for name in names},
    }
    _replace_derived(marker_path, _json(state))
    for name in names:
        os.replace(staging / name, target / name)
    state["state"] = "committed"
    _replace_derived(marker_path, _json(state))
    staging.rmdir()


def merge(root: Path, *, rolling: bool = False) -> dict:
    """Export combined coverage, optionally refreshing the owned current copy."""
    root = _root(root)
    with _locked(root):
        records, snapshot = _snapshot(root)
        batches = _batches(root, records, snapshot)
        annotations = {
            row["caption_id"]: row
            for batch in batches
            if batch["completion"]
            for row in batch["annotations"]
        }
        legacy = _legacy_ids(root)
        rows = []
        combined = []
        pending_rows = []
        for source in records:
            key = source["caption_id"]
            if key not in annotations:
                pending_rows.append(
                    {
                        "caption_id": key,
                        "annotation_status": "pending",
                        "data_provenance": source["data_provenance"],
                        "legacy_draft_not_aligned": key in legacy,
                    }
                )
                continue
            annotation = annotations[key]
            row = {
                name: source[name]
                for name in (
                    "caption_id",
                    "creator_id",
                    "identity_group",
                    "platform",
                    "data_provenance",
                    "creator_role",
                    "caption",
                    "existing_category",
                    "existing_topic",
                )
            }
            row.update(
                {
                    "ai_" + name: value
                    for name, value in annotation.items()
                    if name not in {"caption_id", "caption_sha256", "guide_version"}
                }
            )
            row.update(
                {
                    "hashtags": extract_hashtags(source["caption"]),
                    "caption_sha256": source["caption_sha256"],
                    "guide_version": GUIDE_VERSION,
                    "annotation_status": "completed",
                    "annotation_provenance": "AI-generated exploratory draft",
                    "human_review_status": "not_reviewed",
                    "human_category": "",
                    "human_subcategory": "",
                    "human_topics": "",
                    "human_notes": "",
                }
            )
            rows.append(row)
            combined.append(
                {
                    **source,
                    "annotation": annotation,
                    "annotation_provenance": "AI-generated exploratory draft",
                    "human_review_status": "not_reviewed",
                }
            )
        fields = [
            "caption_id",
            "creator_id",
            "identity_group",
            "platform",
            "data_provenance",
            "creator_role",
            "caption",
            "existing_category",
            "existing_topic",
            "ai_category",
            "ai_subcategory",
            "ai_new_category_candidate",
            "ai_topics",
            "ai_style",
            "ai_purpose",
            "ai_intended_audience",
            "ai_language",
            "ai_language_detail",
            "ai_category_confidence",
            "ai_language_confidence",
            "ai_review_note",
            "ai_evidence",
            "hashtags",
            "caption_sha256",
            "guide_version",
            "annotation_status",
            "annotation_provenance",
            "human_review_status",
            "human_category",
            "human_subcategory",
            "human_topics",
            "human_notes",
        ]
        target = root / "combined" / ("current" if rolling else _unique("combined"))
        staging = root / "combined" / (".pending_" + uuid.uuid4().hex)
        staging.mkdir()
        _new_file(staging / "annotations.csv", csv_text(rows, fields))
        _new_file(staging / "annotations.jsonl", _jsonl(combined))
        _new_file(
            staging / "pending.csv",
            csv_text(
                pending_rows,
                ["caption_id", "annotation_status", "data_provenance", "legacy_draft_not_aligned"],
            ),
        )
        report = {
            **_progress(root, records, batches),
            "created_at": _now(),
            "completed_rows": len(rows),
            "pending_rows": len(pending_rows),
            "output_directory": str(target),
            "export_kind": "refreshable_current" if rolling else "immutable_snapshot",
            "snapshot_sha256": snapshot["records_sha256"],
            "guide_hashes": _workspace(root)["guide_hashes"],
            "files": {
                name: file_hash(staging / name)
                for name in ("annotations.csv", "annotations.jsonl", "pending.csv")
            },
            "category_counts": dict(Counter(row["ai_category"] for row in rows)),
            "language_counts": dict(Counter(row["ai_language"] for row in rows)),
            "new_category_candidates": dict(
                Counter(
                    row["ai_new_category_candidate"]
                    for row in rows
                    if row["ai_new_category_candidate"]
                )
            ),
        }
        _new_file(staging / "report.json", _json(report))
        if rolling:
            _publish_current(staging, target, snapshot["records_sha256"])
        else:
            os.rename(staging, target)
        _new_file(root / "progress" / (_unique("progress") + ".json"), _json(report))
        return report
