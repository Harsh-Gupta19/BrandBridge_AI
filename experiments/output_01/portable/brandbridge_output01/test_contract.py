"""Explicitly frozen final-evaluation policy and separately guarded Test staging."""

from __future__ import annotations

import csv
import importlib.metadata
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

from .embedding_cache import atomic_json, publish
from .reader import digest, verify_package
from .val_io import copy_sealed, fingerprint, seal, separate_outputs, verified
from .val_reports import metric_protocol

EVALUATION_FILES = (
    "__init__.py",
    "schema.py",
    "reader.py",
    "embedding_cache.py",
    "head_data.py",
    "head_baselines.py",
    "head_hierarchy.py",
    "head_metrics.py",
    "head_mlp.py",
    "head_training.py",
    "head_predict.py",
    "head_cli.py",
    "val_io.py",
    "val_predictions.py",
    "val_metrics.py",
    "val_bootstrap.py",
    "val_reports.py",
    "val_compare.py",
    "val_cli.py",
    "preprocessing.py",
    "embedding_runtime.py",
    "test_contract.py",
    "test_evaluation.py",
    "test_cli.py",
)


def evaluation_hashes():
    return {name: digest(Path(__file__).parent / name) for name in EVALUATION_FILES}


def require_launch(execute):
    if execute is not True:
        raise ValueError(
            "Explicit --execute-final-evaluation / RUN_FINAL_EVALUATION=True required; no Test input opened"
        )


def selected_identity(root):
    root = Path(root)
    verified(root)
    s = json.loads((root / "selection_manifest.json").read_text())
    if (
        s["role"] != "selected_by_post_threshold_validation_point_score"
        or not s["winner"]["selectable"]
        or s["winner"]["failures"]
        or s["model_changed"]
        or s["thresholds_refitted"]
        or s["test_evaluated"]
    ):
        raise ValueError("requires intact validation-selected frozen bundle")
    if s["comparison"]["source"]["protocol"] != metric_protocol():
        raise ValueError("Validation metric policy implementation changed")
    for name, expected in s["source_binding"]["code_sha256"].items():
        if Path(name).name != name or digest(Path(__file__).parent / name) != expected:
            raise ValueError("frozen inference implementation differs")
    model = s["training_model_generation"]["model_filename"]
    if (
        digest(root / model) != s["identity"]["model_sha256"]
        or digest(root / "thresholds.json") != s["identity"]["thresholds_sha256"]
    ):
        raise ValueError("model/threshold/selection identity mismatch")
    with zipfile.ZipFile(root / "inference_code.zip") as z:
        expected = {
            "brandbridge_output01/" + n: h
            for n, h in s["source_binding"]["code_sha256"].items()
        }
        if set(z.namelist()) != set(expected):
            raise ValueError("frozen inference archive allowlist mismatch")
        import hashlib

        if any(hashlib.sha256(z.read(n)).hexdigest() != h for n, h in expected.items()):
            raise ValueError("frozen inference archive hash mismatch")
    return s


