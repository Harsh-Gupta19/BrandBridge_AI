"""Resolve exact frozen candidates; audit source metadata before any staging/load."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ml.evaluation.category_frozen_comparison import read_json, validate_scenario
from app.ml.training.category_classification.config import file_hash

from .artifacts import Source, inspect_file, inventory, resolve, weight_header, weight_sources
from .config import ReadinessConfig


def _expected(candidate: dict, role: str) -> str | None:
    return candidate.get("expected_artifact_sha256", {}).get(role, {}).get("sha256")


def _checksum_tail(checks: dict[str, str], source: Source) -> str | None:
    # Saved archive keys are original repository-relative paths; never compare basenames alone.
    candidates = []
    for name, value in checks.items():
        for marker in ["snapshots/", "selected/", "checkpoints/"]:
            if marker in source.name and name.endswith(source.name[source.name.index(marker) :]):
                candidates.append(value)
    unique = set(candidates)
    if len(unique) > 1:
        raise ValueError("Conflicting preservation checksum evidence")
    return next(iter(unique)) if unique else None


def audit_candidate(
    config: ReadinessConfig,
    candidate: dict[str, Any],
    index: list[Source],
    dataset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    key = candidate["candidate_id"]
    method = candidate["method_id"]
    override = config.artifact_paths.get(key, {})
    root = Path(config.artifact_root).resolve()
    sources = {}
    records = {}
    checks = {}
    roles = ["model", "config", "manifest"]
    if "_01_" not in method:
        roles += ["bundle"]
    if "_02_" in method:
        roles += ["label_map", "encoder_weights", "tokenizer"]
    if "_03_" in method:
        roles += ["model_config", "tokenizer", "selected_checkpoint"]
    if "_04_" in method:
        roles += ["label_map"]
    for role in roles:
        if role not in candidate["paths"]:
            raise ValueError("Required register path missing: " + role)
        sources[role] = resolve(
            index, candidate["paths"][role], candidate["run_id"], override.get(role), root
        )
        records[role] = inspect_file(sources[role], _expected(candidate, role))
    manifest = sources["manifest"].json()
    configuration = sources["config"].json()
    if configuration.get("method_id", method) != method:
        raise ValueError("Resolved config method differs from candidate")
    if manifest.get("method_id") != method or manifest.get("status") != "complete":
        raise ValueError("Wrong/incomplete preserved candidate manifest")
    if manifest.get("run_id") not in [None, candidate["run_id"]]:
        raise ValueError("Conflicting original run identifier")
    if dataset:
        if (
            manifest.get("dataset_hash") != dataset["raw_dataset_sha256"]
            or manifest.get("split_hash") != dataset["raw_split_sha256"]
        ):
            raise ValueError("Candidate dataset/split identity mismatch")
    expected_settings = candidate.get("hyperparameters")
    if "_04_" in method and manifest.get("selected_settings") != expected_settings:
        raise ValueError("Selected classifier settings differ from register")
    labels = candidate["trained_class_order"]
    if labels is None:
        raise ValueError("Trained label order unavailable; do not infer alphabetically")
    if manifest.get("labels", labels) != labels:
        raise ValueError("Manifest class order differs")
    bundle = sources["bundle"].json() if "bundle" in sources else None
    if bundle:
        if bundle.get("method_id") != method:
            raise ValueError("Bundle method identity differs")
        if "labels" in bundle and bundle["labels"] != labels:
            raise ValueError("Bundle labels differ from register")
    if "label_map" in sources:
        if sources["label_map"].json() != labels:
            raise ValueError("Saved classifier label map differs")
    # Optional original checksum list strengthens exact pretrained snapshot file linkage.
    matches = [s for s in index if Path(s.name).name == "CHECKSUMS.sha256"]
    if "_02_" in method and matches:
        if len(matches) != 1:
            raise ValueError("Multiple checksum lists; provide an unambiguous method archive")
        inspect_file(matches[0], _expected(candidate, "preservation_checksums"))
        with matches[0].open() as stream:
            lines = stream.read().decode().splitlines()
        checks = {name: sha for sha, name in (line.split("  ", 1) for line in lines)}
    if "_02_" in method:
        snapshot = sources["encoder_weights"]
        required = [
            "config.json",
            "modules.json",
            "1_Pooling/config.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
        ]
        optional = [
            "sentence_bert_config.json",
            "config_sentence_transformers.json",
            "sentencepiece.bpe.model",
        ]
        for name in required + optional:
            s = snapshot.sibling(name)
            try:
                _ = s.size
            except (FileNotFoundError, KeyError):
                if name in required:
                    raise ValueError("Missing E5 recipe asset: " + name) from None
                continue
            role = "snapshot/" + name
            sources[role] = s
            records[role] = inspect_file(s, _checksum_tail(checks, s))
        pool = sources["snapshot/1_Pooling/config.json"].json()
        if not pool.get("pooling_mode_mean_tokens") or any(
            v
            for k, v in pool.items()
            if k.startswith("pooling_mode_") and k != "pooling_mode_mean_tokens"
        ):
            raise ValueError("Unexpected E5 pooling recipe")
        if bundle["encoder_config"]["revision"] != bundle["encoder_identity"]["tokenizer_revision"]:
            raise ValueError("Encoder/tokenizer revision mismatch")
    if "_03_" in method:
        for name, expected in bundle["files"].items():
            s = sources["model_config"].sibling(name)
            role = "checkpoint/" + name
            sources[role] = s
            records[role] = inspect_file(s, expected)
        selected = sources["selected_checkpoint"].json()
        if selected["path"] != bundle["checkpoint"]:
            raise ValueError("Selected checkpoint and inference bundle disagree")
        model_config = sources["model_config"].json()
        if [model_config["id2label"][str(i)] for i in range(len(labels))] != labels:
            raise ValueError("Actual trained head label-index order differs")
    if "_04_" in method:
        # Resolve the EXACT paired encoder path recorded by this classifier, not a new/latest encoder.
        encoder_path = bundle["encoder_path"]
        for name, expected in bundle["encoder_files"].items():
            role = "adapted/" + name
            s = resolve(
                index,
                str(Path(encoder_path) / name),
                Path(encoder_path).parts[-3],
                override.get(role),
                root,
            )
            sources[role] = s
            records[role] = inspect_file(s, expected)
        if (
            not {"adapted/model.safetensors", "adapted/model.safetensors.index.json"}
            & sources.keys()
        ):
            raise ValueError(
                "No paired adapted weights; cache/pretrained encoder cannot substitute"
            )
    # Indexed layouts must name every shard; verify their original preservation evidence.
    for primary in ["model", "encoder_weights"]:
        if primary not in sources or not sources[primary].name.endswith(
            "model.safetensors.index.json"
        ):
            continue
        shards = weight_sources(sources[primary].sibling("config.json"))
        for shard in shards:
            name = Path(shard.name).name
            expected = (bundle or {}).get("files", {}).get(name) or _checksum_tail(checks, shard)
            if expected is None:
                raise ValueError("No independent preservation checksum for shard " + name)
            role = ("snapshot/" if primary == "encoder_weights" else "checkpoint/") + name
            sources[role] = shard
            records[role] = inspect_file(shard, expected)
    if "adapted/model.safetensors.index.json" in sources:
        for shard in weight_sources(
            sources["adapted/model.safetensors.index.json"].sibling("config.json")
        ):
            if "adapted/" + Path(shard.name).name not in sources:
                raise ValueError("Adapted shard is absent from the paired bundle evidence")
    weights = [
        r
        for role, r in sources.items()
        if role in {"model", "encoder_weights"} and r.name.endswith(".safetensors")
    ]
    weights += [
        r
        for role, r in sources.items()
        if role.startswith(("checkpoint/", "adapted/", "snapshot/"))
        and r.name.endswith(".safetensors")
    ]
    headers = {s.display: weight_header(s) for s in set(weights)}
    if "_03_" in method:
        keys = {key for header in headers.values() for key in header if key != "__metadata__"}
        if not {"classifier.dense.weight", "classifier.out_proj.weight"} <= keys:
            raise ValueError("Classification-head weights missing")
        head = next(
            h["classifier.out_proj.weight"]
            for h in headers.values()
            if "classifier.out_proj.weight" in h
        )
        if head["shape"][0] != len(labels):
            raise ValueError("Classification head does not match saved label count")
    identity_verified = all(
        records[role]["identity_evidence"] == "preservation_hash_verified" for role in roles
    )
    if "_02_" in method:
        identity_verified = identity_verified and all(
            records[k]["identity_evidence"] == "preservation_hash_verified"
            for k in records
            if k.startswith("snapshot/")
        )
    if not identity_verified:
        raise ValueError(
            "Required artifact identity not independently verified; supply original preservation evidence"
        )
    dependencies = manifest.get("dependencies", {})
    return {
        "candidate_id": key,
        "candidate": candidate,
        "registered": True,
        "artifacts_resolved": True,
        "artifact_identity_verified": identity_verified,
        "required_files_complete": True,
        "sources": {
            k: {**records[k], "member": v.member, "path": str(v.path)} for k, v in sources.items()
        },
        "weight_keys": sorted(
            {key for h in headers.values() for key in h if key != "__metadata__"}
        ),
        "weight_bytes": sum(s.size for s in set(weights)),
        "expected_sklearn": dependencies.get("scikit-learn") if "_03_" not in method else None,
        "expected_joblib": dependencies.get("joblib") if "_03_" not in method else None,
        "dtype": "float32",
        "device": "cpu" if "_01_" in method else config.device,
        "staging_verified": None,
        "load_verified": None,
        "english_inference_completed": None,
        "hindi_inference_completed": None,
        "failure_reason": None,
        "status": "audited",
    }


def audit_all(config: ReadinessConfig) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    root = Path(config.artifact_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(
            "Drive artifact root is not accessible; verify the mount/account and configure ARTIFACT_ROOT"
        )
    register = read_json(Path(config.register_path))
    candidates = {c["candidate_id"]: c for c in register["candidates"]}
    scenarios = {}
    for key, raw in config.scenario_paths.items():
        definition = read_json(Path(raw))
        validate_scenario(definition, definition["original_labels"])
        if key != definition["scenario_id"]:
            raise ValueError("Scenario path/ID mismatch")
        scenarios[key] = {"definition": definition, "sha256": file_hash(Path(raw))}
    indexes = {}
    results = []
    for key in config.candidate_ids:
        if key not in candidates:
            raise ValueError("Unknown registered candidate: " + key)
        c = candidates[key]
        number = c["method_id"].split("_method_")[1][:2]
        try:
            method_root = (root / config.method_locations[number]).resolve()
            if not method_root.is_relative_to(root):
                raise ValueError("Method folder escapes artifact root")
            if number not in indexes:
                indexes[number] = (
                    inventory(
                        method_root, max_depth=config.max_depth, max_entries=config.max_entries
                    )
                    if config.search_enabled
                    else []
                )
            result = audit_candidate(config, c, indexes[number], register["dataset"])
            result["scenario_definitions"] = scenarios
            results.append(result)
        except Exception as error:
            results.append(
                {
                    "candidate_id": key,
                    "registered": True,
                    "artifacts_resolved": False,
                    "artifact_identity_verified": None,
                    "required_files_complete": None,
                    "staging_verified": None,
                    "load_verified": None,
                    "english_inference_completed": None,
                    "hindi_inference_completed": None,
                    "status": "audit_failed",
                    "failure_reason": f"{type(error).__name__}: {error}",
                }
            )
    return results, {
        "register_sha256": file_hash(Path(config.register_path)),
        "register_version": register["register_version"],
        "scenarios": scenarios,
        "inventory_counts": {k: len(v) for k, v in indexes.items()},
    }
