"""Explicit local-only candidate backfill; never uses application DATABASE_URL."""

import argparse
import hashlib
import json
import os
import resource
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

import sqlalchemy as sa
from app.core.output01_inputs import source_input_hash
from app.core.output01_shadow_config import dev_url
from app.ml.inference.output02_03_assets import version
from app.repositories.output01_storage_repo import Output01StorageRepository
from app.repositories.output02_03_repo import AuxiliaryRepository
from app.services.output01_shadow import load_policy
from app.services.output02_03_shadow import classify_batch, runtime_once
from app.services.output02_03_storage import AuxiliaryStorageService
from sqlalchemy.orm import Session


def run(
    database_url,
    output,
    *,
    model_version_02=None,
    model_version_03=None,
    batch_size=128,
    limit=None,
    platform=None,
    dry_run=False,
    resume=False,
    runtime_factory=runtime_once,
    policy=None,
    report_root=None,
):
    if not database_url:
        raise ValueError("Explicit --database-url is required; no fallback")
    if (
        output not in ("02", "03", "both")
        or not 1 <= batch_size <= 256
        or (limit is not None and limit < 1)
    ):
        raise ValueError("Invalid output, batch size or limit")
    versions = {"02": model_version_02, "03": model_version_03}
    outputs = ["03", "02"] if output == "both" else [output]
    for code in outputs:
        if versions[code] != version(code):
            raise ValueError("Supply the exact frozen version for Output" + code)
    url = dev_url(database_url)
    policy = policy or load_policy()
    root = Path(report_root or ROOT / ".local/output02_03/runs") / datetime.now(
        UTC
    ).strftime("%Y%m%dT%H%M%S%fZ")
    root.mkdir(parents=True, exist_ok=False)
    engine = sa.create_engine(url, hide_parameters=True)
    reports = {}
    try:
        with Session(engine, expire_on_commit=False) as db:
            if AuxiliaryRepository(db).schema_head() not in ("0016_output02_03_predictions", "0017_creator_output_aggregates", "0018_merge_search_and_content", "0019_content_access_hardening"):
                raise ValueError(
                    "Local dev migration0016 is required; never migrate implicitly"
                )
            for code in outputs:
                start = time.monotonic()
                counts = Counter()
                cursor = None
                repo = AuxiliaryRepository(db)
                if not dry_run:
                    if not resume and repo.count_predictions(code, versions[code]):
                        raise ValueError("Existing history; use --resume")
                    AuxiliaryStorageService(db).register(
                        code, os.environ["OUTPUT" + code + "_BUNDLE_DIR"]
                    )
                while True:
                    metadata = repo.metadata_page(cursor, batch_size, platform)
                    if not metadata:
                        break
                    cursor = metadata[-1].id
                    counts["metadata_scanned"] += len(metadata)
                    ids = [
                        r.id
                        for r in metadata
                        if str(r.creator_id)
                        in policy.creators - policy.excluded_creators
                        and str(r.id) not in policy.posts
                        and (r.role or "pool") == "pool"
                    ]
                    counts["metadata_scope_excluded"] += len(metadata) - len(ids)
                    pairs = Output01StorageRepository(db).items_with_platform(
                        ids,
                        allowed_creators=[
                            UUID(i) for i in policy.creators - policy.excluded_creators
                        ],
                        excluded_posts=[],
                    )
                    existing = repo.saved(
                        code, versions[code], [r.id for r, _ in pairs]
                    )
                    candidates = []
                    for item, _ in pairs:
                        if (
                            item.id,
                            source_input_hash(item.caption, item.metrics_json),
                        ) in existing:
                            counts["same_hash_skipped"] += 1
                        else:
                            candidates.append(item)
                    if limit is not None:
                        candidates = candidates[: max(0, limit - counts["processed"])]
                    if candidates:
                        platforms = {
                            r.id: str(p.value if hasattr(p, "value") else p)
                            for r, p in pairs
                        }
                        if dry_run:
                            # Determine dependency eligibility without loading either model.
                            if code == "02":
                                from app.ml.inference.output01_ac_assets import (
                                    selection_lock,
                                )
                                from app.services.output01_storage import (
                                    ac_candidate_registration,
                                )

                                pmap, emap = repo.dependencies(
                                    [r.id for r in candidates],
                                    ac_candidate_registration(
                                        "local://existing-ac"
                                    ).model_version,
                                    selection_lock()["encoder_revision"],
                                )
                                for item in candidates:
                                    key = (
                                        item.id,
                                        source_input_hash(
                                            item.caption, item.metrics_json
                                        ),
                                    )
                                    if key not in pmap:
                                        counts[
                                            "missing_current_output01_prediction"
                                        ] += 1
                                    elif key not in emap:
                                        counts["missing_current_embedding"] += 1
                                    else:
                                        counts["processed"] += 1
                            else:
                                counts["processed"] += len(candidates)
                        else:
                            outcome = classify_batch(
                                db,
                                candidates,
                                platforms,
                                code,
                                versions[code],
                                policy,
                                runtime_factory=runtime_factory,
                            )
                            counts.update(outcome)
                        elapsed = time.monotonic() - start
                        progress = {
                            "output": code,
                            "model_version": versions[code],
                            "counts": dict(counts),
                            "elapsed_seconds": elapsed,
                            "dry_run": dry_run,
                            "resume": resume,
                            "test_accessed": False,
                            "accuracy_evaluation": False,
                        }
                        path = root / ("output" + code + "_progress.json")
                        temporary = path.with_suffix(".partial")
                        temporary.write_text(json.dumps(progress, indent=2) + "\n")
                        temporary.replace(path)
                        if counts["processed"] % 2048 < batch_size:
                            print(
                                json.dumps(
                                    {
                                        "output": code,
                                        "processed": counts["processed"],
                                        "seconds": round(elapsed, 1),
                                    }
                                ),
                                flush=True,
                            )
                    db.expunge_all()
                    if limit is not None and counts["processed"] >= limit:
                        break
                if (
                    not dry_run
                    and runtime_factory is runtime_once
                    and counts["processed"]
                ):
                    runtime_once(code).close()
                    runtime_once.cache_clear()
                elapsed = time.monotonic() - start
                scale = 1 if sys.platform == "darwin" else 1024
                report = {
                    "output": code,
                    "model_version": versions[code],
                    "counts": dict(counts),
                    "elapsed_seconds": elapsed,
                    "posts_per_second": counts["processed"] / max(elapsed, 1e-9),
                    "peak_parent_rss_bytes": resource.getrusage(
                        resource.RUSAGE_SELF
                    ).ru_maxrss
                    * scale,
                    "peak_child_rss_bytes": resource.getrusage(
                        resource.RUSAGE_CHILDREN
                    ).ru_maxrss
                    * scale,
                    "memory_method": "Separate process maxima, not concurrent total; child maximum across completed children",
                    "dry_run": dry_run,
                    "resume": resume,
                    "activation": False,
                    "test_accessed": False,
                    "external_unseen_accessed": False,
                    "new_training": False,
                    "input_hash_policy": "source_input_revision_v1",
                    "code_sha256": hashlib.sha256(
                        Path(__file__).read_bytes()
                    ).hexdigest(),
                }
                (root / ("output" + code + "_report.json")).write_text(
                    json.dumps(report, indent=2) + "\n"
                )
                reports[code] = report
                if dry_run:
                    db.rollback()
        (root / "completion.json").write_text(
            json.dumps({"outputs": reports, "path": str(root.resolve())}, indent=2)
            + "\n"
        )
        return {"outputs": reports, "path": str(root.resolve())}
    except Exception as exc:
        (root / "failure.json").write_text(
            json.dumps(
                {
                    "error_type": type(exc).__name__,
                    "partial_batches_preserved": True,
                    "test_accessed": False,
                }
            )
            + "\n"
        )
        raise
    finally:
        engine.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", required=True)
    p.add_argument("--output", required=True, choices=["02", "03", "both"])
    p.add_argument("--model-version-02")
    p.add_argument("--model-version-03")
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--limit", type=int)
    p.add_argument("--platform", choices=["INSTAGRAM", "YOUTUBE", "BLUESKY"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--resume", action="store_true")
    args = vars(p.parse_args())
    try:
        print(json.dumps(run(**args), indent=2))
    except Exception as exc:  # noqa: BLE001 -- sanitized CLI boundary
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error_type": type(exc).__name__,
                    "message": "Inspect private progress; completed batches remain immutable and resumable",
                }
            )
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
