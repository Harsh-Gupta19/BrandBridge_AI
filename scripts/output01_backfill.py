"""Explicit local candidate-only Output01 backfill; no application DB fallback."""

import argparse
import hashlib
import json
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
from app.core.output01_shadow_config import DEV_ROOT, dev_url
from app.models.creator_content_item import CreatorContentItem
from app.models.social_account import SocialAccount
from app.services.output01_shadow import classify_batch, load_policy, runtime_once
from app.services.output01_storage import (
    Output01StorageService,
    ac_candidate_registration,
)
from sqlalchemy.orm import Session


def run(
    database_url,
    model_version,
    *,
    batch_size=64,
    limit=None,
    platform=None,
    dry_run=False,
    resume=False,
    policy=None,
    runtime_factory=runtime_once,
    threshold=0.5,
    seed="output01_shadow_v1",
    report_root=DEV_ROOT,
):
    if not 1 <= batch_size <= 256 or (limit is not None and limit < 1):
        raise ValueError("Batch size 1..256 and positive limit required")
    engine = sa.create_engine(dev_url(database_url), hide_parameters=True)
    policy = policy or load_policy()
    reg = ac_candidate_registration("gdrive://1QdZDfI2wj7E74trOhoDZckZZCdct-rqA")
    if model_version != reg.model_version:
        raise ValueError("Explicit model version must equal the frozen A+C candidate")
    report = {
        "mode": "dry_run" if dry_run else "shadow",
        "model_version": model_version,
        "candidate_only": True,
        "test_inference": False,
        "accuracy_evaluation": False,
        "batch_size": batch_size,
        "limit": limit,
        "platform": platform,
        "review_threshold": threshold,
        "review_seed": seed,
        "resume": resume,
        "input_hash_policy": "source_input_revision_v1",
        "code_hashes": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [
                Path(__file__),
                ROOT / "backend/app/services/output01_shadow.py",
                ROOT / "backend/app/services/output01_storage.py",
                ROOT / "backend/app/core/output01_inputs.py",
            ]
        },
    }
    counters = Counter()
    language = Counter()
    language_truncated = Counter()
    started = time.monotonic()
    cursor = None
    run_dir = None
    try:
        with Session(engine, expire_on_commit=False) as db:
            service = Output01StorageService(db)
            if not dry_run:
                previous = service.repo.model(model_version)
                if (
                    previous is not None
                    and not resume
                    and service.repo.pending_candidates(model_version)
                ):
                    raise ValueError(
                        "Existing predictions: use --resume; no blind overwrite"
                    )
                service.register_model(reg)
                run_dir = (
                    Path(report_root)
                    / "runs"
                    / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                )
                run_dir.mkdir(parents=True, exist_ok=False)
            while True:
                # Read identities/role metadata first; denied captions never enter the worker.
                query = sa.select(
                    CreatorContentItem.id,
                    CreatorContentItem.creator_id,
                    SocialAccount.platform,
                    CreatorContentItem.metrics_json[
                        "output01_shadow_role"
                    ].astext.label("shadow_role"),
                ).join(
                    SocialAccount,
                    CreatorContentItem.social_account_id == SocialAccount.id,
                )
                if cursor is not None:
                    query = query.where(CreatorContentItem.id > cursor)
                if platform:
                    query = query.where(SocialAccount.platform == platform)
                metadata = list(
                    db.execute(query.order_by(CreatorContentItem.id).limit(batch_size))
                )
                if not metadata:
                    break
                cursor = metadata[-1].id
                allowed_ids = [
                    row.id
                    for row in metadata
                    if str(row.creator_id) in policy.creators - policy.excluded_creators
                    and str(row.id) not in policy.posts
                    and (row.shadow_role or "pool") == "pool"
                ]
                counters["metadata_scanned"] += len(metadata)
                counters["metadata_scope_excluded"] += len(metadata) - len(allowed_ids)
                pairs = service.repo.items_with_platform(
                    allowed_ids,
                    allowed_creators=[
                        UUID(i) for i in policy.creators - policy.excluded_creators
                    ],
                    excluded_posts=[],
                )
                eligible = []
                already_saved = []
                existing = service.repo.saved_revisions(
                    model_version, [p.id for p, _ in pairs]
                )
                for item, _ in pairs:
                    counters["scanned"] += 1
                    if not policy.allowed(item):
                        counters["scope_excluded"] += 1
                        continue
                    input_hash = source_input_hash(item.caption, item.metrics_json)
                    if (item.id, input_hash) in existing:
                        counters["same_hash_skipped"] += 1
                        already_saved.append(item.id)
                        continue
                    eligible.append(item)
                if limit is not None:
                    eligible = eligible[: max(0, limit - counters["processed"])]
                if eligible:
                    if dry_run:
                        counters["processed"] += len(eligible)
                    else:
                        platforms = {
                            p.id: str(v.value if hasattr(v, "value") else v)
                            for p, v in pairs
                        }
                        outcome = classify_batch(
                            db,
                            eligible,
                            platforms,
                            model_version,
                            policy,
                            runtime_factory=runtime_factory,
                            threshold=threshold,
                            seed=seed,
                        )
                        if outcome.get("batch_skipped"):
                            raise RuntimeError(
                                "Runtime initialization failed; no fake rows written"
                            )
                        language.update(outcome.pop("language_counts"))
                        language_truncated.update(outcome.pop("language_truncated"))
                        counters.update(
                            {k: v for k, v in outcome.items() if isinstance(v, int)}
                        )
                        report.update(
                            counts=dict(counters),
                            elapsed_seconds=time.monotonic() - started,
                        )
                        checkpoint = run_dir / "progress.json"
                        tmp = checkpoint.with_suffix(".tmp")
                        tmp.write_text(json.dumps(report, indent=2) + "\n")
                        tmp.replace(checkpoint)
                        if counters["processed"] % 1024 < batch_size:
                            print(
                                json.dumps(
                                    {
                                        "processed": counters["processed"],
                                        "completed": counters["completed"],
                                        "gated": counters["gated"],
                                        "failed": counters["failed"],
                                        "seconds": round(time.monotonic() - started, 1),
                                    }
                                ),
                                flush=True,
                            )
                if already_saved and not dry_run:
                    counters["queue_recovered"] += service.populate_review_queue(
                        model_version,
                        score_threshold=threshold,
                        seed=seed,
                        content_item_ids=already_saved,
                    )
                db.expunge_all()
                if limit is not None and counters["processed"] >= limit:
                    break
            report.update(
                counts=dict(counters),
                language_counts=dict(language),
                language_truncated=dict(language_truncated),
                elapsed_seconds=time.monotonic() - started,
                peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                input_policy_sha256=hashlib.sha256(
                    (DEV_ROOT / "exclusion_policy.json").read_bytes()
                ).hexdigest()
                if (DEV_ROOT / "exclusion_policy.json").exists()
                else None,
            )
            report["posts_per_second"] = counters["processed"] / max(
                report["elapsed_seconds"], 1e-9
            )
            report["truncation_fraction"] = counters["truncated"] / max(
                counters["completed"], 1
            )
            if run_dir:
                (run_dir / "report.json").write_text(
                    json.dumps(report, indent=2) + "\n"
                )
            return report
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--model-version", required=True)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--platform", choices=["INSTAGRAM", "YOUTUBE"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--review-threshold", type=float, default=0.5)
    parser.add_argument("--review-seed", default="output01_shadow_v1")
    a = parser.parse_args()
    report = run(
        a.database_url,
        a.model_version,
        batch_size=a.batch_size,
        limit=a.limit,
        platform=a.platform,
        dry_run=a.dry_run,
        resume=a.resume,
        threshold=a.review_threshold,
        seed=a.review_seed,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
