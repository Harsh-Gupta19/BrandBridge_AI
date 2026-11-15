"""Single-candidate process; each chunk waits for the parent's durable-save ACK."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import sys
import time
import traceback
from pathlib import Path

from app.ml.inference.category_console.adapters import CandidateAdapter
from app.ml.inference.colab_readiness.worker import StagedCatalog, _check_model_keys

from .persistence import json_verified, read_json


def predict_candidate(
    spec, rows, batch_size, chunk_size, persist, *, adapter_factory=CandidateAdapter
):
    adapter = None
    started = time.perf_counter()
    metrics = {
        "completed": 0,
        "load_seconds": None,
        "inference_seconds": 0.0,
        "persistence_seconds": 0.0,
        "device": spec["device"],
        "dtype": spec["dtype"],
        "batch_size": batch_size,
        "status": "failed",
        "timing_scope": "loaded-model tokenization/features/encoder/classifier/native score; synchronized; not a benchmark",
    }
    try:
        for package, expected in [
            ("scikit-learn", spec.get("expected_sklearn")),
            ("joblib", spec.get("expected_joblib")),
        ]:
            if expected and importlib.metadata.version(package) != expected:
                raise ValueError("Classifier dependency version mismatch: " + package)
        if spec["device"] == "cuda":
            import torch

            torch.cuda.reset_peak_memory_stats()
        adapter = adapter_factory(
            StagedCatalog(spec),
            spec["candidate_id"],
            spec["device"],
            minimum_available_ram_bytes=None,
            inference_batch_size=batch_size,
        )
        if adapter.device != spec["device"]:
            raise ValueError("Explicit device request was not honoured")
        metrics["model_key_compatibility"] = _check_model_keys(adapter, spec)
        metrics["load_seconds"] = time.perf_counter() - started
        for offset in range(0, len(rows), chunk_size):
            selected = rows[offset : offset + chunk_size]
            predictions = []
            for start in range(0, len(selected), batch_size):
                batch = selected[start : start + batch_size]
                adapter.synchronize()
                tick = time.perf_counter()
                result = adapter.predict([r["caption"] for r in batch])
                adapter.synchronize()
                metrics["inference_seconds"] += time.perf_counter() - tick
                if len(result) != len(batch):
                    raise ValueError("Prediction count differs from input")
                for row, pred in zip(batch, result, strict=True):
                    if (
                        pred["original_predicted_category"]
                        not in spec["candidate"]["trained_class_order"]
                    ):
                        raise ValueError("Unknown original label")
                    score = pred.get("native_score")
                    if score is not None and not math.isfinite(float(score)):
                        raise ValueError("Nonfinite native score")
                    predictions.append(
                        {
                            **row,
                            **pred,
                            "candidate_id": spec["candidate_id"],
                            "candidate_run_id": spec["candidate"]["run_id"],
                            "execution_status": "success",
                            "error_reference": None,
                            "device": spec["device"],
                            "dtype": spec["dtype"],
                        }
                    )
            metrics["persistence_seconds"] += persist(predictions)
            metrics["completed"] += len(selected)
        metrics["status"] = "complete"
    except BaseException as error:
        if isinstance(error, (SystemExit, GeneratorExit)):
            raise
        metrics.update(
            status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
            error=f"{type(error).__name__}: {error}",
            traceback=traceback.format_exc(),
        )
        if isinstance(error, KeyboardInterrupt):
            metrics["cancelled"] = True
    finally:
        if adapter is not None:
            adapter.unload()
        metrics["elapsed_seconds"] = time.perf_counter() - started
        if sys.platform.startswith("linux"):
            import resource

            metrics["peak_process_rss_bytes"] = (
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
            )
        if spec["device"] == "cuda":
            import torch

            if torch.cuda.is_available():
                metrics["peak_cuda_allocated_bytes"] = torch.cuda.max_memory_allocated()
        metrics["memory_scope"] = (
            "Process peak RSS including imports/model; CUDA allocator peak includes Torch allocations only"
        )
    return metrics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    job = read_json(args.job)
    work = args.job.parent

    def persist(rows):
        import uuid

        path = work / ("pending_predictions_" + uuid.uuid4().hex + ".json")
        json_verified(path, rows)
        print("BB_CHUNK " + json.dumps({"path": str(path), "count": len(rows)}), flush=True)
        ack = sys.stdin.readline().strip()
        if ack != "SAVED":
            raise OSError(
                "Parent did not verify durable Drive chunk; local recovery file: " + str(path)
            )
        return 0.0  # Parent records measured durable-persistence duration separately.

    result = predict_candidate(
        job["spec"], job["rows"], job["batch_size"], job["chunk_size"], persist
    )
    json_verified(work / "worker_result.json", result)
    print("BB_DONE", flush=True)


if __name__ == "__main__":
    main()