def freeze_policy(selected, training_package, source_spec, local_root, output_root):
    """No Test bytes read: bind selection, metric/eligibility/split and source manifests."""
    separate_outputs(local_root, output_root, [selected, training_package])
    s = selected_identity(selected)
    manifest = verify_package(training_package)
    refs = s["source_binding"]["references"]
    if (
        digest(Path(training_package) / "manifest.json")
        != refs["package_manifest_sha256"]
    ):
        raise ValueError("training snapshot differs from selection")
    spec = json.loads(Path(source_spec).read_text())
    if spec["snapshot_sha256"] != manifest["metadata"]["source_manifest_sha256"]:
        raise ValueError("Test source belongs to another snapshot")
    settings = s["validation_identity"]["encoder_cache_identity"]["settings"]
    expected = {
        "dimension": 384,
        "dtype": "float32",
        "pooling": "attention_mask_mean",
        "normalization": "l2",
        "max_length": 128,
    }
    if any(settings.get(k) != value for k, value in expected.items()):
        raise ValueError("encoder settings differ from frozen embedding contract")
    for field, name in (
        ("annotation_contract_sha256", "label_availability.json"),
        ("preprocessing_sha256", "preprocessing.json"),
        ("taxonomy_sha256", "taxonomy.json"),
        ("split_membership_sha256", "membership_train_validation.csv"),
    ):
        if manifest["files"][name]["sha256"] != s["validation_identity"][field]:
            raise ValueError(
                "eligibility/preprocessing/taxonomy/split contract differs"
            )
    policy = {
        "version": "output01_internal_test_policy_v1",
        "selection_id": s["selection_id"],
        "selected_manifest_sha256": digest(Path(selected) / "manifest.json"),
        "winner": s["winner"]["run_id"],
        "training_manifest_sha256": refs["package_manifest_sha256"],
        "metric_protocol": metric_protocol(),
        "reference_eligibility": "unchanged per-head eval_eligible AND element masks; no confidence filtering",
        "reference_title": "proxy-label internal Test unless per-head independent human review evidenced",
        "weak_formats": "weak-reference unless independently human-reviewed",
        "source_spec": spec,
        "encoder": s["validation_identity"]["encoder_cache_identity"],
        "evaluation_code_sha256": evaluation_hashes(),
        "candidates": [s["winner"]["run_id"]],
        "test_based_winner_changes_allowed": False,
        "threshold_adjustment_allowed": False,
        "external_unseen_access_allowed": False,
        "chunk_rows": 256,
        "batch_size": 64,
        "bootstrap_resamples": 1000,
        "bootstrap_seed": 42,
    }
    ident = fingerprint(policy)
    destination = Path(output_root) / "policies" / ident
    if destination.exists():
        verified(destination)
        return destination
    local = Path(local_root) / ident
    local.mkdir(parents=True, exist_ok=False)
    atomic_json(local / "evaluation_contract.json", policy)
    seal(
        local,
        {
            "kind": "frozen_internal_test_policy",
            "identity": ident,
            "test_opened": False,
        },
    )
    copy_sealed(local, destination)
    return destination


def read_policy(path):
    manifest = verified(path)
    p = json.loads((Path(path) / "evaluation_contract.json").read_text())
    if manifest["metadata"].get("kind") != "frozen_internal_test_policy" or manifest[
        "metadata"
    ].get("identity") != fingerprint(p):
        raise ValueError("evaluation policy identity mismatch")
    if p["metric_protocol"] != metric_protocol():
        raise ValueError("frozen metric policy changed")
    current = evaluation_hashes()
    if current != p["evaluation_code_sha256"]:
        raise ValueError("evaluation code differs from frozen policy")
    return p


def stage_test(
    policy_root,
    test_source,
    quarantine_source,
    local_root,
    output_root,
    *,
    allow_staging=False,
):
    """Only explicit later staging; copy internal Test and caption-free Test exclusions."""
    if allow_staging is not True:
        raise ValueError(
            "Explicit --allow-test-staging required; no Test source opened"
        )
    separate_outputs(
        local_root, output_root, [policy_root, test_source, quarantine_source]
    )
    policy = read_policy(policy_root)
    spec = policy["source_spec"]
    for key, root in (
        ("test", Path(test_source)),
        ("quarantine", Path(quarantine_source)),
    ):
        if digest(root / "manifest.json") != spec[key + "_manifest_sha256"]:
            raise ValueError("frozen Test/quarantine source manifest mismatch")
        verify_package(root)
    excluded = pq.read_table(
        Path(quarantine_source) / "quarantine.parquet",
        columns=[
            "post_id",
            "creator_id",
            "identity_component_id",
            "split",
            "reason",
            "gate_unclear",
            "gate_reason",
            "category_v1",
            "input_hash",
        ],
    ).to_pylist()
    excluded = [r for r in excluded if r["split"] == "test"]
    counts = Counter(r["reason"] or "rule_gate" for r in excluded)
    gated = [r for r in excluded if r["gate_unclear"]]
    metadata = {
        "source_spec": spec,
        "policy_sha256": digest(Path(policy_root) / "manifest.json"),
        "excluded_test_rows": len(excluded),
        "exclusion_reasons": dict(counts),
        "rule_gated_test_rows": len(gated),
        "gate_source_category_disagreements": sum(
            r["category_v1"] not in (None, "", "Unclear") for r in gated
        ),
        "gate_source_category_counts": dict(
            Counter(r["category_v1"] or "unknown" for r in gated)
        ),
    }
    ident = fingerprint(metadata)
    destination = Path(output_root) / "internal_test_packages" / ident
    if destination.exists():
        verified(destination)
        return destination
    local = Path(local_root) / ident
    local.mkdir(parents=True, exist_ok=False)
    publish(
        Path(test_source) / "internal_test.parquet", local / "internal_test.parquet"
    )
    atomic_json(local / "exclusions.json", excluded)
    atomic_json(local / "source_audit.json", metadata)
    seal(
        local,
        {
            "kind": "protected_internal_test_only",
            "policy_sha256": metadata["policy_sha256"],
        },
    )
    copy_sealed(local, destination)
    return destination


