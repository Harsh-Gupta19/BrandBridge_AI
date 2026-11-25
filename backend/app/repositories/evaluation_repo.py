"""SQL for the matching evaluation (Phase 9): the labelled pairs with their brand's split, and
the experiment_runs / model_versions rows. Never commits."""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.experiment_run import ExperimentRun
from app.models.model_version import ModelVersion
from app.models.pair_label import PairLabel


class EvaluationRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def pair_labels(self) -> list[dict[str, Any]]:
        """Every pair label with its campaign's brand split (all splits, so a check can see a
        source that sits in two splits)."""
        rows = self._db.execute(
            sa.select(
                PairLabel.id, PairLabel.campaign_id, PairLabel.creator_id, PairLabel.rater_id,
                PairLabel.brand_rating, PairLabel.creator_rating, PairLabel.label_source,
                PairLabel.rubric_version, PairLabel.rationale, PairLabel.ml_split,
                BrandProfile.ml_split.label("brand_split"),
            )
            .join(Campaign, Campaign.id == PairLabel.campaign_id)
            .join(BrandProfile, BrandProfile.id == Campaign.brand_profile_id)
            .order_by(PairLabel.id)
        ).mappings()
        return [dict(r) for r in rows]

    def add_experiment_run(self, **values: Any) -> ExperimentRun:
        run = ExperimentRun(**values)
        self._db.add(run)
        self._db.flush()
        return run

    def add_model_version(self, **values: Any) -> ModelVersion:
        row = ModelVersion(**values)
        self._db.add(row)
        self._db.flush()
        return row

    def model_version_exists(self, model_version: str) -> bool:
        return self._db.scalar(
            sa.select(sa.func.count()).select_from(ModelVersion)
            .where(ModelVersion.model_version == model_version)) > 0
