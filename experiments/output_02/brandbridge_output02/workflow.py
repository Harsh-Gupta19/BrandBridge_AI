"""Normal audit/train/report/predict are Train/validation only. Test is explicitly separate."""

from __future__ import annotations

import copy
import itertools
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import (
    event,
    fingerprint,
    seal,
    verified,
)

from .artifacts import environment, load_bundle, save_bundle
from .cache import Cache
from .config import CLASSES, EXPERIMENT, MODELS, VARIANTS
from .data import load_dataset
from .evaluation import evaluate, paired
from .features import matrix, names
from .inference import predict
from .reporting import comparison_report, csv_table, report
from .schema import write_outputs
from .thresholds import tune
from .training import fit


def unique(root: Path, prefix: str) -> Path:
    path = Path(root) / (
        prefix
        + "_"
        + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        + "_"
        + uuid.uuid4().hex[:8]
    )
    path.mkdir(parents=True, exist_ok=False)
    return path


def audit(config: dict) -> dict:
    missing = []
    for key in (
        "training_package",
        "membership_csv",
        "hand_labels_csv",
        "preprocessing_asset",
        "train_cache",
        "validation_cache",
    ):
        value = config["inputs"].get(key)
        if not value or not all(
            Path(p).exists() for p in (value if isinstance(value, list) else [value])
        ):
            missing.append(key)
    result = {
        "experiment_id": EXPERIMENT,
        "missing_inputs": missing,
        "real_training": False,
        "test_accessed": False,
        "environment": environment(),
    }
    package_path = config["inputs"].get("training_package")
    if package_path and Path(package_path).is_dir():
        import pyarrow.parquet as pq

        from experiments.output_01.portable.brandbridge_output01.reader import (
            verify_package,
        )

        verify_package(package_path)
        result["source_inventory"] = {}
        for split in ("train", "validation"):
            table = pq.ParquetFile(Path(package_path) / (split + ".parquet"))
            columns = table.schema_arrow.names
            result["source_inventory"][split] = {
                "rows": table.metadata.num_rows,
                "commercial_fields_present": [
                    n
                    for n in (
                        "commercial_intent_weak",
                        "commercial_intent_status",
                        "platform_paid_partnership",
                    )
                    if n in columns
                ],
                "columns": columns,
            }
    if not missing:
        records, _asset, data_audit = load_dataset(config)
        cache = Cache(
            {s: config["inputs"][s + "_cache"] for s in ("train", "validation")}, config
        )
        needed = [
            r
            for r in records
            if r["_train"] or (r["_eval"] and r["_rule"].class_id is None)
        ]
        for r in needed:
            cache.lookup(r)
        support = np.bincount(
            [r["_target"] for r in records if r["_train"]], minlength=4
        ).tolist()
        result.update(
            data=data_audit,
            classifier_train_support=dict(zip(CLASSES, support, strict=True)),
            cache=cache.identities,
            four_class_training_supported=all(support),
            rows=len(records),
        )
    result["ready_for_real_training"] = (
        not missing
        and result.get("four_class_training_supported", False)
        and all(
            result["environment"]["versions"][name] is not None
            for name in ("lightgbm", "matplotlib")
        )
        and bool(config["outputs"].get("root"))
    )
    return result


