"""One frozen candidate/two supplied captions, in a disposable offline process."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import time
import traceback
from pathlib import Path
from typing import Any

from app.ml.inference.category_console.adapters import CandidateAdapter
from app.ml.inference.category_console.catalog import Catalog
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    atomic_json,
)
from app.ml.training.category_classification.config import file_hash

from .config import CAPTIONS


class StagedCatalog:
    """Runtime-only path binding; the frozen register/source manifests are never edited."""

    def __init__(self, spec: dict[str, Any]):
        self.spec = spec

    def candidate(self, key: str) -> dict[str, Any]:
        if key != self.spec["candidate_id"]:
            raise ValueError("Worker candidate is not explicitly staged")
        return self.spec["candidate"]

    def paths(self, key: str) -> dict[str, Path]:
        self.candidate(key)
        return {k: Path(v) for k, v in self.spec["paths"].items()}

    def verify(self, key: str) -> None:
        self.candidate(key)
        for raw, sha in self.spec["staged_hashes"].items():
            if file_hash(Path(raw)) != sha:
                raise ValueError("Staged file changed after source verification")
        derivation = self.spec.get("runtime_bundle_derivation")
        if (
            derivation
            and file_hash(Path(self.spec["paths"]["bundle"])) != derivation["runtime_bundle_sha256"]
        ):
            raise ValueError("Runtime path-mapping bundle changed")


def _check_model_keys(adapter: CandidateAdapter, spec: dict[str, Any]) -> list[dict]:
    expected = set(spec.get("weight_keys", []))
    if not expected:
        return []
    if adapter.model is not None:
        model = adapter.model
    elif adapter.encoder is not None:
        model = adapter.encoder.model
        # SentenceTransformer exposes the original backbone inside its first module.
        if hasattr(model, "__getitem__") and hasattr(model[0], "auto_model"):
            model = model[0].auto_model
    else:
        return []
    actual = set(model.state_dict())
    compatibility = []
    buffer_key = "embeddings.position_ids"
    if (
        spec["candidate_id"] == "method02_selected"
        and expected - actual == {buffer_key}
        and not actual - expected
    ):
        compatibility = [_verify_position_buffer(model, spec, buffer_key)]
        expected = expected - {buffer_key}
    if actual != expected:
        raise ValueError(
            "Missing/unexpected model keys; refuse newly initialised or substituted components: "
            + json.dumps(
                {"missing": sorted(actual - expected), "unexpected": sorted(expected - actual)}
            )
        )

    return compatibility


def _verify_position_buffer(model, spec: dict, key: str) -> dict:
    """Allow one historical non-persistent buffer only after exact value verification."""
    import torch
    from safetensors import safe_open

    buffers = dict(model.named_buffers())
    if key not in buffers or key in dict(model.named_parameters()):
        raise ValueError("Position-ID exception requires a registered non-parameter buffer")
    live = buffers[key].detach().cpu()
    if key in model.state_dict():
        raise ValueError("Position-ID exception requires a non-persistent buffer")
    matches = []
    for raw in spec["staged_hashes"]:
        if not raw.endswith(".safetensors"):
            continue
        with safe_open(raw, framework="pt", device="cpu") as saved:
            if key not in saved.keys():
                continue
            tensor = saved.get_tensor(key)
            if (
                tensor.dtype != live.dtype
                or tensor.shape != live.shape
                or not torch.equal(tensor, live)
            ):
                raise ValueError("Saved position-ID buffer differs from regenerated buffer")
            matches.append(raw)
    if len(matches) != 1:
        raise ValueError("Position-ID buffer requires exactly one verified staged tensor")
    return {
        "key": key,
        "reason": "Non-persistent position-index buffer; saved and regenerated tensors exactly equal",
        "source": matches[0],
        "shape": list(live.shape),
        "dtype": str(live.dtype),
        "values_verified": True,
    }


def execute(
    spec: dict[str, Any], batch_size: int, *, adapter_factory=CandidateAdapter
) -> dict[str, Any]:
    key = spec["candidate_id"]
    adapter = None
    result = {
        "candidate_id": key,
        "run_id": spec["candidate"]["run_id"],
        "device": spec["device"],
        "dtype": "float32",
        "batch_size": batch_size,
        "load_verified": False,
        "english_inference_completed": None,
        "hindi_inference_completed": None,
        "status": "execution_failed",
        "failure_reason": None,
        "predictions": [],
    }
    try:
        for package, expected in [
            ("scikit-learn", spec.get("expected_sklearn")),
            ("joblib", spec.get("expected_joblib")),
        ]:
            if expected and importlib.metadata.version(package) != expected:
                raise ValueError("Classifier dependency version mismatch: " + package)
        started = time.perf_counter()
        # Runtime preflight already applied candidate-size-based Colab resource checks.
        adapter = adapter_factory(
            StagedCatalog(spec), key, spec["device"], minimum_available_ram_bytes=None
        )
        if adapter.device != spec["device"]:
            raise ValueError("Loaded device differs from explicit request; no silent fallback")
        result["model_key_compatibility"] = _check_model_keys(adapter, spec)
        result.update(
            load_verified=True, load_seconds=time.perf_counter() - started, device=adapter.device
        )
        catalog = Catalog.__new__(Catalog)
        catalog.scenarios = {
            key: {**value["definition"], "definition_sha256": value["sha256"]}
            for key, value in spec["scenario_definitions"].items()
        }
        predictions = result["predictions"]
        seconds = 0.0
        for start in range(0, len(CAPTIONS), batch_size):
            inputs = CAPTIONS[start : start + batch_size]
            adapter.synchronize()
            tick = time.perf_counter()
            rows = adapter.predict(inputs)
            adapter.synchronize()
            elapsed = time.perf_counter() - tick
            seconds += elapsed
            if len(rows) != len(inputs):
                raise ValueError("Prediction count/order contract violated")
            for offset, row in enumerate(rows):
                original = row["original_predicted_category"]
                if original not in spec["candidate"]["trained_class_order"]:
                    raise ValueError("Unknown original predicted label")
                score = row.get("native_score")
                if score is not None and not math.isfinite(float(score)):
                    raise ValueError("Nonfinite native score")
                mapped = {
                    scenario: catalog.map_prediction(original, scenario)
                    for scenario in ["original_23", "reduced_12"]
                }
                predictions.append(
                    {
                        "candidate_id": key,
                        "run_id": spec["candidate"]["run_id"],
                        "row_id": start + offset,
                        "caption": inputs[offset],
                        **row,
                        "original_23": mapped["original_23"]["mapped_category"],
                        "reduced_12": mapped["reduced_12"]["mapped_category"],
                        "reduced_12_status": mapped["reduced_12"]["mapping_status"],
                        "reduced_12_display": mapped["reduced_12"]["mapping_message"],
                        "scenario_versions": {k: v["mapping_version"] for k, v in mapped.items()},
                        "scenario_hashes": {k: v["scenario_sha256"] for k, v in mapped.items()},
                        "batch_seconds": elapsed,
                        "score_scope": "native score for original predicted label only; uncalibrated",
                    }
                )
                result[
                    "english_inference_completed"
                    if start + offset == 0
                    else "hindi_inference_completed"
                ] = True
        if [r["caption"] for r in predictions] != CAPTIONS:
            raise ValueError("Caption identity/order changed")
        result.update(
            status="inference_completed",
            english_inference_completed=True,
            hindi_inference_completed=True,
            predictions=predictions,
            inference_seconds=seconds,
            timing_scope="two supplied captions; loaded model; features/tokenization/encoder/predict and native score, accelerator synchronized; not a general throughput benchmark",
            runtime_versions={
                name: importlib.metadata.version(name)
                for name in ["numpy", "scikit-learn", "joblib", "torch", "transformers"]
            },
        )
    except Exception as error:
        result.update(
            failure_reason=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()
        )
    finally:
        if adapter is not None:
            adapter.unload()
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=1, choices=[1, 2])
    args = parser.parse_args()
    result = execute(json.loads(args.spec.read_text()), args.batch_size)
    atomic_json(args.output, result)


if __name__ == "__main__":
    main()
