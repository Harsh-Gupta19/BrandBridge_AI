"""Manifest-bound Parquet export, with strictly separate manual transfer packages."""

from __future__ import annotations

import csv
import gzip
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from experiments.output_01.audit import canonical, digest
from experiments.output_01.portable.brandbridge_output01.reader import verify_package
from experiments.output_01.portable.brandbridge_output01.schema import (
    HEADS,
    LABEL_FIELDS,
    schema,
)
from experiments.output_01.step2.preprocessing import sha

REPO = Path(__file__).resolve().parents[3]
BUNDLE_FILES = ("__init__.py", "schema.py", "reader.py", "preprocessing.py")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def canonical_row(saved):
    source, prep, member, assessment = (
        saved[k] for k in ("source", "prepared", "membership", "assessment")
    )
    result = {
        k: member[k]
        for k in (
            "post_id",
            "creator_id",
            "identity_component_id",
            "split",
            "source_record_hash",
            "split_version",
        )
    }
    result.update(
        raw_caption=source["caption"],
        hashtags=prep["hashtags"],
        platform=source["platform"],
        body=prep["body"],
        model_text=prep["model_text"],
        gate_unclear=prep["gate_unclear"],
        gate_reason="no_unicode_letter_after_gate_cleanup"
        if prep["gate_unclear"]
        else "",
        reason=member["reason"],
        input_hash=sha(prep["model_text"]),
        preprocessing_version="output01_preprocess_v1",
        language_group=source["language_id"],
        has_topics=assessment["has_topics_evidence"],
        finalized=assessment["effective_finalized"],
        workbook_finalized=assessment["workbook_finalized"],
        ai_finalized=assessment["ai_finalized"],
    )
    result.update(
        {
            k: prep[k]
            for k in (
                "ht_total",
                "ht_reach",
                "ht_disclosure",
                "ht_marketplace",
                "ht_commercial",
            )
        }
    )
    source_fields = {
        "category": "category_id",
        "subcategory": "subcategory_id",
        "subject_tags": "subject_tag_ids",
        "editorial_format": "editorial_format_ids",
        "intent": "intent_id",
    }
    provenance = {}
    review = {}
    for head in HEADS:
        target = saved["targets"][head]
        flags = saved["eligibility"][head]
        value = source[source_fields[head]]
        if (
            head in ("subject_tags", "editorial_format")
            and target["state"] == "unknown"
        ):
            value = None
        result[LABEL_FIELDS[head]] = value
        result[head + "_known"] = target["observed"]
        result[head + "_observation_state"] = target["state"]
        result[head + "_element_mask"] = target["element_mask"]
        result[head + "_reason"] = flags["reason"]
        for dest, src in [
            ("train_eligible", "train"),
            ("eval_eligible", "reference_eval"),
            ("cleaner_proxy_eligible", "cleaner_proxy_eval"),
            ("human_eval_eligible", "human_eval"),
        ]:
            result[head + "_" + dest] = flags[src]
        provenance[head] = {
            "source": target["source"],
            "reference_status": flags["reference_status"],
        }
        review[head] = {"human_reviewed": target["human_reviewed"]}
    provenance.update(
        annotation_run=source["run_id"],
        annotation_status=source["status"],
        record_provenance=source["data_provenance"],
        category_derivation=source["mapping_metadata"].get(
            "category_source", "unknown"
        ),
    )
    result["label_provenance"] = canonical(provenance)
    result["review_metadata"] = canonical(review)
    return result


def validate_row(row):
    for h in HEADS:
        known = row[h + "_known"]
        field = LABEL_FIELDS[h]
        if not isinstance(known, bool):
            raise ValueError("known flags must be booleans")  # noqa: TRY004
        if field in ("subject_tag_ids", "editorial_format"):
            if row[field] is None and known:
                raise ValueError("known multilabel cannot be null")
            if row[field] == [] and not known:
                raise ValueError(
                    "unknown multilabel cannot manufacture empty negatives"
                )
        if row["split"] != "train" and row[h + "_train_eligible"]:
            raise ValueError("held-out training leakage")
        if (row["gate_unclear"] or row["reason"]) and (
            row[h + "_train_eligible"] or row[h + "_eval_eligible"]
        ):
            raise ValueError("excluded row eligibility mismatch")
        if (
            len(row[h + "_element_mask"])
            != {
                "category": 14,
                "subcategory": 74,
                "subject_tags": 90,
                "editorial_format": 16,
                "intent": 7,
            }[h]
        ):
            raise ValueError("element mask width mismatch")
    if sha(row["model_text"]) != row["input_hash"]:
        raise ValueError("model input hash mismatch")