def train(config: dict) -> Path:
    status = audit(config)
    if not status["ready_for_real_training"]:
        raise ValueError("Training blocked: " + json.dumps(status))
    rows, asset, data_audit = load_dataset(config)
    destination = Path(config["outputs"]["root"]).resolve()
    for key in ("training_package", "train_cache", "validation_cache"):
        value = config["inputs"][key]
        for source in value if isinstance(value, list) else [value]:
            if destination.is_relative_to(Path(source).resolve()):
                raise ValueError("Output directory must be separate from frozen inputs")
    root = unique(destination, "output02")
    (root / "resolved_config.json").write_text(json.dumps(config, indent=2) + "\n")
    (root / "environment.json").write_text(json.dumps(environment(), indent=2) + "\n")
    (root / "eligibility.json").write_text(json.dumps(data_audit, indent=2) + "\n")
    cache = Cache(
        {s: config["inputs"][s + "_cache"] for s in ("train", "validation")}, config
    )
    train_rows = [r for r in rows if r["_train"]]
    validation = [r for r in rows if r["split"] == "validation" and r["_eval"]]
    routed = [r for r in validation if r["_rule"].class_id is None]
    y = np.array([r["_target"] for r in routed], int)
    groups = [r["identity_component_id"] for r in routed]
    leaderboard = []
    replicates = {}
    contenders = {}
    population = fingerprint(
        [(r["post_id"], r["_target"], r["_provenance"]) for r in validation]
    )
    for model, variant in itertools.product(MODELS, VARIANTS):
        run_id = model + "_" + variant
        path = root / run_id
        path.mkdir()
        estimator, weight_summary = fit(
            model, variant, train_rows, routed, cache, config
        )
        probabilities = (
            estimator.predict_proba(matrix(routed, variant, cache))
            if routed
            else np.empty((0, 4))
        )
        thresholds, search = tune(y, probabilities, groups, config)
        version = EXPERIMENT + "/" + root.name + "/" + run_id
        bundle = {
            "estimator": estimator,
            "variant": variant,
            "model": model,
            "thresholds": thresholds,
            "config": copy.deepcopy(config),
            "model_version": version,
            "feature_names": names(config, variant),
            "class_order": list(CLASSES),
            "population_sha256": population,
        }
        output = predict(bundle, validation, cache)
        metrics, reps = evaluate(output, config)
        (path / "metrics.json").write_text(
            json.dumps(metrics, indent=2, allow_nan=False) + "\n"
        )
        (path / "weights.json").write_text(json.dumps(weight_summary, indent=2) + "\n")
        (path / "thresholds.json").write_text(json.dumps(thresholds, indent=2) + "\n")
        csv_table(path / "threshold_search.csv", search)
        (path / "features.json").write_text(
            json.dumps(
                {
                    "names": bundle["feature_names"],
                    "dimension": len(bundle["feature_names"]),
                },
                indent=2,
            )
            + "\n"
        )
        write_outputs(output, path)
        report(path, metrics)
        identity = {
            "data": data_audit["fingerprints"],
            "cache": cache.identities,
            "population_sha256": population,
            "environment": environment(),
            "config_sha256": fingerprint(config),
        }
        save_bundle(path / "bundle", bundle, asset, identity)
        seal(path, identity)
        primary = metrics["brand_high"]
        qualifies = (
            primary["precision"] is not None
            and primary["precision"] >= 0.9
            and primary["support_safeguard"]
        )
        leaderboard.append(
            {
                "experiment": EXPERIMENT,
                "run_id": run_id,
                "model": model,
                "variant": variant,
                "macro_f1": metrics["macro_f1"],
                "brand_high_precision": primary["precision"],
                "accepted": primary["accepted"],
                "creators": primary["creator_count"],
                "qualifies": qualifies,
                "selection_score": metrics["macro_f1"] if qualifies else None,
                "test_evaluated": False,
            }
        )
        replicates[run_id] = reps
        contenders[run_id] = path / "bundle"
        event(root, "candidate_complete", leaderboard[-1])
    assert len(leaderboard) == 6
    csv_table(root / "leaderboard.csv", leaderboard)
    # Append-only event files are authoritative; this aggregate CSV is a regenerable view.
    ledger = destination / "output02_events"
    event(ledger, "validation_contenders", {"run": root.name, "rows": leaderboard})
    all_rows = []
    for record in sorted((ledger / "events").glob("*.json")):
        value = json.loads(record.read_text())["details"]
        all_rows.extend(dict(r, batch_run=value["run"]) for r in value["rows"])
    csv_table(destination / "leaderboard.csv", all_rows)
    (root / "paired_differences.json").write_text(
        json.dumps(
            {
                a + " minus " + b: paired(replicates[a], replicates[b])
                for a, b in itertools.combinations(replicates, 2)
            },
            indent=2,
            allow_nan=False,
        )
        + "\n"
    )
    eligible = [r for r in leaderboard if r["qualifies"]]
    winner = (
        min(eligible, key=lambda r: (-r["selection_score"], r["run_id"]))
        if eligible
        else None
    )
    selection = {
        "winner": winner["run_id"] if winner else None,
        "reason": None if winner else "no candidate meets selection requirements",
        "selected_bundle": str(contenders[winner["run_id"]].relative_to(root))
        if winner
        else None,
        "validation_only": True,
        "test_accessed": False,
        "population_sha256": population,
        "caveat": "Exploratory validation selection and thresholds; not an independent safety guarantee",
    }
    if winner:
        selection["selected_manifest_sha256"] = digest(
            contenders[winner["run_id"]] / "manifest.json"
        )
    (root / "selection.json").write_text(json.dumps(selection, indent=2) + "\n")
    comparison_report(root, leaderboard, selection)
    event(root, "selection_frozen", selection)
    seal(root, {"stage": "validation_only", "data": data_audit["fingerprints"]})
    return root


