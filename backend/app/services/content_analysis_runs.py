"""Run requests: the creator asks for their posts to be analysed; a watching worker answers.

POST /creators/{id}/content-analysis/run records a request in
creator_profiles.content_analysis["run_request"] (no schema change):

    {"requested_at": ISO, "completed_at": ISO | null, "outcome": RunOutcome | null,
     "error": exception class name, only when outcome == "failed"}

A request is *open* while completed_at is empty. ``content_intelligence worker --watch`` takes
open requests oldest first, runs Output01/02/03 for that creator (the run stores the posts'
vectors in content_item_embeddings and refreshes the creator's summary), rebuilds the creator's
content clusters (``after_run``) and closes the request. A cluster failure is logged and counted
(``clusters``); it never fails the request. A request recorded again while the worker was busy with the same
creator is left open, so it is processed once more. --split limits the worker to creators in
those ml_split groups; other requests stay open. One watcher answers at a time (an exclusive
advisory lock per tick), so overlapping scheduled job runs never take the same request;
``content_intelligence queue-count`` lets a job stop before loading anything when the queue is
empty.

The API process never loads a model: it only writes the request.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models.creator_profile import CreatorProfile
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository

RUN_KEY = "run_request"
log = logging.getLogger(__name__)


def run_state(analysis: dict | None) -> dict[str, Any] | None:
    state = (analysis or {}).get(RUN_KEY)
    return state if isinstance(state, dict) and state.get("requested_at") else None


def is_open(state: dict[str, Any] | None) -> bool:
    return bool(state) and not state.get("completed_at")


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def record_request(profile: CreatorProfile, now: datetime) -> dict[str, Any]:
    """Open a request on the profile (no commit). An open request is kept as it is."""
    analysis = dict(profile.content_analysis or {})
    state = run_state(analysis)
    if is_open(state):
        return state
    state = {"requested_at": _iso(now), "completed_at": None, "outcome": None}
    analysis[RUN_KEY] = state
    profile.content_analysis = analysis
    flag_modified(profile, "content_analysis")
    return state


class ContentAnalysisQueue:
    """Worker side: take open requests and close them after the run."""

    def __init__(self, db: Session, splits: Sequence[str] | None = None, *,
                 after_run: Callable[[UUID], str] | None = None) -> None:
        self.db = db
        self.splits = list(splits) if splits else None
        self.repo = ContentWorkerRepository(db)
        # Called with the creator after a completed run (the watch rebuilds the clusters);
        # returns a short outcome for the tick report.
        self.after_run = after_run
        self.cluster_outcomes: Counter = Counter()

    def open_requests(self, limit: int) -> list[tuple[UUID, str]]:
        return self.repo.open_run_requests(limit=limit, splits=self.splits)

    def pending(self) -> int:
        """Open requests this worker would answer (only its --split groups, if given). A cheap
        query and no model import, so a scheduled job can stop early when there is nothing."""
        return self.repo.count_open_run_requests(splits=self.splits)

    def waiting_outside_split(self) -> int:
        if not self.splits:
            return 0
        return self.repo.count_open_run_requests(exclude_splits=self.splits)

    def process(self, worker, *, limit: int = 20, now=None) -> dict[str, Any]:
        """Run the worker for up to ``limit`` open requests; returns counts by outcome.

        Holds the exclusive watch lock for the whole tick: if another watcher holds it, nothing
        is taken and the report says ``skipped: another_watcher``."""
        locks = ContentIntelligenceRepository(self.db)
        if not locks.try_watch_lock():
            self.db.rollback()
            return {"processed": 0, "outcomes": {}, "skipped": "another_watcher"}
        try:
            outcomes = self._process(worker, limit=limit, now=now)
        finally:
            self.db.rollback()
            locks.release_watch_lock()
            self.db.commit()
        report: dict[str, Any] = {"processed": sum(outcomes.values()), "outcomes": dict(outcomes)}
        if self.cluster_outcomes:
            report["clusters"] = dict(self.cluster_outcomes)
        waiting = self.waiting_outside_split()
        if waiting:
            report["waiting_outside_split"] = waiting
        return report

    def _process(self, worker, *, limit: int, now) -> Counter:
        outcomes: Counter = Counter()
        self.completed: list[UUID] = []  # creators analysed in this tick (T5_WORKER_WARM)
        for creator_id, requested_at in self.open_requests(limit):
            outcome, error = self._run(worker, creator_id)
            if outcome == "completed" and self.after_run is not None:
                self._after(creator_id)
            self.close(creator_id, requested_at, outcome, error=error,
                       now=now() if callable(now) else now)
            outcomes[outcome] += 1
            if outcome == "completed":
                self.completed.append(creator_id)
        return outcomes

    def _run(self, worker, creator_id: UUID) -> tuple[str, str | None]:
        try:
            report = worker.run([creator_id])
        except Exception as error:  # one creator's failure must not stop the queue
            self.db.rollback()
            log.exception("content analysis failed for creator %s", creator_id)
            return "failed", type(error).__name__
        if not report.get("models"):
            return "no_models", None
        if not report.get("creators"):
            return "no_posts", None
        return "completed", None

    def _after(self, creator_id: UUID) -> None:
        try:
            self.cluster_outcomes[self.after_run(creator_id)] += 1
        except Exception as error:  # clusters are extra: the analysis itself succeeded
            self.db.rollback()
            log.exception("cluster rebuild failed for creator %s", creator_id)
            self.cluster_outcomes[f"failed:{type(error).__name__}"] += 1

    def close(self, creator_id: UUID, requested_at: str, outcome: str, *,
              error: str | None = None, now: datetime | None = None) -> bool:
        """Close the request the worker read; a newer one recorded meanwhile stays open."""
        profile = self.db.get(CreatorProfile, creator_id, with_for_update=True,
                              populate_existing=True)
        state = run_state(profile.content_analysis if profile else None)
        if state is None or state.get("requested_at") != requested_at:
            self.db.commit()
            return False
        state = {**state, "completed_at": _iso(now or datetime.now(UTC)), "outcome": outcome}
        if error:
            state["error"] = error
        profile.content_analysis = {**(profile.content_analysis or {}), RUN_KEY: state}
        flag_modified(profile, "content_analysis")
        self.db.commit()
        return True
