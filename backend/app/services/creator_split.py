"""The frozen creator train / validation / test split (creator_profiles.ml_split).

`plan` is read-only: it computes the split and its balance report. `assign` writes it once; a
second assign is refused while any creator has a split, so creators added later never join the
existing split. Only `reset` (an explicit, confirmed operator step) clears it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.ml import dataset_split as ds
from app.repositories.creator_split_repo import CreatorSplitRepository

BALANCE_KEYS = ("main_platform", "first_category", "followers_bucket", "language_group",
                "provenance", "posts_bucket", "status")


class SplitAlreadyAssignedError(RuntimeError):
    pass


@dataclass
class SplitPlan:
    total_creators: int
    eligible: list[ds.CreatorFeatures]
    assignment: dict[str, str]
    forced_test: int

    def report(self) -> dict[str, Any]:
        return {
            "split_name": ds.SPLIT_NAME, "salt": ds.SALT, "ratios": ds.RATIOS,
            "min_posts": ds.MIN_POSTS, "stratify_by": list(ds.STRATIFY_BY),
            "creators": self.total_creators, "eligible": len(self.eligible),
            "not_eligible": self.total_creators - len(self.eligible),
            "forced_test": self.forced_test,
            "counts": dict(Counter(self.assignment.values())),
            "balance": ds.balance(self.eligible, self.assignment, BALANCE_KEYS),
        }


class CreatorSplitService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = CreatorSplitRepository(db)

    def plan(self, forced_test: Iterable[str] = ()) -> SplitPlan:
        features = self.repo.features()
        eligible = ds.eligible(features)
        forced = set(forced_test) & {c.creator_id for c in eligible}
        return SplitPlan(len(features), eligible, ds.plan(eligible, forced_test=forced),
                         len(forced))

    def assign(self, forced_test: Iterable[str] = (), *, now: datetime | None = None) -> dict:
        existing = self.repo.assigned()
        if existing:
            raise SplitAlreadyAssignedError(
                f"{len(existing)} creators already have a split; it is frozen")
        planned = self.plan(forced_test)
        try:
            written = self.repo.write(planned.assignment, now or datetime.now(UTC))
            if written != len(planned.assignment):
                raise RuntimeError(f"wrote {written} of {len(planned.assignment)} rows")
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {**planned.report(), "written": written}

    def show(self) -> dict[str, Any]:
        """The stored split: counts, how many current creators are outside it, and its balance."""
        assigned = self.repo.assigned()
        features = self.repo.features()
        members = [c for c in features if c.creator_id in assigned]
        return {
            "split_name": ds.SPLIT_NAME,
            "counts": dict(Counter(assigned.values())),
            "creators_outside_split": len(features) - len(members),
            "balance": ds.balance(members, assigned, BALANCE_KEYS) if members else {},
        }

    def export(self, split: str) -> list[str]:
        if split not in ds.SPLITS:
            raise ValueError(f"split must be one of {ds.SPLITS}")
        return sorted(cid for cid, s in self.repo.assigned().items() if s == split)

    def reset(self) -> int:
        try:
            cleared = self.repo.clear()
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return cleared
