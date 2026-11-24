"""Loads one label file into pair_labels under one label set, with ml_split from the brand split.
Refuses the whole file on any leakage or integrity problem (app/ml/labels/label_file.py).
Owns the transaction.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy.orm import Session

from app.ml.labels import label_file as lf
from app.repositories.pair_label_file_repo import PairLabelFileRepository


class PairLabelFileBlockedError(RuntimeError):
    pass


class PairLabelFileService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = PairLabelFileRepository(db)

    def plan(self, file: lf.LabelFile, ls: lf.LabelSet, held_out: Iterable[str]) -> lf.LoadPlan:
        return lf.plan(
            file,
            ls,
            campaign_split=self.repo.campaign_splits(r.campaign_id for r in file.records),
            creators=self.repo.existing_creators(r.creator_id for r in file.records),
            held_out=held_out,
        )

    def verify(self, file: lf.LabelFile, ls: lf.LabelSet, held_out: Iterable[str]) -> dict[str, Any]:
        p = self.plan(file, ls, held_out)
        return {
            **p.report(),
            "kind": file.kind,
            "sha256": file.sha256,
            "other_sets_in_file": file.other_sets,
            "already_in_db": self.repo.present([r["id"] for r in p.rows]),
            "in_db_for_set": self.repo.count_set(ls.name),
        }

    def load(self, file: lf.LabelFile, ls: lf.LabelSet, held_out: Iterable[str]) -> dict[str, Any]:
        p = self.plan(file, ls, held_out)
        if p.blocked:
            raise PairLabelFileBlockedError("the file has refused records or problems")
        try:
            written = self.repo.insert(p.rows)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {**p.report(), "written": written, "after": self.repo.counts()}

    def remove(self, ls: lf.LabelSet) -> int:
        try:
            removed = self.repo.delete_set(ls.name)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return removed

    def count(self, ls: lf.LabelSet) -> int:
        return self.repo.count_set(ls.name)

    def show(self) -> dict[str, Any]:
        return {"pair_labels_by_source_and_split": self.repo.counts()}
