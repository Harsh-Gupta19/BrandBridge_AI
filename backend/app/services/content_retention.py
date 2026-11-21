"""Remove content history nobody needs (dry run by default).

Deletes prediction and embedding rows that are no longer current and older than the cutoff, or
that belong to a model retired before the cutoff. Rows a human label points at, and Output01
rows that a kept Output02 row depends on, always stay. Current rows of active and candidate
models are never touched. The apply path refuses to start while a worker holds the shared
worker lock, and locks the predictions table against new inserts until it commits.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.repositories.content_intelligence_repo import ContentIntelligenceRepository


class ContentRetentionService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ContentIntelligenceRepository(db)

    def prune(self, older_than: timedelta, *, apply: bool = False,
              now: datetime | None = None) -> dict[str, int]:
        if older_than < timedelta(0):
            raise ValueError("older_than must not be negative.")
        cutoff = (now or datetime.now(UTC)) - older_than
        try:
            if apply and not self.repo.try_exclusive_worker_lock():
                raise RuntimeError("A content worker is running; prune after it finishes.")
            counts = self.repo.prune(cutoff, apply=apply)
            if apply:
                self.db.commit()
            else:
                self.db.rollback()
        except Exception:
            self.db.rollback()
            raise
        return counts
