"""SQL for the content-intelligence tables, the model registry reads, clusters and retention.

Layer rule: repositories own SQL; they do not commit or call other layers.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy import exists, select, text, true, update
from sqlalchemy.orm import Session

from app.ml.content.signals import Prediction
from app.models.content_intelligence import (
    ContentItemEmbedding,
    ContentItemHumanLabel,
    ContentItemPrediction,
)
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.creator_content_item import CreatorContentItem
from app.models.creator_profile import CreatorProfile
from app.models.creator_representation import CreatorRepresentation
from app.models.model_version import ModelVersion

# Workers hold this advisory lock in shared mode while they write; prune takes it exclusively.
WORKER_LOCK_KEY = 7_015_001
# A watching worker (worker --watch) holds this one exclusively while it answers run requests.
WATCH_LOCK_KEY = 7_015_002

CONTENT_TASKS = {
    "OUTPUT01": "output01_caption",
    "COMMERCIAL_INTENT": "output02_commercial_intent",
    "LANGUAGE": "output03_language",
}


class ContentIntelligenceRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- model registry -------------------------------------------------------------------

    def active_models(self) -> dict[str, ModelVersion]:
        """output_type -> the active model for it (matching reads only these)."""
        rows = self.db.scalars(select(ModelVersion).where(
            ModelVersion.task.in_(CONTENT_TASKS.values()), ModelVersion.is_active == true()))
        by_task = {row.task: row for row in rows}
        return {t: by_task[task] for t, task in CONTENT_TASKS.items() if task in by_task}

    def models(self, ids: Sequence[UUID]) -> dict[str, ModelVersion]:
        """output_type -> model, for experiments that name candidate models explicitly."""
        rows = self.db.scalars(select(ModelVersion).where(ModelVersion.id.in_(list(ids))))
        reverse = {task: t for t, task in CONTENT_TASKS.items()}
        return {reverse[row.task]: row for row in rows if row.task in reverse}

    # ---- reads ----------------------------------------------------------------------------

    def items(self, creator_id: UUID) -> list[CreatorContentItem]:
        return list(self.db.scalars(
            select(CreatorContentItem).where(CreatorContentItem.creator_id == creator_id)
            .order_by(CreatorContentItem.id)))

    def current_predictions(
        self, creator_id: UUID, model_ids: Sequence[UUID]
    ) -> dict[UUID, list[Prediction]]:
        out: dict[UUID, list[Prediction]] = {}
        if not model_ids:
            return out
        for row in self.db.scalars(select(ContentItemPrediction).where(
            ContentItemPrediction.creator_id == creator_id,
            ContentItemPrediction.is_current == true(),
            ContentItemPrediction.model_version_id.in_(list(model_ids)),
        )):
            out.setdefault(row.content_item_id, []).append(Prediction(
                id=row.id, output_type=row.output_type, status=row.status, label=row.label,
                score=float(row.label_score) if row.label_score is not None else None,
                sublabel=row.sublabel, result=row.result or {},
                model_version_id=row.model_version_id, taxonomy_version=row.taxonomy_version,
                input_hash=row.input_hash,
            ))
        return out

    def current_labels(self, creator_id: UUID) -> dict[UUID, dict[tuple[str, str], Any]]:
        """item -> {(field, input_hash): value} for current human labels."""
        out: dict[UUID, dict[tuple[str, str], Any]] = {}
        for row in self.db.scalars(select(ContentItemHumanLabel).where(
            ContentItemHumanLabel.creator_id == creator_id,
            ContentItemHumanLabel.is_current == true(),
        )):
            out.setdefault(row.content_item_id, {})[(row.field, row.input_hash)] = row.value
        return out

    def current_label_sources(self, creator_id: UUID) -> dict[UUID, dict[tuple[str, str], str]]:
        """item -> {(field, input_hash): source} for current human labels (B17 "fixed")."""
        out: dict[UUID, dict[tuple[str, str], str]] = {}
        for item_id, field, input_hash, source in self.db.execute(
            select(ContentItemHumanLabel.content_item_id, ContentItemHumanLabel.field,
                   ContentItemHumanLabel.input_hash, ContentItemHumanLabel.source)
            .where(ContentItemHumanLabel.creator_id == creator_id,
                   ContentItemHumanLabel.is_current == true())
        ):
            out.setdefault(item_id, {})[(field, input_hash)] = source
        return out

    def rule_decided_items(
        self, creator_id: UUID, model_ids: Sequence[UUID], output_type: str
    ) -> set[UUID]:
        """Posts whose current row of ``output_type`` was decided by a rule (B17 "rule" badge)."""
        if not model_ids:
            return set()
        return set(self.db.scalars(
            select(ContentItemPrediction.content_item_id).where(
                ContentItemPrediction.creator_id == creator_id,
                ContentItemPrediction.is_current == true(),
                ContentItemPrediction.output_type == output_type,
                ContentItemPrediction.model_version_id.in_(list(model_ids)),
                ContentItemPrediction.decided_by.in_(("RULE", "MODEL_RULE")),
            )))

    def item(self, item_id: UUID) -> CreatorContentItem | None:
        return self.db.get(CreatorContentItem, item_id)

    def items_without_prediction(
        self, model_version_id: UUID, output_type: str, *, creator_id: UUID | None = None,
        limit: int = 500,
    ) -> list[CreatorContentItem]:
        """The work queue as a query: posts with no current row for this model and output.
        A post whose caption changed is found by the worker comparing input_hash."""
        has_row = exists().where(
            ContentItemPrediction.content_item_id == CreatorContentItem.id,
            ContentItemPrediction.model_version_id == model_version_id,
            ContentItemPrediction.output_type == output_type,
            ContentItemPrediction.is_current == true(),
        )
        stmt = select(CreatorContentItem).where(~has_row)
        if creator_id is not None:
            stmt = stmt.where(CreatorContentItem.creator_id == creator_id)
        return list(self.db.scalars(stmt.order_by(CreatorContentItem.id).limit(limit)))

    def stored_vectors(
        self, item_ids: Sequence[UUID], *, role: str, encoder_name: str, encoder_revision: str
    ) -> dict[UUID, np.ndarray]:
        """Current post vectors of exactly this E5 role and encoder revision. Vectors of the
        other role are never reused: query and passage vectors of a caption differ."""
        if not item_ids:
            return {}
        rows = self.db.execute(
            select(ContentItemEmbedding.content_item_id, ContentItemEmbedding.embedding)
            .join(ModelVersion, ModelVersion.id == ContentItemEmbedding.model_version_id)
            .where(ContentItemEmbedding.content_item_id.in_(list(item_ids)),
                   ContentItemEmbedding.is_current == true(),
                   ContentItemEmbedding.embedding_role == role,
                   ModelVersion.encoder_name == encoder_name,
                   ModelVersion.encoder_revision == encoder_revision)
        ).all()
        return {item_id: np.asarray(vec, dtype=np.float32) for item_id, vec in rows}

    def current_clusters(self, creator_id: UUID) -> list[CreatorContentCluster]:
        return list(self.db.scalars(select(CreatorContentCluster).where(
            CreatorContentCluster.creator_id == creator_id,
            CreatorContentCluster.is_current == true(),
        ).order_by(CreatorContentCluster.share.desc(), CreatorContentCluster.label)))

    def current_representation_id(self, creator_id: UUID) -> UUID | None:
        return self.db.scalar(select(CreatorRepresentation.id).where(
            CreatorRepresentation.creator_id == creator_id,
            CreatorRepresentation.is_current == true(),
            CreatorRepresentation.embedding_role == "passage",
        ))

    def cluster_similarities(
        self, vector: np.ndarray, creator_ids: Sequence[UUID], *, role: str | None = None
    ) -> dict[UUID, list[tuple[str, float, float, list[str]]]]:
        """Exact cosine of one campaign vector against the current clusters of the given
        (eligible) creators: at most MAX_AREAS rows per creator, so no ANN is needed."""
        if not creator_ids:
            return {}
        distance = CreatorContentCluster.embedding.cosine_distance(vector.tolist())
        stmt = (select(CreatorContentCluster.creator_id, CreatorContentCluster.label,
                       CreatorContentCluster.share, (1 - distance).label("similarity"),
                       CreatorContentCluster.exemplar_item_ids)
                .where(CreatorContentCluster.creator_id.in_(list(creator_ids)),
                       CreatorContentCluster.is_current == true(),
                       CreatorContentCluster.label_source == "OUTPUT01"))
        if role:
            stmt = stmt.where(CreatorContentCluster.embedding_role == role)
        out: dict[UUID, list[tuple[str, float, float, list[str]]]] = {}
        for creator_id, label, share, sim, exemplars in self.db.execute(stmt):
            out.setdefault(creator_id, []).append(
                (label, float(share), float(sim), list(exemplars or [])))
        return out

    def review_sample(
        self, model_version_id: UUID, output_type: str = "OUTPUT01", *, below: float = 0.6,
        limit: int = 100,
    ) -> list[ContentItemPrediction]:
        """The review queue as a query: low-confidence current rows nobody has labelled."""
        labelled = select(ContentItemHumanLabel.content_item_id).where(
            ContentItemHumanLabel.is_current == true())
        return list(self.db.scalars(select(ContentItemPrediction).where(
            ContentItemPrediction.model_version_id == model_version_id,
            ContentItemPrediction.output_type == output_type,
            ContentItemPrediction.is_current == true(),
            ContentItemPrediction.status == "COMPLETED",
            ContentItemPrediction.label_score < below,
            ContentItemPrediction.content_item_id.not_in(labelled),
        ).order_by(ContentItemPrediction.label_score, ContentItemPrediction.id).limit(limit)))

    # ---- writes (no commits) ----------------------------------------------------------------

    def lock_creator(self, creator_id: UUID) -> None:
        self.db.execute(select(CreatorProfile.id).where(CreatorProfile.id == creator_id)
                        .with_for_update())

    def current_prediction(
        self, item_id: UUID, output_type: str, model_version_id: UUID
    ) -> ContentItemPrediction | None:
        return self.db.scalar(select(ContentItemPrediction).where(
            ContentItemPrediction.content_item_id == item_id,
            ContentItemPrediction.output_type == output_type,
            ContentItemPrediction.model_version_id == model_version_id,
            ContentItemPrediction.is_current == true()).with_for_update())

    def retire(self, row: Any) -> None:
        row.is_current = False
        self.db.flush()

    def add(self, row: Any) -> Any:
        self.db.add(row)
        self.db.flush()
        return row

    def current_embedding(
        self, item_id: UUID, model_version_id: UUID, role: str
    ) -> ContentItemEmbedding | None:
        return self.db.scalar(select(ContentItemEmbedding).where(
            ContentItemEmbedding.content_item_id == item_id,
            ContentItemEmbedding.model_version_id == model_version_id,
            ContentItemEmbedding.embedding_role == role,
            ContentItemEmbedding.is_current == true()).with_for_update())

    def current_label(
        self, item_id: UUID, field: str, input_hash: str
    ) -> ContentItemHumanLabel | None:
        return self.db.scalar(select(ContentItemHumanLabel).where(
            ContentItemHumanLabel.content_item_id == item_id,
            ContentItemHumanLabel.field == field,
            ContentItemHumanLabel.input_hash == input_hash,
            ContentItemHumanLabel.is_current == true()).with_for_update())

    def swap_clusters(self, creator_id: UUID, rows: Sequence[CreatorContentCluster]) -> None:
        """Retire the current set and insert the new one; the caller holds the creator lock."""
        self.db.execute(update(CreatorContentCluster).where(
            CreatorContentCluster.creator_id == creator_id,
            CreatorContentCluster.is_current == true()).values(is_current=False))
        self.db.flush()
        self.db.add_all(rows)
        self.db.flush()

    # ---- worker / retention coordination ----------------------------------------------------

    def hold_worker_lock(self) -> None:
        """Called by a worker at the start of a run (released when its session ends)."""
        self.db.execute(text("SELECT pg_advisory_lock_shared(:k)"), {"k": WORKER_LOCK_KEY})

    def release_worker_lock(self) -> None:
        self.db.execute(text("SELECT pg_advisory_unlock_shared(:k)"), {"k": WORKER_LOCK_KEY})

    def try_exclusive_worker_lock(self) -> bool:
        """Transaction-scoped; False while any worker holds the shared lock."""
        return bool(self.db.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"),
                                   {"k": WORKER_LOCK_KEY}))

    def try_watch_lock(self) -> bool:
        """Session-scoped and exclusive: one watching worker answers the queue at a time (two
        scheduled job runs that overlap must not take the same requests). False if another
        watcher holds it. Survives the commits made while closing requests."""
        return bool(self.db.scalar(text("SELECT pg_try_advisory_lock(:k)"),
                                   {"k": WATCH_LOCK_KEY}))

    def release_watch_lock(self) -> None:
        self.db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": WATCH_LOCK_KEY})

    # ---- retention --------------------------------------------------------------------------

    def prune(self, cutoff: datetime, *, apply: bool) -> dict[str, int]:
        """Rows that are no longer needed: predictions and embeddings that are not current and
        older than the cutoff, or belong to a model retired before the cutoff. Rows any human
        label points at, and Output01 rows a kept Output02 row depends on, are kept.
        Returns candidate counts (dry run) or deleted counts (apply)."""
        if apply:
            # New Output02 rows must not start depending on a row while it is being removed.
            self.db.execute(text("LOCK TABLE content_item_predictions IN SHARE ROW EXCLUSIVE "
                                 "MODE"))
        old = """(
            (NOT x.is_current AND x.{ts} < :cutoff)
            OR EXISTS (SELECT 1 FROM model_versions m WHERE m.id = x.model_version_id
                       AND m.status = 'retired' AND m.retired_at < :cutoff))"""
        pred_where = old.format(ts="predicted_at") + """
            AND NOT EXISTS (SELECT 1 FROM content_item_human_labels h
                            WHERE h.prediction_id = x.id)"""
        dependent = """NOT EXISTS (SELECT 1 FROM content_item_predictions d
                            WHERE d.dependency_prediction_id = x.id AND NOT ({inner}))"""
        inner = pred_where.replace("x.", "d.")
        statements = {
            "content_item_predictions_commercial": (
                "content_item_predictions x",
                f"x.output_type = 'COMMERCIAL_INTENT' AND {pred_where}"),
            "content_item_predictions_language": (
                "content_item_predictions x", f"x.output_type = 'LANGUAGE' AND {pred_where}"),
            "content_item_predictions_output01": (
                "content_item_predictions x",
                f"x.output_type = 'OUTPUT01' AND {pred_where} AND "
                + dependent.format(inner=inner)),
            "content_item_embeddings": ("content_item_embeddings x",
                                        old.format(ts="created_at")),
        }
        counts = {}
        for name, (table, where) in statements.items():
            verb = "DELETE FROM" if apply else "SELECT count(*) FROM"
            result = self.db.execute(text(f"{verb} {table} WHERE {where}"), {"cutoff": cutoff})
            counts[name] = result.rowcount if apply else int(result.scalar_one())
        self.db.flush()
        return counts
