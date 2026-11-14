"""Frozen-register resolution without loading any model or reading cloud placeholders."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from app.ml.evaluation.category_frozen_comparison import (
    REGISTRY,
    TAXONOMIES,
    read_json,
    scenario_ids,
    validate_scenario,
)
from app.ml.training.category_classification.config import REPO, file_hash, local_path


def resident(path: Path) -> bool:
    """Conservatively reject large sparse/dataless files before opening their bytes."""
    if not path.is_file():
        return False
    stat = path.stat()
    return not (stat.st_size > 1024 * 1024 and getattr(stat, "st_blocks", 1) == 0)


class Catalog:
    def __init__(self, register_path: Path = REPO / REGISTRY):
        self.path = register_path
        self.register = read_json(register_path)
        self.candidates = {c["candidate_id"]: c for c in self.register["candidates"]}
        self.scenarios = {}
        for name in scenario_ids():
            path = REPO / TAXONOMIES / f"{name}_v1.json"
            data = read_json(path)
            validate_scenario(data, data["original_labels"])
            self.scenarios[name] = {**data, "definition_sha256": file_hash(path)}

    def candidate(self, key: str) -> dict[str, Any]:
        if key not in self.candidates:
            raise ValueError("Select an allowlisted registered candidate")
        return self.candidates[key]

    def paths(self, key: str) -> dict[str, Path]:
        return {k: local_path(v) for k, v in self.candidate(key)["paths"].items()}

    def availability(self, key: str) -> dict[str, Any]:
        candidate = self.candidate(key)
        paths = self.paths(key)
        method = candidate["method_id"]
        required = ["model"]
        dependencies = ["numpy", "sklearn", "joblib"]
        reason = None
        if "_02_" in method:
            required += ["bundle", "label_map", "encoder_weights", "tokenizer"]
            dependencies += ["torch", "transformers", "sentence_transformers"]
        elif "_03_" in method:
            required += ["bundle", "model_config", "tokenizer"]
            dependencies += ["torch", "transformers"]
        elif "_04_" in method:
            required += ["bundle", "label_map"]
            dependencies += ["torch", "transformers"]
            if "bundle" in paths and paths["bundle"].is_file():
                bundle = read_json(paths["bundle"])
                checkpoint = Path(bundle["encoder_path"])
                paths["adapted_weights"] = checkpoint / "model.safetensors"
                paths["adapted_tokenizer"] = checkpoint / "tokenizer.json"
                required += ["adapted_weights", "adapted_tokenizer"]
        missing = [name for name in required if name not in paths or not paths[name].is_file()]
        placeholders = [
            name
            for name in required
            if name in paths and paths[name].is_file() and not resident(paths[name])
        ]
        absent_dependencies = [
            name for name in dependencies if importlib.util.find_spec(name) is None
        ]
        if missing:
            reason = "Missing registered inference artifacts: " + ", ".join(missing)
        elif placeholders:
            reason = (
                "Cloud/sparse placeholders are not locally resident: "
                + ", ".join(placeholders)
                + ". No automatic download is permitted."
            )
        elif absent_dependencies:
            reason = "Missing optional dependencies: " + ", ".join(absent_dependencies)
        return {
            "candidate_id": key,
            "method_id": method,
            "run_id": candidate["run_id"],
            "description": candidate["explanation"],
            "role": candidate["role"],
            "report_available": paths.get("metrics", Path("/nonexistent")).is_file(),
            "artifacts_available": not missing and not placeholders,
            "runtime_readiness": "available_not_load_verified" if reason is None else "unavailable",
            "reason": reason,
            "load_verified": False,
            "real_inference_verified": False,
            "artifact_references": candidate.get("expected_artifact_sha256", {}),
        }

    def verify(self, key: str) -> None:
        availability = self.availability(key)
        if availability["reason"]:
            raise ValueError(availability["reason"])
        c = self.candidate(key)
        for purpose in [
            "model",
            "bundle",
            "label_map",
            "model_config",
            "encoder_weights",
            "tokenizer",
        ]:
            raw = c["paths"].get(purpose)
            expected = c.get("expected_artifact_sha256", {}).get(purpose, {}).get("sha256")
            if raw and expected and file_hash(local_path(raw)) != expected:
                raise ValueError("Registered inference artifact checksum mismatch: " + purpose)

    def map_prediction(self, original: str, scenario_id: str) -> dict[str, Any]:
        if scenario_id not in self.scenarios:
            raise ValueError("Unknown taxonomy scenario")
        scenario = self.scenarios[scenario_id]
        if original not in scenario["mapping"]:
            raise ValueError("Prediction is outside the registered original label vocabulary")
        mapped = scenario["mapping"][original]
        return {
            "scenario_id": scenario_id,
            "mapping_version": scenario["definition_version"],
            "scenario_sha256": scenario["definition_sha256"],
            "mapped_category": mapped,
            "mapping_status": "outside_reduced_taxonomy" if mapped is None else "mapped",
            "mapping_message": f"Outside reduced taxonomy — original prediction: {original}"
            if mapped is None
            else scenario["display_names"][mapped],
        }
