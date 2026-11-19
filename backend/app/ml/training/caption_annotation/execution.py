"""One verified checkpoint for completion, exports, review and next allocation."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from time import perf_counter

from . import reporting
from . import workspace as store
from .contracts import caption_hash


def finish_checkpoint(
    root: Path,
    batch_id: str,
    annotations_path: Path,
    quality_review_path: Path,
    *,
    next_size: int = 500,
    seed: int = 42,
) -> dict:
    """Run durable stages with one source verification and a bounded I/O cache.

    Inputs are validated before completion and sealed separately from mutable AI
    working files. A later-stage failure preserves earlier committed artifacts;
    retrying the same batch is safe. Existing active allocations retain their
    original size/seed, including the final 200-row allocation before size 500.
    """
    if type(next_size) is not int or not 1 <= next_size <= 500 or type(seed) is not int:
        raise ValueError("Choose a next batch size between 1 and 500 and an integer seed")
    if not batch_id or Path(batch_id).name != batch_id or batch_id.startswith("."):
        raise ValueError("Choose a batch ID from this workspace")
    root = store._root(root)
    timings: dict[str, float] = {}
    last_finished = "none"
    current_stage = "preflight"
    checkpoint_dir = root / "progress" / store._unique("checkpoint")
    started = perf_counter()

    def run(stage: str, action: Callable):
        nonlocal last_finished, current_stage
        current_stage = stage
        before = perf_counter()
        result = action()
        timings[stage] = perf_counter() - before
        last_finished = stage
        return result

    with store.verified_session(root) as session:
        try:
            records, snapshot = store._snapshot(root)
            batches = store._batches(root, records, snapshot)
            batch = next(
                (item for item in batches if item["manifest"]["batch_id"] == batch_id), None
            )
            if batch is None:
                raise ValueError("Batch ID is not allocated in this workspace")
            labels = store._load_annotations(Path(annotations_path), records, batch["manifest"])
            quality = reporting._quality_review(
                Path(quality_review_path), {**batch, "annotations": labels}
            )
            # Seal the exact preflight payloads so a mutable working file cannot
            # change labels or QC between validation and later durable stages.
            labels_raw = store._jsonl(labels)
            quality_raw = store._json(quality)
            labels_sha = caption_hash(labels_raw)
            quality_sha = caption_hash(quality_raw)
            sealed_labels = checkpoint_dir / "validated_annotations.jsonl"
            sealed_quality = checkpoint_dir / "ai_consistency_review.json"
            store._new_file(sealed_labels, labels_raw)
            store._new_file(sealed_quality, quality_raw)
            store._new_file(
                checkpoint_dir / "preflight.json",
                store._json(
                    {
                        "batch_id": batch_id,
                        "created_at": store._now(),
                        "snapshot_sha256": snapshot["records_sha256"],
                        "input_sha256": batch["manifest"]["input_sha256"],
                        "guide_hashes": batch["manifest"]["guide_hashes"],
                        "annotations_sha256": labels_sha,
                        "quality_review_sha256": quality_sha,
                        "requested_next_size": next_size,
                        "seed": seed,
                    }
                ),
            )
            last_finished = "preflight"
            timings["preflight"] = perf_counter() - started
            completion = run(
                "complete", lambda: store.complete_batch(root, batch_id, sealed_labels)
            )
            if completion["annotations_sha256"] != labels_sha:
                raise ValueError("Committed labels differ from the sealed preflight labels")
            combined = run("refresh", lambda: store.merge(root, rolling=True))
            review = run(
                "publish", lambda: reporting.publish_review(root, batch_id, sealed_quality)
            )
            if review["files"]["ai_consistency_review.json"] != quality_sha:
                raise ValueError("Published QC differs from the sealed preflight review")

            def allocate_next():
                if combined["remaining"] == 0:
                    return None
                current = store._batches(root, records, snapshot)
                active = next((item for item in current if item["completion"] is None), None)
                if active:
                    manifest = active["manifest"]
                    return store.prepare_batch(
                        root,
                        size=manifest["requested_size"],
                        calibration=manifest["calibration"],
                        seed=manifest["seed"],
                    )
                return store.prepare_batch(root, size=next_size, seed=seed)

            next_batch = run("prepare", allocate_next)
            progress = run("status", lambda: store.status(root))
            timings["total"] = perf_counter() - started
            result = {
                "completion": completion,
                "combined": combined,
                "review": review,
                "next_batch": next_batch,
                "progress": progress,
                "requested_next_size": next_size,
                "io_statistics": dict(session.statistics),
                "timings": timings,
                "checkpoint_directory": str(checkpoint_dir),
            }
            store._new_file(checkpoint_dir / "result.json", store._json(result))
            return result
        except Exception as error:
            if checkpoint_dir.is_dir():
                store._new_file(
                    checkpoint_dir / "failure.json",
                    store._json(
                        {
                            "batch_id": batch_id,
                            "failed_stage": current_stage,
                            "last_finished_stage": last_finished,
                            "error_type": type(error).__name__,
                            "error": str(error),
                            "timings": timings,
                            "io_statistics": dict(session.statistics),
                        }
                    ),
                )
            raise
