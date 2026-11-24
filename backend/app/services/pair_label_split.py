"""Marks pair_labels.ml_split (0018) from each label's campaign brand split. Owns the transaction."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.ml.labels.label_splits import plan_label_splits
from app.repositories.pair_label_split_repo import PairLabelSplitRepository


class PairLabelSplitBlockedError(RuntimeError):
    pass


class PairLabelSplitService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = PairLabelSplitRepository(db)

    def analyze(self) -> dict[str, Any]:
        return plan_label_splits(self.repo.rows()).report()

    def apply(self) -> dict[str, Any]:
        plan = plan_label_splits(self.repo.rows())
        if plan.blocked:
            raise PairLabelSplitBlockedError(
                "labels without a brand split, marked differently, or existing labels outside test"
            )
        written = {split: self.repo.mark(split, ids) for split, ids in plan.to_mark.items()}
        self.db.commit()
        return {**plan.report(), "written": written, "after": self.repo.counts()}

    def show(self) -> dict[str, Any]:
        return {"pair_labels_by_source_and_split": self.repo.counts()}

    def reset(self) -> int:
        cleared = self.repo.reset()
        self.db.commit()
        return cleared