def validate_sources(policy_root, selected, training_package, staged):
    policy = read_policy(policy_root)
    s = selected_identity(selected)
    if sys.version_info[:2] not in ((3, 11), (3, 12)):
        raise ValueError("final evaluation requires pinned Python3.11/3.12 environment")
    for path, key in (
        (Path(selected) / "manifest.json", "selected_manifest_sha256"),
        (Path(training_package) / "manifest.json", "training_manifest_sha256"),
    ):
        if digest(path) != policy[key]:
            raise ValueError("frozen selected/source identity mismatch")
    verify_package(training_package)
    verified(staged)
    audit = json.loads((Path(staged) / "source_audit.json").read_text())
    if (
        audit["source_spec"] != policy["source_spec"]
        or audit["policy_sha256"] != digest(Path(policy_root) / "manifest.json")
        or digest(Path(staged) / "internal_test.parquet")
        != policy["source_spec"]["test_parquet_sha256"]
    ):
        raise ValueError("staged internal Test differs from frozen source/policy")
    for name, expected in s["source_binding"]["versions"].items():
        if importlib.metadata.version(name) != expected:
            raise ValueError("frozen environment mismatch: " + name)
    from .embedding_runtime import REVISION

    encoder = policy["encoder"]
    if (
        encoder["encoder"]["encoder_revision"] != REVISION
        or encoder["settings"]["max_length"] != 128
    ):
        raise ValueError("encoder/max-length contract mismatch")
    # Read Test only after the explicit caller guard and metadata verification above.
    rows = pq.read_table(Path(staged) / "internal_test.parquet").to_pylist()
    exclusions = json.loads((Path(staged) / "exclusions.json").read_text())
    if (
        len(rows) != policy["source_spec"]["test_rows"]
        or len(exclusions) != audit["excluded_test_rows"]
    ):
        raise ValueError("internal Test population count mismatch")
    with (Path(training_package) / "membership_train_validation.csv").open(
        newline=""
    ) as f:
        development = list(csv.DictReader(f))
    for field in ("post_id", "creator_id", "identity_component_id"):
        values = [r[field] for r in rows + exclusions]
        if any(not isinstance(v, str) or not v for v in values):
            raise ValueError("missing internal Test identity")
        if set(values) & {r[field] for r in development}:
            raise ValueError("Test/development identity leakage: " + field)
    ids = [r["post_id"] for r in rows + exclusions]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate Test membership")
    dev_hashes = set()
    for split in ("train", "validation"):
        dev_hashes.update(
            pq.read_table(
                Path(training_package) / (split + ".parquet"), columns=["input_hash"]
            )["input_hash"].to_pylist()
        )
    if {r["input_hash"] for r in rows} & dev_hashes:
        raise ValueError("exact model-input duplicate crosses internal split")
    return policy, s, rows, exclusions, audit
