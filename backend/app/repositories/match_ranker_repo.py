"""model_versions rows of task match_ranker (the matching weights). Never commits."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from app.models.model_version import ModelVersion

MATCH_RANKER = "match_ranker"


class MatchRankerRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def active(self) -> ModelVersion | None:
        return self._db.scalars(select(ModelVersion).where(
            ModelVersion.task == MATCH_RANKER, ModelVersion.is_active == true())).first()

    def all(self) -> list[ModelVersion]:
        return list(self._db.scalars(select(ModelVersion).where(
            ModelVersion.task == MATCH_RANKER).order_by(ModelVersion.created_at)))

    def by_version(self, model_version: str) -> ModelVersion | None:
        return self._db.scalars(select(ModelVersion).where(
            ModelVersion.task == MATCH_RANKER,
            ModelVersion.model_version == model_version)).first()

    def add(self, **values: Any) -> ModelVersion:
        row = ModelVersion(task=MATCH_RANKER, status="candidate", is_active=False, **values)
        self._db.add(row)
        self._db.flush()
        return row

    def flush(self) -> None:
        self._db.flush()
