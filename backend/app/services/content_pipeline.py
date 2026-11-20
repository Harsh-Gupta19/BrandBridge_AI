"""Recoverable local pipeline; provider sync never depends on model availability."""

import logging
import os
from collections import Counter
from types import SimpleNamespace

from app.core.output01_shadow_config import guard_database
from app.repositories.content_analysis_repo import ContentAnalysisRepository
from app.repositories.output01_storage_repo import Output01StorageRepository
from app.services.content_aggregate import ContentAggregateService, selected_versions
from app.services.content_scope import processing_policy
from app.services.output01_shadow import classify_batch as classify01
from app.services.output01_storage import Output01StorageService, ac_candidate_registration
from app.services.output02_03_shadow import classify_batch as classify_aux
from app.services.output02_03_storage import AuxiliaryStorageService

log = logging.getLogger(__name__)


def enabled():
    return os.getenv("CONTENT_PIPELINE_ENABLED", "false").lower() == "true"


def enqueue_after_sync(db, account_id):
    """Invoked only after adapter commit; local-only, default-off, no inference."""
    if not enabled():
        return {"status": "disabled"}
    try:
        guard_database(
            db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        repo = ContentAnalysisRepository(db)
        account = repo.account(account_id)
        if (
            not account
            or str(getattr(account.profile_kind, "value", account.profile_kind)) != "CREATOR"
            or str(getattr(account.platform, "value", account.platform))
            not in ("INSTAGRAM", "YOUTUBE")
        ):
            return {"status": "unsupported"}
        policy = processing_policy(db)
        if (
            str(account.profile_id) not in policy.creators
            or str(account.profile_id) in policy.excluded_creators
        ):
            return {"status": "excluded"}
        repo.enqueue(account_id)
        db.commit()
        return {"status": "queued"}
    except Exception as exc:  # noqa: BLE001 -- post-commit boundary isolates failures.
        db.rollback()
        log.warning("Local content enqueue skipped (%s)", type(exc).__name__)
        return {"status": "skipped", "error_type": type(exc).__name__}


def after_human_review(db, item_id):
    """A committed review invalidates its creator summary and schedules recovery."""
    if not enabled():
        return
    try:
        guard_database(
            db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        accounts = ContentAnalysisRepository(db).accounts_for_item(item_id)
        for account_id in accounts:
            enqueue_after_sync(db, account_id)
    except Exception as exc:  # noqa: BLE001 -- reviewed labels remain committed.
        db.rollback()
        log.warning("Creator refresh enqueue skipped (%s)", type(exc).__name__)


class ContentPipelineService:
    def __init__(self, db):
        self.db = db
        self.repo = ContentAnalysisRepository(db)

    def process_next(
        self, batch_size=64, *, classify_content=classify01, classify_other=classify_aux
    ):
        guard_database(
            self.db.get_bind().engine.url.render_as_string(hide_password=False), allow_test=True
        )
        if not 1 <= batch_size <= 128:
            raise ValueError("Batch size must be1..128")
        job = self.repo.claim()
        if job is None:
            self.db.rollback()
            return {"status": "idle"}
        identity, token, generation, account_id = (
            job.id,
            job.lease_token,
            job.requested_generation,
            job.account_id,
        )
        self.db.commit()
        result = {}
        try:
            account = self.repo.account(account_id)
            policy = processing_policy(self.db)
            creator = account.profile_id
            if str(creator) not in policy.creators or str(creator) in policy.excluded_creators:
                raise ValueError("Creator outside approved processing scope")
            metadata = self.repo.item_metadata(creator)
            ids = [
                r.id
                for r in metadata
                if policy.allowed(
                    SimpleNamespace(
                        id=r.id,
                        creator_id=r.creator_id,
                        metrics_json={"output01_shadow_role": r.role or "pool"},
                    )
                )
            ]
            # Refresh all connected posts, so multi-account changes produce one coherent creator view.
            self.db.commit()
            versions = selected_versions()
            storage = Output01StorageService(self.db)
            if storage.repo.model(versions["01"]) is None:
                storage.register_model(
                    ac_candidate_registration("gdrive://1QdZDfI2wj7E74trOhoDZckZZCdct-rqA")
                )
            for output in ("03", "02"):
                AuxiliaryStorageService(self.db).register(
                    output, os.environ["OUTPUT" + output + "_BUNDLE_DIR"]
                )
            for output in ("01", "03", "02"):
                counts = Counter()
                for offset in range(0, len(ids), batch_size):
                    if not self.repo.heartbeat(identity, token):
                        raise RuntimeError("Processing lease lost")
                    self.db.commit()
                    pairs = Output01StorageRepository(self.db).items_with_platform(
                        ids[offset : offset + batch_size],
                        allowed_creators=[creator],
                        excluded_posts=[],
                    )
                    items = [p for p, _ in pairs]
                    platforms = {
                        p.id: str(getattr(platform, "value", platform)) for p, platform in pairs
                    }
                    if output == "01":
                        outcome = classify_content(
                            self.db, items, platforms, versions[output], policy
                        )
                        if outcome.get("batch_skipped"):
                            raise RuntimeError("Content runtime unavailable")
                    else:
                        outcome = classify_other(
                            self.db, items, platforms, output, versions[output], policy
                        )
                    counts.update({k: v for k, v in outcome.items() if type(v) is int})
                    self.db.expunge_all()
                result[output] = dict(counts)
            self.db.commit()
            result["aggregate"] = ContentAggregateService(self.db, policy).refresh(creator)
            if not self.repo.finish(identity, token, generation, result):
                self.db.rollback()
                return {"status": "lease_lost", "job_id": str(identity)}
            self.db.commit()
            return {"status": "completed", "job_id": str(identity), "result": result}
        except Exception as exc:  # noqa: BLE001 -- durable failure, no private inputs logged.
            self.db.rollback()
            self.repo.finish(identity, token, generation, result, type(exc).__name__)
            self.db.commit()
            return {"status": "failed", "job_id": str(identity), "error_type": type(exc).__name__}
