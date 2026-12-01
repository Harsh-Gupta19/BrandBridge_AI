"""SQL the content-intelligence worker needs beyond ContentIntelligenceRepository.

Which registered models to run, which creators have posts, each post's platform, the current
prediction rows of one model (to compare caption revisions and to find Output02's dependency) and
the creators' open run requests.
Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, or_, select, true

from app.models.content_intelligence import ContentItemEmbedding, ContentItemPrediction
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.model_version import ModelVersion
from app.models.social_account import SocialAccount
from app.repositories.content_intelligence_repo import CONTENT_TASKS

RUNNABLE_STATUSES = ("candidate", "active")


class ContentWorkerRepository:
    def __init__(self, db) -> None:
        self.db = db

    def runnable_models(self, model_ids: Sequence[UUID] | None = None) -> list[ModelVersion]:
        """Content models a worker may run: candidate or active (never retired)."""
        stmt = select(ModelVersion).where(
            ModelVersion.task.in_(CONTENT_TASKS.values()),
            ModelVersion.status.in_(RUNNABLE_STATUSES),
        )
        if model_ids:
            stmt = stmt.where(ModelVersion.id.in_(list(model_ids)))
        return list(self.db.scalars(stmt.order_by(ModelVersion.created_at)))

    def creators_with_content(self, creator_ids: Sequence[UUID] | None = None) -> list[UUID]:
        stmt = select(CreatorContentItem.creator_id).distinct()
        if creator_ids:
            stmt = stmt.where(CreatorContentItem.creator_id.in_(list(creator_ids)))
        return list(self.db.scalars(stmt.order_by(CreatorContentItem.creator_id)))

    def creators_with_predictions(self, model_ids: Sequence[UUID]) -> list[UUID]:
        """Creators with at least one current prediction from these models (the analysed ones).

        Summaries and clusters are built only for them; a creator nobody has analysed yet keeps
        no summary (the API reports "pending")."""
        if not model_ids:
            return []
        stmt = (select(ContentItemPrediction.creator_id).distinct()
                .where(ContentItemPrediction.is_current == true(),
                       ContentItemPrediction.model_version_id.in_(list(model_ids)))
                .order_by(ContentItemPrediction.creator_id))
        return list(self.db.scalars(stmt))

    # ---- run requests (creator_profiles.content_analysis["run_request"]) ----------------------

    @staticmethod
    def _open_request_filter():
        request = CreatorProfile.content_analysis["run_request"]
        return (request["requested_at"].as_string().is_not(None),
                request["completed_at"].as_string().is_(None))

    def open_run_requests(self, *, limit: int,
                          splits: Sequence[str] | None = None) -> list[tuple[UUID, str]]:
        """(creator id, requested_at) of open requests, oldest first; with splits, only creators
        whose ml_split is one of them."""
        requested_at = CreatorProfile.content_analysis["run_request"]["requested_at"].as_string()
        stmt = select(CreatorProfile.id, requested_at).where(*self._open_request_filter())
        if splits:
            stmt = stmt.where(CreatorProfile.ml_split.in_(list(splits)))
        rows = self.db.execute(stmt.order_by(requested_at, CreatorProfile.id).limit(limit)).all()
        return [(creator_id, when) for creator_id, when in rows]

    def count_open_run_requests(self, *, splits: Sequence[str] | None = None,
                                exclude_splits: Sequence[str] | None = None) -> int:
        """Open requests: all of them; with splits, only creators in those ml_split groups; with
        exclude_splits, only creators outside them (NULL included)."""
        stmt = select(func.count()).select_from(CreatorProfile).where(
            *self._open_request_filter())
        if splits:
            stmt = stmt.where(CreatorProfile.ml_split.in_(list(splits)))
        if exclude_splits:
            stmt = stmt.where(or_(CreatorProfile.ml_split.is_(None),
                                  CreatorProfile.ml_split.not_in(list(exclude_splits))))
        return int(self.db.scalar(stmt) or 0)

    def items_with_platform(self, creator_id: UUID) -> list[tuple[CreatorContentItem, str | None]]:
        rows = self.db.execute(
            select(CreatorContentItem, SocialAccount.platform)
            .outerjoin(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
            .where(CreatorContentItem.creator_id == creator_id)
            .order_by(CreatorContentItem.id)
        ).all()
        return [(item, str(platform) if platform is not None else None) for item, platform in rows]

    def current_query_vectors(
        self, model_version_id: UUID, item_ids: Sequence[UUID]
    ) -> dict[UUID, tuple[str, list[float]]]:
        """item -> (input_hash, vector) of the current stored Output01 query vector."""
        if not item_ids:
            return {}
        rows = self.db.execute(
            select(ContentItemEmbedding.content_item_id, ContentItemEmbedding.input_hash,
                   ContentItemEmbedding.embedding)
            .where(ContentItemEmbedding.model_version_id == model_version_id,
                   ContentItemEmbedding.embedding_role == "query",
                   ContentItemEmbedding.is_current == true(),
                   ContentItemEmbedding.content_item_id.in_(list(item_ids)))
        ).all()
        return {item_id: (input_hash, [float(v) for v in vector])
                for item_id, input_hash, vector in rows}

    def current_rows(
        self, model_version_id: UUID, output_type: str, item_ids: Sequence[UUID]
    ) -> dict[UUID, ContentItemPrediction]:
        if not item_ids:
            return {}
        rows = self.db.scalars(select(ContentItemPrediction).where(
            ContentItemPrediction.model_version_id == model_version_id,
            ContentItemPrediction.output_type == output_type,
            ContentItemPrediction.is_current == true(),
            ContentItemPrediction.content_item_id.in_(list(item_ids)),
        ))
        return {row.content_item_id: row for row in rows}