def manifest(root, metadata):
    files = {
        str(p.relative_to(root)): {"bytes": p.stat().st_size, "sha256": digest(p)}
        for p in sorted(root.rglob("*"))
        if p.is_file() and p != root / "manifest.json"
    }
    write_json(root / "manifest.json", {"metadata": metadata, "files": files})
    return digest(root / "manifest.json")


def archive(root, target):
    with zipfile.ZipFile(
        target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as z:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                z.write(p, str(p.relative_to(root)))


def notebook():
    code = """import os, sys
from pathlib import Path
# Explicit paths supplied by you after manual upload/extraction; no Drive mount/write.
package = Path(os.environ['BRANDBRIDGE_PACKAGE_ROOT']).resolve()
code_root = Path(os.environ['BRANDBRIDGE_CODE_ROOT']).resolve()
sys.path.insert(0, str(code_root))
from brandbridge_output01.reader import verify_package, read_partition
metadata = verify_package(package)
print({'package_verified': True, 'model_executed': False})
# read_partition(package, 'train') yields typed rows with observation/eligibility masks.
# Do not print captions, post IDs, or validation rows in training logs.
"""
    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {
                "name": "python3",
                "display_name": "Python 3",
                "language": "python",
            }
        },
        "cells": [
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": [
                    "# Output 01 package verification\n",
                    "Data loading/preprocessing only. Embeddings, training and inference models await later prompts.\n",
                    "Extract code_bundle.zip into a separate code directory first. Install the supplied data dependency pins explicitly.",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": code.splitlines(keepends=True),
            },
        ],
    }


