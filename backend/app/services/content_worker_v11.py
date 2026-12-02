"""The on-demand content worker for content models v1.1.

The same contract as `ContentWorker` (what `ContentAnalysisQueue` calls): `run([creator_id])`
returns a report with `models` and `creators`. For each creator it

  1. scores the creator's posts that have no current v1.1 row (and, by default, posts whose caption
     changed since they were scored) with the v1.1 bundle runtime: `ShadowCatchUp` limited to that
     creator, so a creator's own request is answered now instead of at the next 10-minute pass;
  2. refreshes the creator's summary from the v1.1 rows (`creator_profiles.content_analysis`).

No exclusions apply: a creator who asked for their analysis gets it, like with the old worker.
Which worker a deployment runs is one setting (`CONTENT_MODEL_SET`, v1 or v1.1; see
scripts/content_intelligence.py). Both sets stay registered whichever is chosen.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.services.content_shadow import OUTPUT_TYPES, ShadowCatchUp, ShadowError
from app.services.content_signals import ContentSignalsService


class V11ContentWorker:
    def __init__(self, db: Session, runtime: Any, *, batch_size: int = 64,
                 retry_failed: bool = False, revisions: bool = True) -> None:
        self.db = db
        self.runtime = runtime
        self.batch_size = batch_size
        self.retry_failed = retry_failed
        self.revisions = revisions
        self.repo = ContentIntelligenceRepository(db)
        self.work = ContentWorkerRepository(db)

    def run(self, creator_ids: Sequence[UUID] | None = None) -> dict[str, Any]:
        report: dict[str, Any] = {"models": {}, "skipped_outputs": {}, "creators": 0,
                                  "counts": Counter(), "summaries": Counter()}
        self.repo.hold_worker_lock()  # shared: retention pruning never runs underneath a writer
        self.db.commit()
        try:
            for creator_id in self.work.creators_with_content(creator_ids):
                self._creator(creator_id, report)
            return {**report, "counts": dict(report["counts"]), "summaries": dict(report["summaries"])}
        finally:
            self.db.rollback()
            self.repo.release_worker_lock()
            self.db.commit()

    def _creator(self, creator_id: UUID, report: dict[str, Any]) -> None:
        try:
            job = ShadowCatchUp(self.db, self.runtime, batch_size=self.batch_size,
                                only_profile_ids=[creator_id])
        except ShadowError:  # the v1.1 bundles are not registered in this database
            return
        report["models"] = {OUTPUT_TYPES[name]: str(row.id) for name, row in job.versions.items()}
        outcome = job.run(retry_failed=self.retry_failed, revisions=self.revisions)
        for key in ("posts", "rows_written", "gated", "failed", "revised"):
            report["counts"][key] += int(outcome.get(key, 0))
        summary = ContentSignalsService(self.db, model_ids=[row.id for row in job.versions.values()])
        report["summaries"][summary.refresh_creator(creator_id)["status"]] += 1
        report["creators"] += 1