def evaluate_test(
    config: dict, run: Path, package: Path, test_cache: Path, *, execute: bool = False
) -> Path:
    if not execute:
        raise ValueError("Real Test evaluation requires --execute-test explicitly")
    verified(run)
    selection = json.loads((run / "selection.json").read_text())
    if not selection.get("selected_bundle"):
        raise ValueError("No validation-selected candidate")
    bundle_path = (run / selection["selected_bundle"]).resolve()
    if not bundle_path.is_relative_to(run.resolve()):
        raise ValueError("Unsafe selected bundle path")
    if digest(bundle_path / "manifest.json") != selection["selected_manifest_sha256"]:
        raise ValueError("Selected bundle/threshold identity changed")
    bundle, asset = load_bundle(bundle_path)
    from .config import portable_config

    if portable_config(config) != bundle["config"]:
        raise ValueError("Test metric/rule/config policy differs from selected freeze")
    identity = json.loads((bundle_path / "manifest.json").read_text())["metadata"][
        "data"
    ]
    if digest(config["inputs"]["membership_csv"]) != identity.get(
        "frozen_membership", identity["membership_csv"]
    ):
        raise ValueError(
            "Test requires the original frozen membership identity; split changes are forbidden"
        )
    if json.loads(Path(config["inputs"]["preprocessing_asset"]).read_text()) != asset:
        raise ValueError("Test preprocessing differs from selected bundle")
    event_root = Path(config["outputs"]["root"]) / "test_events"
    event_root.mkdir(parents=True, exist_ok=True)
    marker = event_root / (selection["selected_manifest_sha256"] + ".json")
    with marker.open("x") as f:
        json.dump(
            {
                "event": "test_launch_reserved",
                "selected_manifest_sha256": selection["selected_manifest_sha256"],
            },
            f,
        )
    rows, _, data_audit = load_dataset(config, test=True, test_package=package)
    records = [r for r in rows if r["_eval"]]
    cache = Cache({"test": test_cache}, config, allow_test=True)
    output = predict(bundle, records, cache)
    metrics, _ = evaluate(output, config)
    root = unique(Path(config["outputs"]["root"]), "internal_test")
    write_outputs(output, root, "predictions_test")
    (root / "metrics_test.json").write_text(
        json.dumps(metrics, indent=2, allow_nan=False) + "\n"
    )
    report(root, metrics)
    seal(
        root,
        {
            "selected_manifest": selection["selected_manifest_sha256"],
            "data": data_audit["fingerprints"],
            "no_refit": True,
            "thresholds_unchanged": True,
        },
    )
    event(
        event_root,
        "test_complete",
        {
            "output": str(root),
            "winner_preserved": True,
            "external_unseen_accessed": False,
        },
    )
    return root
