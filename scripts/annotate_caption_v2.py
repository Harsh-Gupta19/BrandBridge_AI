"""Private, resumable v2 fill-missing caption annotation; never writes a database.

Existing v2 labels are preserved under the user's working assumption. New labels
remain AI drafts. Only positive pool proof, exact-identity reuse and authored,
reviewed missing-feature deltas can advance coverage.
"""

from __future__ import annotations

import argparse
import fcntl
import gc
import hashlib
import json
import os
import shutil
import sys
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.ml.training.caption_annotation.contracts import (
    CATEGORIES,
    CONFIDENCES,
    LANGUAGES,
    PURPOSES,
    STYLES,
    caption_hash,
    csv_text,
    extract_hashtags,
    file_hash,
    validate_source_metadata,
)

VERSION = "v2_missing_v1"
FEATURES = (
    "category",
    "subcategory",
    "topics",
    "style",
    "purpose",
    "intended_audience",
    "language",
    "language_detail",
)
ASSETS = (
    Path(__file__).resolve().parents[1]
    / "backend/app/ml/training/caption_annotation/assets"
)
META_FIELDS = {
    "category_confidence",
    "language_confidence",
    "review_note",
    "evidence",
    "new_category_candidate",
}
DELTA_FIELDS = {
    "caption_id",
    "caption_sha256",
    "guide_version",
    "features",
} | META_FIELDS


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def annotation_hash(value: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _json(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _jsonl(values: list[dict[str, Any]]) -> bytes:
    return b"".join(_canonical(value) + b"\n" for value in values)


def _read_rows(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8-sig") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("JSONL must contain object rows")
    return rows


def _write_new(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Refusing to replace immutable artifact: {path.name}")
        return
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _verified(path: Path, expected: str) -> None:
    if not path.is_file() or file_hash(path) != expected:
        raise ValueError(f"Artifact hash mismatch: {path.name}")


@contextmanager
def _lock(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".workspace.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def is_missing(value: Any) -> bool:
    """Absence, not truthiness: numeric zero and false remain populated values."""
    return (
        value is None
        or (isinstance(value, str) and not value.strip())
        or value == []
        or value == {}
    )


def _validate_source(rows: list[dict[str, Any]], metadata: dict[str, Any]) -> None:
    validate_source_metadata(metadata)
    if (
        metadata.get("source_name") != "brandbridge-freeze:v2"
        or metadata.get("container") != "freeze_v2"
        or metadata.get("reserved_caption_contents_exported") is not False
        or metadata.get("pool_posts") != len(rows)
    ):
        raise ValueError("Source lacks exact v2, pool-count or protected-data proof")
    seen = set()
    for row in rows:
        for key in (
            "caption_id",
            "creator_id",
            "identity_group",
            "platform",
            "caption",
        ):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"Source requires nonblank {key}")
        if row["caption_id"] in seen:
            raise ValueError("Duplicate source caption IDs")
        seen.add(row["caption_id"])
        if row.get("creator_role") != "pool":
            raise ValueError("Only pool source rows are allowed")
        if row.get("data_provenance") not in {"PUBLIC_OBSERVABLE", "SYNTHETIC"}:
            raise ValueError("Unknown caption provenance")
        if row.get("caption_sha256") != caption_hash(row["caption"]):
            raise ValueError("Source caption hash mismatch")
        if not isinstance(row.get("metrics_json"), dict):
            raise ValueError("Source metrics_json must preserve an object")  # noqa: TRY004
        if not isinstance(row.get("existing_features"), dict) or set(
            row["existing_features"]
        ) - set(FEATURES):
            raise ValueError("Unexpected existing feature mapping")


def _reuse_features(row: dict[str, Any]) -> dict[str, Any]:
    if isinstance(row.get("features"), dict):
        return row["features"]
    return {key: row["ai_" + key] for key in FEATURES if "ai_" + key in row}


def _eligible(row: dict[str, Any], scope: str) -> bool:
    return scope == "all" or not is_missing(row["existing_features"].get("category"))


def init_workspace(
    root: Path,
    source_path: Path,
    reuse_path: Path | None = None,
    *,
    scope: str = "categorized",
) -> dict[str, Any]:
    root, source_path = Path(root), Path(source_path)
    if scope not in {"categorized", "all"}:
        raise ValueError("Scope must be categorized or all")
    metadata_path = Path(str(source_path) + ".metadata.json")
    metadata = json.loads(metadata_path.read_text())
    rows = _read_rows(source_path)
    _validate_source(rows, metadata)
    if metadata.get("source_sha256") and metadata["source_sha256"] != file_hash(
        source_path
    ):
        raise ValueError("Export metadata source digest mismatch")
    reuse = _read_rows(Path(reuse_path)) if reuse_path else []
    seen = set()
    for item in reuse:
        if not isinstance(item.get("caption_id"), str) or item["caption_id"] in seen:
            raise ValueError("Reuse IDs missing or duplicated")
        if item.get("creator_role", "pool") != "pool":
            raise ValueError("Reserved reuse row")
        seen.add(item["caption_id"])
    config = {
        "marker": VERSION,
        "scope": scope,
        "source_sha256": file_hash(source_path),
        "metadata_sha256": file_hash(metadata_path),
        "reuse_sha256": file_hash(Path(reuse_path))
        if reuse_path
        else hashlib.sha256(b"").hexdigest(),
        "guides": {
            name: file_hash(ASSETS / name)
            for name in ("annotation_guide.json", "taxonomy.json")
        },
        "existing_label_source": "v2_existing_assumed_correct",
        "assumed_human_labelled": True,
        "assumption_is_not_verified_human_provenance": True,
        "database_writes": False,
        "external_api_calls": False,
    }
    with _lock(root):
        config_path = root / "workspace.json"
        if config_path.exists():
            if json.loads(config_path.read_text()) != config:
                raise ValueError("Existing workspace source, guide or scope differs")
        else:
            _write_new(root / "inputs/source.jsonl", source_path.read_bytes())
            _write_new(root / "inputs/source.metadata.json", metadata_path.read_bytes())
            _write_new(
                root / "inputs/reuse.jsonl",
                Path(reuse_path).read_bytes() if reuse_path else b"",
            )
            for name in config["guides"]:
                _write_new(root / "guides" / name, (ASSETS / name).read_bytes())
            _write_new(config_path, _json(config))
        # Avoid keeping a second parsed full-source copy during reconstruction.
        del rows, reuse
        gc.collect()
        return _status(*_load(root))


def _load(root: Path):
    config = json.loads((root / "workspace.json").read_text())
    if config.get("marker") != VERSION or config.get("scope") not in {
        "categorized",
        "all",
    }:
        raise ValueError("Wrong workspace version or scope")
    for name, digest in (
        ("source.jsonl", config["source_sha256"]),
        ("source.metadata.json", config["metadata_sha256"]),
        ("reuse.jsonl", config["reuse_sha256"]),
    ):
        _verified(root / "inputs" / name, digest)
    for name, digest in config["guides"].items():
        _verified(root / "guides" / name, digest)
    sources = _read_rows(root / "inputs/source.jsonl")
    metadata = json.loads((root / "inputs/source.metadata.json").read_text())
    _validate_source(sources, metadata)
    reuse = {row["caption_id"]: row for row in _read_rows(root / "inputs/reuse.jsonl")}
    effective = {}
    reuse_counts = Counter()
    for source in sources:
        eligible = _eligible(source, config["scope"])
        features = {key: source["existing_features"].get(key) for key in FEATURES}
        field_sources = {
            key: "v2_existing_assumed_correct"
            if not is_missing(features[key])
            else "pending"
            for key in FEATURES
        }
        previous = reuse.get(source["caption_id"])
        reuse_eligible = bool(
            previous
            and previous.get("annotation_status") == "complete"
            and previous.get("creator_id") == source["creator_id"]
            and previous.get("caption_sha256") == source["caption_sha256"]
        )
        if previous:
            reuse_counts[
                "matched_exact"
                if reuse_eligible
                else "excluded_identity_hash_or_status"
            ] += 1
        if previous and reuse_eligible and not eligible:
            reuse_counts["exact_reuse_deferred_outside_scope"] += 1
        if eligible and reuse_eligible:
            prior_features = _reuse_features(previous)
            for key in FEATURES:
                if key in prior_features and field_sources[key] == "pending":
                    _validate_feature(key, prior_features[key])
                    features[key], field_sources[key] = (
                        prior_features[key],
                        "reused_v1_ai",
                    )
                    reuse_counts["fields_reused"] += 1
        effective[source["caption_id"]] = {
            **source,
            "original_features": source["existing_features"],
            "features": features,
            "field_sources": field_sources,
            "assumed_human_labelled": True,
            "eligible_in_current_scope": eligible,
            "human_review_status": "",
            "human_category": "",
            "human_topics": "",
            "human_notes": "",
            "ai_annotation_metadata": [],
        }
    batches = []
    for directory in sorted((root / "batches").glob("*")):
        if directory.name.startswith("."):
            continue
        manifest = json.loads((directory / "manifest.json").read_text())
        _verify_batch(root, directory, manifest, config)
        completed = directory / "completed"
        if completed.exists():
            proof = json.loads((completed / "proof.json").read_text())
            for name in ("annotations.jsonl", "review.json"):
                _verified(completed / name, proof["files"][name])
            labels = _read_rows(completed / "annotations.jsonl")
            inputs = _read_rows(directory / "input.jsonl")
            _validate_labels(labels, inputs, effective)
            _validate_review(
                json.loads((completed / "review.json").read_text()),
                labels,
                manifest["batch_id"],
            )
            for label in labels:
                item = effective[label["caption_id"]]
                for key, value in label["features"].items():
                    if item["field_sources"][key] != "pending":
                        raise ValueError(
                            "Completed delta would overwrite a populated feature"
                        )
                    item["features"][key] = value
                    item["field_sources"][key] = "v2_ai_missing"
                item["ai_annotation_metadata"].append(
                    {key: label[key] for key in META_FIELDS}
                )
        batches.append(
            {**manifest, "completed": completed.exists(), "directory": str(directory)}
        )
    for item in effective.values():
        item["annotation_status"] = (
            "deferred"
            if not item["eligible_in_current_scope"]
            else "pending"
            if "pending" in item["field_sources"].values()
            else "complete"
        )
    active = [batch for batch in batches if not batch["completed"]]
    if len(active) > 1:
        raise ValueError("Multiple active allocations")
    return config, effective, batches, dict(reuse_counts)


def _verify_batch(
    root: Path, directory: Path, manifest: dict[str, Any], config: dict[str, Any]
) -> None:
    if (
        manifest.get("batch_id") != directory.name
        or manifest.get("source_sha256") != config["source_sha256"]
        or manifest.get("reuse_sha256") != config["reuse_sha256"]
        or manifest.get("scope") != config["scope"]
        or manifest.get("guide_version") != VERSION
    ):
        raise ValueError("Batch source/guide bindings differ")
    _verified(directory / "input.jsonl", manifest["input_sha256"])
    rows = _read_rows(directory / "input.jsonl")
    if [row["caption_id"] for row in rows] != manifest["caption_ids"] or len(
        set(manifest["caption_ids"])
    ) != len(rows):
        raise ValueError("Batch allocation coverage differs")


def _status(
    config: dict[str, Any],
    effective: dict[str, Any],
    batches: list[dict[str, Any]],
    reuse_counts: dict[str, Any],
) -> dict[str, Any]:
    eligible = [row for row in effective.values() if row["eligible_in_current_scope"]]
    coverage = {
        key: dict(Counter(row["field_sources"][key] for row in eligible))
        for key in FEATURES
    }
    complete = sum(
        row["annotation_status"] == "complete"
        if "annotation_status" in row
        else "pending" not in row["field_sources"].values()
        for row in eligible
    )
    return {
        "guide_version": VERSION,
        "scope": config["scope"],
        "source_rows": len(effective),
        "total_rows": len(eligible),
        "deferred_rows": len(effective) - len(eligible),
        "rows_complete": complete,
        "remaining_rows": len(eligible) - complete,
        "features_total": len(eligible) * len(FEATURES),
        "features_completed": sum(
            row["field_sources"][key] != "pending"
            for row in eligible
            for key in FEATURES
        ),
        "field_coverage": coverage,
        "reuse": reuse_counts,
        "batches_complete": sum(batch["completed"] for batch in batches),
        "active_batch": next(
            (batch["batch_id"] for batch in batches if not batch["completed"]), None
        ),
        "database_writes": False,
        "external_api_calls": False,
        "existing_label_assumption": "correct_and_human_labelled_for_this_phase_only",
        "human_review_performed": False,
    }


def status(root: Path) -> dict[str, Any]:
    root = Path(root)
    with _lock(root):
        return _status(*_load(root))


def _batch_result(directory: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        **manifest,
        "batch_path": str(directory),
        "input_path": str(directory / "input.jsonl"),
        "count": len(manifest["caption_ids"]),
    }


def prepare_batch(root: Path, size: int = 7500) -> dict[str, Any]:
    root = Path(root)
    if type(size) is not int or not 1 <= size <= 7500:
        raise ValueError("Batch size must be between 1 and 7500")
    with _lock(root):
        config, effective, batches, _ = _load(root)
        active = [batch for batch in batches if not batch["completed"]]
        if active:
            directory = Path(active[0]["directory"])
            return _batch_result(
                directory, json.loads((directory / "manifest.json").read_text())
            )
        pending = [
            row for row in effective.values() if row["annotation_status"] == "pending"
        ]
        # Public rows before synthetic; round-robin creator groups avoids one creator monopolising a batch.
        selected = []
        for provenance in ("PUBLIC_OBSERVABLE", "SYNTHETIC"):
            groups = defaultdict(deque)
            for row in sorted(pending, key=lambda item: item["caption_id"]):
                if row["data_provenance"] == provenance:
                    groups[row["creator_id"]].append(row)
            while groups and len(selected) < size:
                for creator_id in list(groups):
                    selected.append(groups[creator_id].popleft())
                    if not groups[creator_id]:
                        del groups[creator_id]
                    if len(selected) == size:
                        break
        if not selected:
            return {"batch_id": None, "count": 0, "status": "scope_complete"}
        inputs = [
            {
                "caption_id": row["caption_id"],
                "caption_sha256": row["caption_sha256"],
                "caption": row["caption"],
                "guide_version": VERSION,
                "needed_fields": [
                    key for key in FEATURES if row["field_sources"][key] == "pending"
                ],
            }
            for row in selected
        ]
        data = _jsonl(inputs)
        batch_id = (
            datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_v2_" + uuid4().hex[:8]
        )
        manifest = {
            "batch_id": batch_id,
            "guide_version": VERSION,
            "scope": config["scope"],
            "source_sha256": config["source_sha256"],
            "reuse_sha256": config["reuse_sha256"],
            "input_sha256": hashlib.sha256(data).hexdigest(),
            "caption_ids": [row["caption_id"] for row in selected],
            "caption_hashes": {
                row["caption_id"]: row["caption_sha256"] for row in selected
            },
            "allocation_policy": f"public_first_creator_round_robin_{size}",
            "batch_size_requested": size,
            "exposure_status": "allocated_for_direct_AI_annotation",
        }
        parent = root / "batches"
        parent.mkdir(exist_ok=True)
        staging = parent / (".pending_" + uuid4().hex)
        staging.mkdir()
        _write_new(staging / "input.jsonl", data)
        _write_new(staging / "manifest.json", _json(manifest))
        directory = parent / batch_id
        staging.rename(directory)
        return _batch_result(directory, manifest)


def _validate_feature(key: str, value: Any) -> None:
    enums = {
        "category": CATEGORIES,
        "style": STYLES,
        "purpose": PURPOSES,
        "language": LANGUAGES,
    }
    if key in enums and (not isinstance(value, str) or value not in enums[key]):
        raise ValueError(f"Invalid authored {key}")
    if key == "topics":
        if (
            not isinstance(value, list)
            or len(value) > 3
            or any(
                not isinstance(x, str) or not x.strip() or len(x) > 200 for x in value
            )
            or len(set(value)) != len(value)
        ):
            raise ValueError(
                "Authored topics require up to three distinct nonblank short strings"
            )
    elif not isinstance(value, str):
        raise ValueError(f"Authored {key} must be a string")
    if key == "intended_audience" and not value.strip():
        raise ValueError("Audience requires an interest description or Not stated")


def _validate_labels(
    labels: list[dict[str, Any]],
    inputs: list[dict[str, Any]],
    effective: dict[str, Any],
) -> None:
    by_id = {row.get("caption_id"): row for row in labels}
    if len(by_id) != len(labels) or set(by_id) != {row["caption_id"] for row in inputs}:
        raise ValueError("Annotation ID coverage differs from allocation")
    for source in inputs:
        label = by_id[source["caption_id"]]
        if set(label) != DELTA_FIELDS:
            raise ValueError("Annotation fields differ from v2 delta contract")
        if (
            label["caption_sha256"] != source["caption_sha256"]
            or label["guide_version"] != VERSION
        ):
            raise ValueError("Annotation hash or guide differs")
        if not isinstance(label["features"], dict) or set(label["features"]) != set(
            source["needed_fields"]
        ):
            raise ValueError("Delta must author exactly the missing allocated features")
        item = effective[source["caption_id"]]
        if (
            not item["eligible_in_current_scope"]
            or item["caption_sha256"] != source["caption_sha256"]
            or item["caption"] != source["caption"]
        ):
            raise ValueError("Allocation source identity differs")
        if any(
            item["field_sources"][key] != "pending" for key in source["needed_fields"]
        ):
            raise ValueError("Delta attempts to overwrite a resolved feature")
        for key, value in label["features"].items():
            _validate_feature(key, value)
        for key in META_FIELDS:
            if not isinstance(label[key], str):
                raise ValueError("Annotation metadata must be text")  # noqa: TRY004
        for key in ("category_confidence", "language_confidence"):
            if label[key] not in CONFIDENCES:
                raise ValueError("Unsupported confidence")
        evidence = label["evidence"]
        if not evidence or len(evidence) > 160 or evidence not in source["caption"]:
            raise ValueError(
                "Evidence must be an exact caption span of at most 160 characters"
            )
        merged = item["features"] | label["features"]
        new_category = label["features"].get("category")
        if new_category == "unclear":
            if (
                merged["subcategory"]
                or label["new_category_candidate"]
                or label["category_confidence"] != "low"
            ):
                raise ValueError(
                    "Unclear category requires low confidence and blank subcategory/candidate"
                )
        elif new_category == "other":
            if not label["new_category_candidate"].strip():
                raise ValueError("Other category requires a candidate")
        elif label["new_category_candidate"]:
            raise ValueError(
                "New category candidates require an authored Other category"
            )
        if (
            "topics" in label["features"]
            and not label["features"]["topics"]
            and merged["category"] != "unclear"
        ):
            # An existing broad label must remain untouched even when the caption
            # itself cannot support a more specific topic. Record that judgement
            # explicitly, with uncertainty and mandatory AI review.
            unresolved_specific_topic = (
                item["field_sources"]["category"] == "v2_existing_assumed_correct"
                and label["category_confidence"] == "low"
                and len(label["review_note"].strip()) >= 20
            )
            if not unresolved_specific_topic:
                raise ValueError("Supported subjects require at least one topic")
        new_language = label["features"].get("language")
        if new_language == "other" and not merged["language_detail"].strip():
            raise ValueError("Other language requires language detail")
        if new_language == "unclear" and label["language_confidence"] != "low":
            raise ValueError("Unclear language requires low confidence")
        if _uncertain(label) and not label["review_note"].strip():
            raise ValueError("Uncertain annotations require a review note")


def _uncertain(label: dict[str, Any]) -> bool:
    return (
        label["category_confidence"] != "high"
        or label["language_confidence"] != "high"
        or label["features"].get("category") in {"other", "unclear"}
        or label["features"].get("language") == "unclear"
    )


def _validate_review(
    review: dict[str, Any], labels: list[dict[str, Any]], batch_id: str
) -> None:
    if (
        review.get("batch_id") != batch_id
        or review.get("review_type") != "AI_consistency_review"
        or not isinstance(review.get("rows"), list)
    ):
        raise ValueError("Missing batch-bound AI consistency review")
    required, clear = set(), 0
    by_id = {label["caption_id"]: label for label in labels}
    for label in labels:
        if _uncertain(label):
            required.add(label["caption_id"])
        elif clear < 5:
            required.add(label["caption_id"])
            clear += 1
    reviewed = set()
    for row in review["rows"]:
        caption_id = row.get("caption_id")
        if caption_id not in by_id or caption_id in reviewed:
            raise ValueError("Review ID absent or duplicated")
        if (
            row.get("decision") not in {"retain", "corrected_before_completion"}
            or not isinstance(row.get("note"), str)
            or not row["note"].strip()
            or row.get("annotation_sha256") != annotation_hash(by_id[caption_id])
        ):
            raise ValueError(
                "Review lacks a final-payload binding or substantive decision"
            )
        reviewed.add(caption_id)
    if not required <= reviewed:
        raise ValueError("Review must cover all uncertain and first five clear cases")


def complete_batch(
    root: Path, batch_id: str, annotations_path: Path, review_path: Path
) -> dict[str, Any]:
    root = Path(root)
    if Path(batch_id).name != batch_id or batch_id.startswith("."):
        raise ValueError("Invalid batch ID")
    labels, review = (
        _read_rows(Path(annotations_path)),
        json.loads(Path(review_path).read_text()),
    )
    with _lock(root):
        config, effective, batches, _ = _load(root)
        directory = root / "batches" / batch_id
        manifest = json.loads((directory / "manifest.json").read_text())
        _verify_batch(root, directory, manifest, config)
        by_id = {row.get("caption_id"): row for row in labels}
        if len(by_id) != len(labels) or set(by_id) != set(manifest["caption_ids"]):
            raise ValueError("Annotation coverage differs")
        ordered = [by_id[caption_id] for caption_id in manifest["caption_ids"]]
        payload, review_data = _jsonl(ordered), _json(review)
        completed = directory / "completed"
        if completed.exists():
            if (completed / "annotations.jsonl").read_bytes() != payload or (
                completed / "review.json"
            ).read_bytes() != review_data:
                raise ValueError("Completed labels/review are immutable")
            return _status(config, effective, batches, {})
        _validate_labels(ordered, _read_rows(directory / "input.jsonl"), effective)
        _validate_review(review, ordered, batch_id)
        staging = directory / (".pending_completion_" + uuid4().hex)
        staging.mkdir()
        _write_new(staging / "annotations.jsonl", payload)
        _write_new(staging / "review.json", review_data)
        _write_new(
            staging / "proof.json",
            _json(
                {
                    "batch_id": batch_id,
                    "files": {
                        "annotations.jsonl": hashlib.sha256(payload).hexdigest(),
                        "review.json": hashlib.sha256(review_data).hexdigest(),
                    },
                    "row_count": len(ordered),
                    "human_review_performed": False,
                }
            ),
        )
        staging.rename(completed)
        return _status(*_load(root))


def export_workspace(root: Path) -> dict[str, Any]:
    root = Path(root)
    with _lock(root):
        state = _load(root)
        report = _status(*state)
        rows = list(state[1].values())
        # Hash tags are deterministic export features; do not repeatedly scan the
        # full corpus when merely preparing, completing or checking a small batch.
        for row in rows:
            row["hashtags"] = extract_hashtags(row["caption"])
        staging = root / (".pending_export_" + uuid4().hex)
        staging.mkdir()
        try:
            _write_new(staging / "annotations.jsonl", _jsonl(rows))
            flat = []
            pending = []
            for row in rows:
                flat.append(
                    {
                        key: row.get(key)
                        for key in (
                            "caption_id",
                            "creator_id",
                            "data_provenance",
                            "platform",
                            "caption",
                            "caption_sha256",
                            "annotation_status",
                            "assumed_human_labelled",
                            "human_review_status",
                            "human_category",
                            "human_topics",
                            "human_notes",
                        )
                    }
                    | {
                        **row["features"],
                        "field_sources": row["field_sources"],
                        "original_features": row["original_features"],
                        "hashtags": row["hashtags"],
                    }
                )
                if row["annotation_status"] == "pending":
                    pending.append(
                        {
                            "caption_id": row["caption_id"],
                            "needed_fields": [
                                key
                                for key in FEATURES
                                if row["field_sources"][key] == "pending"
                            ],
                        }
                    )
            csv_fields = [
                "caption_id",
                "creator_id",
                "data_provenance",
                "platform",
                "caption",
                "caption_sha256",
                "annotation_status",
                *FEATURES,
                "field_sources",
                "original_features",
                "hashtags",
                "assumed_human_labelled",
                "human_review_status",
                "human_category",
                "human_topics",
                "human_notes",
            ]
            _write_new(
                staging / "annotations.csv", csv_text(flat, csv_fields).encode("utf-8")
            )
            _write_new(
                staging / "pending.csv",
                csv_text(pending, ["caption_id", "needed_fields"]).encode("utf-8"),
            )
            _write_new(staging / "report.json", _json(report))
            _write_new(
                staging / "manifest.json",
                _json(
                    {
                        "files": {
                            name: file_hash(staging / name)
                            for name in (
                                "annotations.jsonl",
                                "annotations.csv",
                                "pending.csv",
                                "report.json",
                            )
                        }
                    }
                ),
            )
            current, previous = root / "current", root / ".previous_export"
            if previous.exists():
                if current.exists():
                    shutil.rmtree(previous)
                else:
                    previous.rename(current)
            if current.exists():
                manifest = json.loads((current / "manifest.json").read_text())
                for name, digest in manifest["files"].items():
                    _verified(current / name, digest)
                if {path.name for path in current.iterdir()} != set(
                    manifest["files"]
                ) | {"manifest.json"}:
                    raise ValueError("Unexpected files in regenerable current export")
                current.rename(previous)
            staging.rename(current)
            if previous.exists():
                shutil.rmtree(previous)
        except BaseException:
            if staging.exists():
                shutil.rmtree(staging)
            raise
        return report | {"export_path": str(root / "current")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("init", "prepare", "complete", "status", "export")
    )
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--reuse", type=Path)
    parser.add_argument(
        "--scope", choices=("categorized", "all"), default="categorized"
    )
    parser.add_argument("--size", type=int, default=7500)
    parser.add_argument("--batch-id")
    parser.add_argument("--annotations", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "init":
            if not args.source:
                parser.error("init requires --source")
            result = init_workspace(
                args.root, args.source, args.reuse, scope=args.scope
            )
        elif args.action == "prepare":
            result = prepare_batch(args.root, args.size)
        elif args.action == "complete":
            if not args.batch_id or not args.annotations or not args.review:
                parser.error("complete requires --batch-id, --annotations and --review")
            result = complete_batch(
                args.root, args.batch_id, args.annotations, args.review
            )
        elif args.action == "export":
            result = export_workspace(args.root)
        else:
            result = status(args.root)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(2, f"V2 annotation stopped: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