def run(config_path):
    config = yaml.safe_load(config_path.read_text())
    step = config["step3"]
    source = (REPO / step["frozen_snapshot"]).resolve()
    if digest(source / "manifest.json") != step["snapshot_manifest_sha256"]:
        raise ValueError("explicit frozen snapshot identity mismatch; no fallback")
    frozen = json.loads((source / "manifest.json").read_text())
    for name, hashed in frozen.items():
        if Path(name).name != name or digest(source / name) != hashed:
            raise ValueError("snapshot artifact checksum mismatch")
    if not json.loads((source / "audit.json").read_text())["passed"]:
        raise ValueError("snapshot audit failed")
    output = Path(os.environ[step["output_env"]]).expanduser().resolve()
    if output.is_relative_to(source):
        raise ValueError("export must not mutate frozen snapshot")
    for name in ("holder_env", "taxonomy_env"):
        protected = os.environ.get(config["roots"][name])
        if protected and output.is_relative_to(Path(protected).resolve()):
            raise ValueError("export must not write source roots")
    if (
        output.is_relative_to(REPO)
        and subprocess.run(
            ["git", "check-ignore", "-q", str(output) + "/"], cwd=REPO, check=False
        ).returncode
    ):
        raise ValueError("caption exports must be Git ignored")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    out = output / ("export_" + stamp)
    out.mkdir(parents=True, exist_ok=False)
    shared = out / "training_upload"
    shared.mkdir()
    protected = out / "protected_internal_test"
    protected.mkdir(mode=0o700)
    quarantine = out / "local_quarantine"
    quarantine.mkdir(mode=0o700)
    paths = {
        "train": shared / "train.parquet",
        "validation": shared / "validation.parquet",
        "test": protected / "internal_test.parquet",
        "quarantine": quarantine / "quarantine.parquet",
    }
    buffers = defaultdict(list)
    counts = Counter()
    original = Counter()
    members = []
    ids = set()
    identity_splits = defaultdict(set)
    creator_splits = defaultdict(set)
    row_hashes = {key: hashlib.sha256() for key in paths}
    writers = {
        key: pq.ParquetWriter(path, schema(), compression="zstd")
        for key, path in paths.items()
    }
    try:
        with gzip.open(source / "canonical_posts.jsonl.gz", "rt") as stream:
            for line in stream:
                row = canonical_row(json.loads(line))
                validate_row(row)
                if row["post_id"] in ids:
                    raise ValueError("duplicate post IDs")
                ids.add(row["post_id"])
                original[row["split"]] += 1
                if row["creator_id"]:
                    creator_splits[row["creator_id"]].add(row["split"])
                if row["identity_component_id"]:
                    identity_splits[row["identity_component_id"]].add(row["split"])
                dest = (
                    "quarantine"
                    if row["reason"]
                    or row["gate_unclear"]
                    or row["split"] not in ("train", "validation", "test")
                    else row["split"]
                )
                buffers[dest].append(row)
                counts[dest] += 1
                row_hashes[dest].update((canonical(row) + "\n").encode())
                if dest in ("train", "validation"):
                    members.append(
                        {
                            k: row[k]
                            for k in (
                                "post_id",
                                "creator_id",
                                "identity_component_id",
                                "split",
                                "source_record_hash",
                                "split_version",
                            )
                        }
                    )
                if len(buffers[dest]) >= 512:
                    writers[dest].write_table(
                        pa.Table.from_pylist(buffers[dest], schema=schema())
                    )
                    buffers[dest].clear()
        for key, buf in buffers.items():
            if buf:
                writers[key].write_table(pa.Table.from_pylist(buf, schema=schema()))
    finally:
        for writer in writers.values():
            writer.close()
    if any(
        len(s) > 1
        for mapping in (creator_splits, identity_splits)
        for s in mapping.values()
    ):
        raise ValueError("creator/component split leakage")
    for key, path in paths.items():
        if pq.ParquetFile(path).metadata.num_rows != counts[key]:
            raise ValueError("Parquet row count mismatch")
        if not pq.read_schema(path).equals(schema(), check_metadata=True):
            raise ValueError("Parquet type roundtrip mismatch")
        check = hashlib.sha256()
        for batch in pq.ParquetFile(path).iter_batches(batch_size=1024):
            for row in batch.to_pylist():
                validate_row(row)
                if key != "quarantine" and row["split"] != key:
                    raise ValueError("partition export mismatch")
                check.update((canonical(row) + "\n").encode())
        if check.digest() != row_hashes[key].digest():
            raise ValueError("Parquet value roundtrip mismatch")
    with (shared / "membership_train_validation.csv").open("w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "post_id",
                "creator_id",
                "identity_component_id",
                "split",
                "source_record_hash",
                "split_version",
            ],
        )
        writer.writeheader()
        writer.writerows(members)
    shutil.copyfile(source / "taxonomy.json", shared / "taxonomy.json")
    shutil.copyfile(source / "preprocessing.json", shared / "preprocessing.json")
    # Byte-identical inference preprocessing; fail if shared implementation drifted.
    portable = REPO / "experiments/output_01/portable/brandbridge_output01"
    if digest(portable / "preprocessing.py") != digest(
        REPO / "experiments/output_01/step2/preprocessing.py"
    ):
        raise ValueError("portable preprocessing drift")
    pins = {p: importlib.metadata.version(p) for p in ("pyarrow", "regex", "PyYAML")}
    requirements = "\n".join(k + "==" + v for k, v in pins.items()) + "\n"
    (shared / "requirements-data.lock.txt").write_text(requirements)
    bundle_version = (
        "output01_data_interfaces_v1_"
        + sha(canonical({name: digest(portable / name) for name in BUNDLE_FILES}))[:12]
    )
    with zipfile.ZipFile(
        shared / "code_bundle.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for name in BUNDLE_FILES:
            z.write(portable / name, "brandbridge_output01/" + name)
    code_meta = {
        "bundle_version": bundle_version,
        "allowlist": list(BUNDLE_FILES),
        "source_hashes": {
            str((portable / n).relative_to(REPO)): digest(portable / n)
            for n in BUNDLE_FILES
        },
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "custom_sklearn_classes": [],
        "implemented": "typed reader, checksum verification, schema/legacy adapter, exact preprocessing; no trained models or estimators exist at this stage",
    }
    write_json(shared / "code_manifest.json", code_meta)
    portable_config = {
        "experiment_family": config["experiment_family"],
        "stage": "export_only_no_fitting",
        "seed": 42,
        "dataset": {
            "snapshot_version": source.name,
            "source_manifest_sha256": step["snapshot_manifest_sha256"],
            "train": "train.parquet",
            "validation": "validation.parquet",
            "membership": "membership_train_validation.csv",
            "rows": {k: counts[k] for k in ("train", "validation")},
        },
        "taxonomy": "taxonomy.json",
        "preprocessing": "preprocessing.json",
        "availability_contract": "label_availability.json",
        "canonical_editorial_format": "editorial_format",
        "legacy_alias": "content_style",
        "model": {
            "name": "intfloat/multilingual-e5-small",
            "revision": None,
            "download_allowed": False,
            "execution_allowed": False,
        },
        "paths": {
            "package_root_env": "BRANDBRIDGE_PACKAGE_ROOT",
            "code_root_env": "BRANDBRIDGE_CODE_ROOT",
        },
        "dependencies": "requirements-data.lock.txt",
    }
    (shared / "training.yaml").write_text(
        yaml.safe_dump(portable_config, sort_keys=False)
    )
    contract = {
        "version": "output01_label_availability_v1",
        "canonical_names": LABEL_FIELDS,
        "legacy_aliases": {
            "content_style": "editorial_format",
            "content_style_known": "editorial_format_known",
        },
        "unknown_multilabel": None,
        "assessed_empty_multilabel": [],
        "known": "head observation, independent of membership and train/eval eligibility",
        "finalized": "owner-confirmed effective assessment: workbook finalized OR bound 10000 AI-finalized run; does not certify human review",
        "has_topics": "nonempty historical topic evidence; not an invented annotation",
        "single_label_empty": "assessed absence skips CE; no None class",
        "loss_mask": "head train_eligible AND per-label element_mask; never manufacture negatives on unknown fields",
        "evaluation": "per-head eval_eligible is provisional reference; human gold requires human_eval_eligible; preserve fixed taxonomy/denominators",
        "workbook_authority": "owner regards workbook import authoritative; conflicting annotations remain unchanged and excluded pending later review",
        "source_raw_values": "retained in frozen local audit, not copied wholesale into upload metadata",
        "quarantine": "all row-level exclusions are local only; original split retained in local quarantine rows",
        "models": "no sklearn estimators/custom classes yet; later model stages must extend the allowlist/import verification/dependency pins before transfer",
    }
    write_json(shared / "label_availability.json", contract)
    write_json(shared / "verify_package.ipynb", notebook())
    (shared / "TRANSFER.txt").write_text(
        "Manual transfer only. No upload or Drive mount has run.\nSuggested NEW root: BrandBridge_Output01_FrozenE5_v1 (proposal; existence unverified).\nChoose your actual mounted root explicitly; do not overwrite BrandBridge_category_classification_freeze_01.\nPlace this package under datasets/"
        + source.name
        + "/train_validation/.\nExtract code_bundle.zip separately under code/"
        + bundle_version
        + "/. Do not extract inside the checksummed package.\nSet BRANDBRIDGE_PACKAGE_ROOT to the extracted dataset package and BRANDBRIDGE_CODE_ROOT to the directory containing brandbridge_output01.\nInstall requirements-data.lock.txt explicitly, then copy the thin verification notebook outside the checksummed package before executing it.\ncaches/<cache_id>, runs/<run_id>, reports/, final_evaluation/ are future destinations, not created here.\nNo internal Test/quarantine files belong in this training upload. No training or Test scoring is implemented here.\n"
    )
    metadata = {
        "snapshot_version": source.name,
        "source_manifest_sha256": step["snapshot_manifest_sha256"],
        "rows": {k: counts[k] for k in ("train", "validation")},
        "bundle_version": bundle_version,
        "model_executed": False,
        "upload_performed": False,
    }
    manifest(shared, metadata)
    verify_package(shared)
    smoke_import(shared)
    for folder, kind in (
        (protected, "protected_internal_test"),
        (quarantine, "local_quarantine"),
    ):
        manifest(
            folder,
            {
                "package_kind": kind,
                "source_manifest_sha256": step["snapshot_manifest_sha256"],
                "rows": counts["test" if folder == protected else "quarantine"],
                "upload_allowed": False,
            },
        )
        for path in folder.iterdir():
            path.chmod(0o600)
    archive(shared, out / "training_upload.zip")
    # Independent allowlist & sensitive-content checks (including nested code archive).
    allowed = {
        "train.parquet",
        "validation.parquet",
        "taxonomy.json",
        "preprocessing.json",
        "requirements-data.lock.txt",
        "code_bundle.zip",
        "code_manifest.json",
        "training.yaml",
        "label_availability.json",
        "verify_package.ipynb",
        "TRANSFER.txt",
        "membership_train_validation.csv",
        "manifest.json",
    }
    validate_upload(shared, allowed)
    suggested = "BrandBridge_Output01_FrozenE5_v1/"
    checks = []
    for file in sorted(shared.iterdir()):
        checks.append(
            {
                "local_source": str(file),
                "suggested_destination": suggested
                + "datasets/"
                + source.name
                + "/train_validation/"
                + file.name,
                "bytes": file.stat().st_size,
                "sha256": digest(file),
                "required": "required",
            }
        )
    checks.append(
        {
            "local_source": str(shared / "code_bundle.zip"),
            "suggested_destination": suggested
            + "code/"
            + bundle_version
            + "/ (extract here)",
            "bytes": (shared / "code_bundle.zip").stat().st_size,
            "sha256": digest(shared / "code_bundle.zip"),
            "required": "required alternative code location",
        }
    )
    checks.append(
        {
            "local_source": str(out / "training_upload.zip"),
            "suggested_destination": suggested
            + "datasets/"
            + source.name
            + "/train_validation/ (extract here)",
            "bytes": (out / "training_upload.zip").stat().st_size,
            "sha256": digest(out / "training_upload.zip"),
            "required": "optional archive alternative to individual files",
        }
    )
    with (out / "upload_checklist.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(checks[0]))
        writer.writeheader()
        writer.writerows(checks)
    audit = {
        "passed": True,
        "config_sha256": digest(config_path),
        "export_code_sha256": digest(Path(__file__)),
        "original_membership_counts": dict(original),
        "exported_rows": dict(counts),
        "source_rows": len(ids),
        "creators": len(creator_splits),
        "components": len(identity_splits),
        "no_creator_component_leaks": True,
        "source_manifest_sha256": step["snapshot_manifest_sha256"],
        "training_package_manifest_sha256": digest(shared / "manifest.json"),
        "protected_test_manifest_sha256": digest(protected / "manifest.json"),
        "source_db_accessed": False,
        "external_unseen_accessed": False,
        "drive_write_performed": False,
        "model_executed": False,
        "bundle_isolated_import_passed": True,
        "parquet_value_roundtrip_passed": True,
        "dependency_pins": pins,
        "bundle": code_meta,
    }
    write_json(out / "audit.json", audit)
    (out / "summary.txt").write_text(
        "Output 01 Step 3 — local exports only\n"
        + json.dumps(audit, indent=2)
        + "\nSee upload_checklist.csv. Only training_upload.zip / training_upload contents are intended for manual training transfer. Protected internal Test and quarantine remain local.\n"
    )
    manifest(
        out,
        {
            "package_kind": "LOCAL_EXPORT_ROOT_DO_NOT_UPLOAD",
            "training_archive_sha256": digest(out / "training_upload.zip"),
        },
    )
    return out, True


def validate_upload(root, allowed):
    if {p.name for p in root.iterdir()} != allowed:
        raise ValueError("training package allowlist violation")
    forbidden = (
        "DATABASE_URL",
        "TRAINING_READER_PASSWORD",
        "postgresql://",
        "BEGIN PRIVATE KEY",
        "sk-proj-",
        "ghp_",
    )
    for file in root.iterdir():
        if file.suffix in (".json", ".yaml", ".txt", ".ipynb"):
            text = file.read_text()
            if any(token in text for token in forbidden):
                raise ValueError("sensitive configuration in upload package")
    with zipfile.ZipFile(root / "code_bundle.zip") as z:
        if set(z.namelist()) != {"brandbridge_output01/" + n for n in BUNDLE_FILES}:
            raise ValueError("code bundle allowlist violation")
        if any(
            token.encode() in z.read(name)
            for name in z.namelist()
            for token in forbidden
        ):
            raise ValueError("sensitive code payload")


def smoke_import(shared):
    """Import every bundled module outside the repository, without implicit app paths."""
    with tempfile.TemporaryDirectory(prefix="output01_bundle_") as temp:
        with zipfile.ZipFile(shared / "code_bundle.zip") as z:
            z.extractall(temp)
        code = (
            "import sys; sys.path.insert(0,"
            + repr(temp)
            + "); from brandbridge_output01 import schema, reader, preprocessing; reader.verify_package("
            + repr(str(shared))
            + "); assert len(schema.schema()) > 20"
        )
        subprocess.run(
            [sys.executable, "-I", "-c", code],
            cwd=temp,
            check=True,
            capture_output=True,
            text=True,
        )
