"""Explicit successful Step 3 references; no recursive artifact search."""

from __future__ import annotations

from pathlib import Path

from app.ml.evaluation.category_frozen_comparison import validate_scenario
from app.ml.inference.colab_readiness.artifacts import Source
from app.ml.inference.colab_readiness.runtime import check_resources, environment, stage_candidate
from app.ml.inference.colab_readiness.worker import StagedCatalog
from app.ml.training.category_classification.config import digest, file_hash

from .persistence import read_json


def code_identity(config) -> dict:
    from app.ml.training.category_classification.config import REPO, provenance

    transfer = REPO / "transfer_manifest.json"
    if config.code_bundle:
        bundle = Path(config.code_bundle)
        if not bundle.is_file():
            raise ValueError("Configured code bundle is missing")
        bundle_sha = file_hash(bundle)
    else:
        bundle_sha = None
    if transfer.is_file():
        record = read_json(transfer)
        for raw, sha in record["files"].items():
            if file_hash(REPO / raw) != sha:
                raise ValueError("Code differs from transfer manifest: " + raw)
        return {
            "bundle_sha256": bundle_sha,
            "transfer_manifest_sha256": file_hash(transfer),
            "revision": record["code_revision"],
            "dirty_working_tree": record["dirty_working_tree"],
        }
    # Source use is explicit, and hashes the executable helper packages.
    roots = [
        "inference/colab_batch",
        "inference/colab_readiness",
        "inference/category_console",
        "training/category_classification",
    ]
    identity = {
        str(p.relative_to(REPO)): file_hash(p)
        for folder in roots
        for p in (REPO / "backend/app/ml" / folder).rglob("*")
        if p.suffix in {".py", ".html"}
    }
    return {"bundle_sha256": bundle_sha, "source_sha256": digest(identity), **provenance()}


def scenarios(config) -> dict:
    result = {}
    for key, path in config.scenario_paths.items():
        definition = read_json(Path(path))
        validate_scenario(definition, definition["original_labels"])
        if key != definition["scenario_id"]:
            raise ValueError("Scenario ID differs from configured path")
        result[key] = {"definition": definition, "sha256": file_hash(Path(path))}
    return result


def references(config) -> tuple[dict, dict]:
    register = read_json(Path(config.register_path))
    registered = {c["candidate_id"]: c for c in register["candidates"]}
    specs, refs = {}, {}
    for key in config.candidate_ids:
        if key not in registered:
            raise ValueError("Unknown frozen candidate: " + key)
        directory = Path(config.readiness_runs[key]).expanduser().resolve()
        manifest = read_json(directory / "session_manifest.json")
        if not manifest.get("drive_save_verified"):
            raise ValueError("Readiness persistence is not verified: " + key)
        if manifest["context"]["register_sha256"] != file_hash(Path(config.register_path)):
            raise ValueError("Readiness reference uses a different frozen register")
        inventory = read_json(directory / "artifact_inventory.json")
        matches = [r for r in inventory if r["candidate_id"] == key]
        if len(matches) != 1:
            raise ValueError("Readiness reference has missing/duplicate candidate: " + key)
        row = matches[0]
        required = [
            "artifact_identity_verified",
            "required_files_complete",
            "staging_verified",
            "load_verified",
            "english_inference_completed",
            "hindi_inference_completed",
        ]
        if row.get("status") != "inference_completed" or not all(
            row.get(k) is True for k in required
        ):
            raise ValueError("Readiness reference did not pass every check: " + key)
        if row["candidate"] != registered[key]:
            raise ValueError("Readiness candidate/run identity differs from frozen register")
        for role, evidence in registered[key]["expected_artifact_sha256"].items():
            if role in row["sources"] and row["sources"][role]["sha256"] != evidence["sha256"]:
                raise ValueError("Readiness artifact differs from preservation hash: " + role)
        row["source_presence_warnings"] = []
        for record in row["sources"].values():
            source = Source(Path(record["path"]), record.get("member"))
            if not source.path.resolve().is_relative_to(Path(config.artifact_root).resolve()):
                raise ValueError("Readiness source is outside configured artifact root")
            try:
                if source.size != record["bytes"]:
                    raise ValueError("Changed artifact size: " + source.display)
            except (OSError, KeyError, ValueError) as error:
                row["source_presence_warnings"].append(f"{type(error).__name__}: {error}")
        row["device"] = "cpu" if "_01_" in registered[key]["method_id"] else config.device
        row["scenario_definitions"] = scenarios(config)
        specs[key] = row
        refs[key] = {
            "directory": str(directory),
            "manifest_sha256": file_hash(directory / "session_manifest.json"),
            "inventory_sha256": file_hash(directory / "artifact_inventory.json"),
        }
    return specs, refs


def inference_identity(spec: dict) -> dict:
    return {
        "candidate": spec["candidate"],
        "sources": {k: r["sha256"] for k, r in spec["sources"].items()},
        "expected_sklearn": spec["expected_sklearn"],
        "expected_joblib": spec["expected_joblib"],
        "device": spec["device"],
        "dtype": spec["dtype"],
    }


def stage(spec: dict, config, scratch: Path) -> dict:
    identity = digest({k: v for k, v in inference_identity(spec).items() if k != "device"})
    cache = Path(config.staging_root) / "verified_batch_candidates" / identity
    # Reuse an intact same-runtime Step 3 staging directory or a prior batch cache.
    old_model = spec.get("paths", {}).get("model")
    old_candidates = []
    if old_model:
        p = Path(old_model)
        old_candidates = [
            p.parent / "staging_manifest.json",
            p.parent.parent / "staging_manifest.json",
        ]
    for path in [cache / "staging_manifest.json", *old_candidates]:
        if not path.is_file() or not (path.parent / "STAGING_COMPLETE").is_file():
            continue
        saved = read_json(path)
        if {k: v for k, v in inference_identity(saved).items() if k != "device"} != {
            k: v for k, v in inference_identity(spec).items() if k != "device"
        }:
            continue
        StagedCatalog(saved).verify(spec["candidate_id"])
        return {
            **saved,
            "device": spec["device"],
            "scenario_definitions": spec["scenario_definitions"],
        }
    if spec.get("source_presence_warnings"):
        raise ValueError(
            "No valid local staging and source artifacts unavailable: "
            + str(spec["source_presence_warnings"])
        )
    check_resources(spec, environment(scratch), copying=True)
    if cache.exists():
        raise ValueError(
            "Incomplete/corrupt staging cache; inspect it and choose fresh staging_root"
        )
    cache.parent.mkdir(parents=True, exist_ok=True)
    return stage_candidate(spec, cache)
