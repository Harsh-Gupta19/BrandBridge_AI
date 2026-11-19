"""Output01 SQL only; inserts skip conflicts, never commit or mutate history."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.output01_storage import (
    ContentItemEmbedding,
    ContentItemHumanLabel,
    ContentItemPrediction,
    ContentItemReviewQueue,
    CreatorContentAnalysis,
    MLModelVersion,
)


class Output01StorageRepository:
    def __init__(self, db: Session):
        self.db = db

    def model(self, version):
        return self.db.get(MLModelVersion, version)

    def add_model(self, values):
        return self.db.execute(
            insert(MLModelVersion)
            .values(**values, status="candidate")
            .on_conflict_do_nothing(index_elements=["model_version"])
            .returning(MLModelVersion.model_version)
        ).scalar_one_or_none()

    def lock_task(self, task):
        self.db.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:task,0))"),
            {"task": "output01-registry:" + task},
        )

    def retire_active(self, task):
        self.db.execute(
            sa.update(MLModelVersion)
            .where(MLModelVersion.task == task, MLModelVersion.status == "active")
            .values(status="retired", retired_at=sa.func.now())
        )

    def activate(self, version):
        self.db.execute(
            sa.update(MLModelVersion)
            .where(MLModelVersion.model_version == version)
            .values(status="active", activated_at=sa.func.now(), retired_at=None)
        )

    def insert_prediction(self, values):
        return self.db.execute(
            insert(ContentItemPrediction)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["content_item_id", "model_version"])
            .returning(ContentItemPrediction.id)
        ).scalar_one_or_none()

    def insert_embedding(self, values):
        return self.db.execute(
            insert(ContentItemEmbedding)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["content_item_id", "encoder_revision", "input_hash"]
            )
            .returning(ContentItemEmbedding.id)
        ).scalar_one_or_none()

    def latest_human(self, item, head):
        h = sa.orm.aliased(ContentItemHumanLabel)
        return self.db.execute(
            sa.select(ContentItemHumanLabel).where(
                ContentItemHumanLabel.content_item_id == item,
                ContentItemHumanLabel.head == head,
                ~sa.exists(sa.select(h.id).where(h.supersedes_id == ContentItemHumanLabel.id)),
            )
        ).scalar_one_or_none()

    def append_human(self, values):
        row = ContentItemHumanLabel(**values)
        self.db.add(row)
        self.db.flush()
        return row

    def effective_prediction(self, item, task="output01_caption"):
        return self.db.execute(
            sa.select(ContentItemPrediction)
            .join(
                MLModelVersion, ContentItemPrediction.model_version == MLModelVersion.model_version
            )
            .where(
                ContentItemPrediction.content_item_id == item,
                MLModelVersion.task == task,
                MLModelVersion.status == "active",
            )
        ).scalar_one_or_none()

    def prediction_rows(self, creator, version):
        return list(
            self.db.execute(
                sa.select(ContentItemPrediction)
                .join(
                    CreatorContentItem,
                    ContentItemPrediction.content_item_id == CreatorContentItem.id,
                )
                .where(
                    CreatorContentItem.creator_id == creator,
                    ContentItemPrediction.model_version == version,
                )
            ).scalars()
        )

    def save_analysis(self, values):
        row = self.db.execute(
            sa.select(CreatorContentAnalysis)
            .where(
                CreatorContentAnalysis.creator_profile_id == values["creator_profile_id"],
                CreatorContentAnalysis.model_version == values["model_version"],
            )
            .with_for_update()
        ).scalar_one_or_none()
        if row is None:
            row = CreatorContentAnalysis(**values)
            self.db.add(row)
        else:
            for key, value in values.items():
                setattr(row, key, value)
            row.computed_at = sa.func.now()
        self.db.flush()
        self.db.refresh(row)
        return row

    def analysis(self, creator, version):
        return self.db.execute(
            sa.select(CreatorContentAnalysis).where(
                CreatorContentAnalysis.creator_profile_id == creator,
                CreatorContentAnalysis.model_version == version,
            )
        ).scalar_one_or_none()

    def pending_candidates(self, version):
        return list(
            self.db.execute(
                sa.select(ContentItemPrediction).where(
                    ContentItemPrediction.model_version == version,
                    ~sa.exists(
                        sa.select(ContentItemReviewQueue.id).where(
                            ContentItemReviewQueue.prediction_id == ContentItemPrediction.id
                        )
                    ),
                )
            ).scalars()
        )

    def queue(self, values):
        return self.db.execute(
            insert(ContentItemReviewQueue)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["prediction_id"])
            .returning(ContentItemReviewQueue.id)
        ).scalar_one_or_none()

    def resolve_queue(self, item, version, label_id):
        q = sa.select(ContentItemPrediction.id).where(ContentItemPrediction.content_item_id == item)
        if version is not None:
            q = q.where(ContentItemPrediction.model_version == version)
        self.db.execute(
            sa.update(ContentItemReviewQueue)
            .where(
                ContentItemReviewQueue.prediction_id.in_(q),
                ContentItemReviewQueue.status == "pending",
            )
            .values(status="done", resolved_by_label_id=label_id, resolved_at=sa.func.now())
        )
