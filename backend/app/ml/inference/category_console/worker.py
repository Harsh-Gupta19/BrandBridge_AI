"""One candidate per isolated process; completed batches survive cancellation/failure."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import time
from pathlib import Path

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    atomic_json,
)

from .adapters import CandidateAdapter
from .catalog import Catalog


def execute(directory: Path, key: str, position: int, device: str, batch_size: int) -> None:
    catalog = Catalog()
    candidate = catalog.candidate(key)
    rows = json.loads((directory / "inputs.json").read_text())
    output = directory / f"candidate_{position:02d}.jsonl"
    state_path = directory / f"worker_{position:02d}.json"
    started = time.perf_counter()
    adapter = None
    loading_seconds = None
    predicted = {}
    batch_error = None
    had_success = False
    base = {"candidate_id": key, "run_id": candidate["run_id"], "candidate_position": position}
    if (directory / "cancel").exists():
        atomic_json(state_path, {**base, "status": "cancelled", "load_verified": False})
        return
    if not any(row["caption"].strip() for row in rows):
        with output.open("a", encoding="utf-8") as stream:
            for row in rows:
                stream.write(
                    json.dumps(
                        {
                            **base,
                            "session_id": directory.name,
                            "row_id": row["row_id"],
                            "row_position": row["position"],
                            "user_id": row["user_id"],
                            "original_caption": row["caption"],
                            "caption_sha256": row["caption_sha256"],
                            "status": "skipped",
                            "error": "Blank caption",
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        atomic_json(
            state_path,
            {
                **base,
                "status": "complete",
                "load_verified": False,
                "real_inference_verified": False,
            },
        )
        return
    try:
        atomic_json(state_path, {**base, "status": "loading"})
        adapter = CandidateAdapter(catalog, key, device)
        loading_seconds = time.perf_counter() - started
        atomic_json(
            state_path,
            {
                **base,
                "status": "running",
                "load_verified": True,
                "actual_device": adapter.device,
                "loading_seconds": loading_seconds,
            },
        )
        with output.open("a", encoding="utf-8") as stream:
            for start in range(0, len(rows), batch_size):
                if (directory / "cancel").exists():
                    break
                chunk = rows[start : start + batch_size]
                valid = [r for r in chunk if r["caption"].strip()]
                predicted = {}
                batch_error = None
                adapter.synchronize()
                tick = time.perf_counter()
                try:
                    values = adapter.predict([r["caption"] for r in valid]) if valid else []
                    if len(values) != len(valid):
                        raise ValueError("Adapter returned an unaligned result count")
                    predicted = dict(zip([r["row_id"] for r in valid], values, strict=True))
                    had_success = had_success or bool(predicted)
                except Exception as error:
                    batch_error = f"{type(error).__name__}: {error}"
                adapter.synchronize()
                seconds = time.perf_counter() - tick
                for row in chunk:
                    result = {
                        **base,
                        "session_id": directory.name,
                        "request_id": directory.name,
                        "row_id": row["row_id"],
                        "row_position": row["position"],
                        "user_id": row["user_id"],
                        "original_caption": row["caption"],
                        "caption_sha256": row["caption_sha256"],
                        "status": "skipped"
                        if not row["caption"].strip()
                        else "error"
                        if batch_error
                        else "success",
                        "error": "Blank caption" if not row["caption"].strip() else batch_error,
                        "loading_seconds": loading_seconds,
                        "batch_prediction_seconds": seconds,
                        "timing_scope": "loaded candidate: tokenization/features/encoder/native predict and score; accelerator synchronized; batch total, not per-row latency",
                        "batch_id": start // batch_size,
                        "batch_rows": len(valid),
                        "actual_device": adapter.device,
                        **predicted.get(row["row_id"], {}),
                    }
                    stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n")
                    stream.flush()
                atomic_json(
                    state_path,
                    {
                        **base,
                        "status": "running",
                        "completed_rows": min(start + batch_size, len(rows)),
                        "load_verified": True,
                        "real_inference_verified": had_success,
                        "actual_device": adapter.device,
                        "loading_seconds": loading_seconds,
                    },
                )
                if batch_error:
                    for row in rows[start + batch_size :]:
                        stream.write(
                            json.dumps(
                                {
                                    **base,
                                    "session_id": directory.name,
                                    "row_id": row["row_id"],
                                    "row_position": row["position"],
                                    "user_id": row["user_id"],
                                    "original_caption": row["caption"],
                                    "caption_sha256": row["caption_sha256"],
                                    "status": "skipped" if not row["caption"].strip() else "error",
                                    "error": "Blank caption"
                                    if not row["caption"].strip()
                                    else "Not run after candidate failure: " + batch_error,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                    stream.flush()
                    break
        atomic_json(
            state_path,
            {
                **base,
                "status": "cancelled"
                if (directory / "cancel").exists()
                else "error"
                if batch_error
                else "complete",
                "error": batch_error,
                "load_verified": True,
                "real_inference_verified": had_success,
                "actual_device": adapter.device,
                "loading_seconds": loading_seconds,
                "worker_total_seconds": time.perf_counter() - started,
                "runtime_versions": {
                    n: importlib.metadata.version(n)
                    for n in (
                        ["numpy", "scikit-learn", "joblib"]
                        + (
                            ["torch", "transformers"]
                            if "_01_" not in candidate.get("method_id", "_01_")
                            else []
                        )
                    )
                },
            },
        )
    except Exception as error:
        atomic_json(
            state_path,
            {
                **base,
                "status": "error",
                "error": f"{type(error).__name__}: {error}",
                "load_verified": adapter is not None,
                "loading_seconds": loading_seconds,
            },
        )
        with output.open("a", encoding="utf-8") as stream:
            for row in rows:
                stream.write(
                    json.dumps(
                        {
                            **base,
                            "session_id": directory.name,
                            "row_id": row["row_id"],
                            "row_position": row["position"],
                            "user_id": row["user_id"],
                            "original_caption": row["caption"],
                            "caption_sha256": row["caption_sha256"],
                            "status": "skipped" if not row["caption"].strip() else "error",
                            "error": "Blank caption" if not row["caption"].strip() else str(error),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    finally:
        if adapter is not None:
            adapter.unload()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--position", type=int, required=True)
    parser.add_argument("--device", choices=["auto", "cpu", "mps"], required=True)
    parser.add_argument("--batch-size", type=int, default=1)
    args = parser.parse_args()
    execute(args.session, args.candidate, args.position, args.device, args.batch_size)


if __name__ == "__main__":
    main()
