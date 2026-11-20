"""Explicit local Phase4 refresh and recoverable post-sync worker. No DB fallback."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

import sqlalchemy as sa
from app.core.output01_shadow_config import dev_url
from app.repositories.content_analysis_repo import ContentAnalysisRepository
from app.services.content_aggregate import ContentAggregateService
from app.services.content_pipeline import ContentPipelineService, enqueue_after_sync
from app.services.content_scope import processing_policy
from sqlalchemy.orm import Session


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", required=True)
    p.add_argument("command", choices=["refresh", "worker", "enqueue"])
    p.add_argument("--creator-id", type=UUID)
    p.add_argument("--account-id", type=UUID)
    p.add_argument("--max-jobs", type=int, default=1)
    p.add_argument("--watch", action="store_true")
    p.add_argument("--batch-size", type=int, default=64)
    a = p.parse_args()
    if a.max_jobs < 1:
        raise ValueError("max-jobs must be positive")
    engine = sa.create_engine(
        dev_url(a.database_url), hide_parameters=True, isolation_level="REPEATABLE READ"
    )
    try:
        with Session(engine, expire_on_commit=False) as db:
            if (
                db.scalar(sa.text("SELECT version_num FROM alembic_version"))
                not in ("0017_creator_output_aggregates", "0018_merge_search_and_content", "0019_content_access_hardening")
            ):
                raise ValueError("Explicit migration0017 or later (0018, 0019) required")
            db.rollback()
            if a.command == "refresh":
                policy = processing_policy(db)
                ids = (
                    [a.creator_id]
                    if a.creator_id
                    else [
                        c
                        for c in ContentAnalysisRepository(db).creators()
                        if str(c) in policy.creators - policy.excluded_creators
                    ]
                )
                db.rollback()
                inserted = 0
                for creator in ids:
                    inserted += ContentAggregateService(db, policy).refresh(creator)[
                        "inserted"
                    ]
                print(
                    json.dumps(
                        {
                            "creators": len(ids),
                            "snapshots_inserted": inserted,
                            "activation": False,
                        }
                    )
                )
            elif a.command == "enqueue":
                if not a.account_id:
                    raise ValueError("account-id required")
                print(json.dumps(enqueue_after_sync(db, a.account_id)))
            else:
                done = 0
                while a.watch or done < a.max_jobs:
                    result = ContentPipelineService(db).process_next(a.batch_size)
                    print(json.dumps(result), flush=True)
                    if result["status"] == "idle":
                        if not a.watch:
                            break
                        time.sleep(5)
                    else:
                        done += 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:  # noqa: BLE001 -- redact credentials/private inputs at CLI boundary.
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__}))
        raise SystemExit(1) from None
