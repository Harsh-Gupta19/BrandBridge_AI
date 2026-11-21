"""SQL for the local `research` schema (corpus embeddings, Output01 review queue).

Every method is a no-op or returns nothing when the research tables are absent (product and
Supabase), so product code paths never depend on research storage.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.models.output01_storage import ContentItemPrediction, hash_bytes
from app.models.research import ContentItemEmbedding, ContentItemReviewQueue


class ResearchRepository:
    def __init__(self, db):
        self.db = db
        self._available = None

    def available(self) -> bool:
        if self._available is None:
            bind = self.db.get_bind()
            self._available = bind.dialect.name == "postgresql" and bool(
                self.db.scalar(
                    sa.text("SELECT to_regclass('research.content_item_embeddings') IS NOT NULL")
                )
            )
        return self._available

    # -- embeddings --------------------------------------------------------------------------
    def insert_embeddings_many(self, values):
        if not values or not self.available():
            return 0
        rows = []
        for value in values:
            row = dict(value)
            if "input_hash" in row:
                row["input_sha256"] = hash_bytes(row.pop("input_hash"))
            rows.append(row)
        return len(
            list(
                self.db.scalars(
                    insert(ContentItemEmbedding)
                    .values(rows)
                    .on_conflict_do_nothing(
                        index_elements=["content_item_id", "model_version_id", "input_sha256"]
                    )
                    .returning(ContentItemEmbedding.id)
                )
            )
        )

    def embeddings(self, ids, model_version_id):
        """{(content_item_id, hex hash): embedding row} for the given Output01 model."""
        if not self.available():
            return {}
        return {
            (r.content_item_id, r.input_hash): r
            for r in self.db.scalars(
                sa.select(ContentItemEmbedding).where(
                    ContentItemEmbedding.content_item_id.in_(ids),
                    ContentItemEmbedding.model_version_id == model_version_id,
                )
            )
        }

    # -- review queue ------------------------------------------------------------------------
    def pending_candidates(self, model_version_id, item_ids=None):
        if not self.available():
            return []
        query = sa.select(ContentItemPrediction).where(
            ContentItemPrediction.model_version_id == model_version_id,
            ~sa.exists(
                sa.select(ContentItemReviewQueue.id).where(
                    ContentItemReviewQueue.prediction_id == ContentItemPrediction.id
                )
            ),
        )
        if item_ids is not None:
            query = query.where(ContentItemPrediction.content_item_id.in_(item_ids))
        return list(self.db.scalars(query))

    def queue_many(self, values):
        if not values or not self.available():
            return 0
        inserted = 0
        for offset in range(0, len(values), 500):
            inserted += len(
                list(
                    self.db.scalars(
                        insert(ContentItemReviewQueue)
                        .values(values[offset : offset + 500])
                        .on_conflict_do_nothing(index_elements=["prediction_id"])
                        .returning(ContentItemReviewQueue.id)
                    )
                )
            )
        return inserted

    def resolve_queue(self, prediction_id, label_id):
        if not self.available():
            return
        self.db.execute(
            sa.update(ContentItemReviewQueue)
            .where(
                ContentItemReviewQueue.prediction_id == prediction_id,
                ContentItemReviewQueue.status == "pending",
            )
            .values(status="done", resolved_by_label_id=label_id, resolved_at=sa.func.now())
        )

    def queue_rows(self, model_version_id, status="pending"):
        if not self.available():
            return []
        return list(
            self.db.execute(
                sa.select(ContentItemReviewQueue, ContentItemPrediction)
                .join(
                    ContentItemPrediction,
                    ContentItemPrediction.id == ContentItemReviewQueue.prediction_id,
                )
                .where(
                    ContentItemPrediction.model_version_id == model_version_id,
                    ContentItemReviewQueue.status == status,
                )
            )
        )
