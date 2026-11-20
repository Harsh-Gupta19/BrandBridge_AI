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

    def account_content_ids(self, account_id):
        return list(
            self.db.scalars(
                sa.select(CreatorContentItem.id).where(
                    CreatorContentItem.social_account_id == account_id
                )
            )
        )

    def items_with_platform(self, ids, *, allowed_creators, excluded_posts):
        from app.models.social_account import SocialAccount

        return list(
            self.db.execute(
                sa.select(CreatorContentItem, SocialAccount.platform)
                .join(SocialAccount, CreatorContentItem.social_account_id == SocialAccount.id)
                .where(
                    CreatorContentItem.id.in_(ids),
                    CreatorContentItem.creator_id.in_(allowed_creators),
                    CreatorContentItem.id.not_in(excluded_posts),
                    sa.func.coalesce(
                        CreatorContentItem.metrics_json["output01_shadow_role"].astext, "pool"
                    )
                    == "pool",
                )
                .order_by(CreatorContentItem.id)
            )
        )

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

    def saved_revisions(self, version, item_ids):
        return set(
            self.db.execute(
                sa.select(
                    ContentItemPrediction.content_item_id, ContentItemPrediction.input_hash
                ).where(
                    ContentItemPrediction.model_version == version,
                    ContentItemPrediction.content_item_id.in_(item_ids),
                )
            ).all()
        )

    def human_revisions(self, item_ids):
        return list(
            self.db.execute(
                sa.select(
                    ContentItemHumanLabel.content_item_id, ContentItemHumanLabel.input_hash
                ).where(ContentItemHumanLabel.content_item_id.in_(item_ids))
            )
        )

    def insert_predictions_many(self, values):
        if not values:
            return {}
        rows = self.db.execute(
            insert(ContentItemPrediction)
            .values(values)
            .on_conflict_do_nothing(
                index_elements=["content_item_id", "model_version", "input_hash"]
            )
            .returning(
                ContentItemPrediction.id,
                ContentItemPrediction.content_item_id,
                ContentItemPrediction.input_hash,
            )
        )
        return {(row.content_item_id, row.input_hash): row.id for row in rows}

    def insert_embeddings_many(self, values):
        if not values:
            return 0
        return len(
            list(
                self.db.scalars(
                    insert(ContentItemEmbedding)
                    .values(values)
                    .on_conflict_do_nothing(
                        index_elements=["content_item_id", "encoder_revision", "input_hash"]
                    )
                    .returning(ContentItemEmbedding.id)
                )
            )
        )

    def queue_many(self, values):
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

    def insert_prediction(self, values):
        return self.db.execute(
            insert(ContentItemPrediction)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["content_item_id", "model_version", "input_hash"]
            )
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

    def content(self, item):
        return self.db.get(CreatorContentItem, item)

    def prediction(self, prediction_id):
        return self.db.get(ContentItemPrediction, prediction_id)

    def current_prediction(self, item, version, input_hash):
        return self.db.execute(
            sa.select(ContentItemPrediction).where(
                ContentItemPrediction.content_item_id == item,
                ContentItemPrediction.model_version == version,
                ContentItemPrediction.input_hash == input_hash,
            )
        ).scalar_one_or_none()

    def prior_human(self, item, input_hash):
        return self.db.scalar(
            sa.select(
                sa.exists().where(
                    ContentItemHumanLabel.content_item_id == item,
                    ContentItemHumanLabel.input_hash.is_distinct_from(input_hash),
                )
            )
        )

    def latest_human(self, item, head, input_hash):
        h = sa.orm.aliased(ContentItemHumanLabel)
        return self.db.execute(
            sa.select(ContentItemHumanLabel).where(
                ContentItemHumanLabel.content_item_id == item,
                ContentItemHumanLabel.head == head,
                ContentItemHumanLabel.input_hash == input_hash,
                ~sa.exists(sa.select(h.id).where(h.supersedes_id == ContentItemHumanLabel.id)),
            )
        ).scalar_one_or_none()

    def append_human(self, values):
        row = ContentItemHumanLabel(**values)
        self.db.add(row)
        self.db.flush()
        return row

    def effective_prediction(self, item, input_hash, task="output01_caption"):
        return self.db.execute(
            sa.select(ContentItemPrediction)
            .join(
                MLModelVersion, ContentItemPrediction.model_version == MLModelVersion.model_version
            )
            .where(
                ContentItemPrediction.content_item_id == item,
                ContentItemPrediction.input_hash == input_hash,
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

    def pending_candidates(self, version, item_ids=None):
        return list(
            self.db.execute(
                sa.select(ContentItemPrediction).where(
                    ContentItemPrediction.model_version == version,
                    sa.true()
                    if item_ids is None
                    else ContentItemPrediction.content_item_id.in_(item_ids),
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

    def resolve_queue(self, prediction_id, label_id):
        self.db.execute(
            sa.update(ContentItemReviewQueue)
            .where(
                ContentItemReviewQueue.prediction_id == prediction_id,
                ContentItemReviewQueue.status == "pending",
            )
            .values(status="done", resolved_by_label_id=label_id, resolved_at=sa.func.now())
        )
