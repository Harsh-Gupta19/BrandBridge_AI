"""Output01 SQL only; inserts skip conflicts, never commit or mutate history.

Callers pass the model-version text and hex input hashes; this layer resolves them to the
registry UUID and 32-byte hashes the tables store.
"""

from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.creator_content_item import CreatorContentItem
from app.models.output01_storage import (
    ContentItemHumanLabel,
    ContentItemPrediction,
    ContentModelVersion,
    hash_bytes,
    hash_hex,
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

    # -- registry -------------------------------------------------------------------------
    def model(self, version):
        return self.db.scalar(
            sa.select(ContentModelVersion).where(ContentModelVersion.model_version == version)
        )

    def model_id(self, version):
        return self.db.scalar(
            sa.select(ContentModelVersion.id).where(ContentModelVersion.model_version == version)
        )

    def add_model(self, values):
        return self.db.execute(
            insert(ContentModelVersion)
            .values(id=uuid4(), **values, status="candidate")
            .on_conflict_do_nothing(index_elements=["model_version"])
            .returning(ContentModelVersion.id)
        ).scalar_one_or_none()

    def lock_task(self, task):
        self.db.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:task,0))"),
            {"task": "output01-registry:" + task},
        )

    def retire_active(self, task):
        self.db.execute(
            sa.update(ContentModelVersion)
            .where(ContentModelVersion.task == task, ContentModelVersion.status == "active")
            .values(status="retired", retired_at=sa.func.now())
        )

    def activate(self, version, *, approved_by, validation_report_uri):
        self.db.execute(
            sa.update(ContentModelVersion)
            .where(ContentModelVersion.model_version == version)
            .values(
                status="active",
                activated_at=sa.func.now(),
                retired_at=None,
                approved_by=approved_by,
                approved_at=sa.func.now(),
                validation_report_uri=validation_report_uri,
            )
        )

    # -- predictions -------------------------------------------------------------------------
    def saved_revisions(self, version, item_ids):
        model_id = self.model_id(version)
        return {
            (item, hash_hex(raw))
            for item, raw in self.db.execute(
                sa.select(
                    ContentItemPrediction.content_item_id, ContentItemPrediction.input_sha256
                ).where(
                    ContentItemPrediction.model_version_id == model_id,
                    ContentItemPrediction.content_item_id.in_(item_ids),
                )
            )
        }

    def human_revisions(self, item_ids):
        return [
            (item, hash_hex(raw))
            for item, raw in self.db.execute(
                sa.select(
                    ContentItemHumanLabel.content_item_id, ContentItemHumanLabel.input_sha256
                ).where(ContentItemHumanLabel.content_item_id.in_(item_ids))
            )
        ]

    def insert_predictions_many(self, values):
        if not values:
            return {}
        rows = self.db.execute(
            insert(ContentItemPrediction)
            .values(values)
            .on_conflict_do_nothing(
                index_elements=["content_item_id", "model_version_id", "input_sha256"]
            )
            .returning(
                ContentItemPrediction.id,
                ContentItemPrediction.content_item_id,
                ContentItemPrediction.input_sha256,
            )
        )
        return {(row.content_item_id, hash_hex(row.input_sha256)): row.id for row in rows}

    def insert_prediction(self, values):
        return self.db.execute(
            insert(ContentItemPrediction)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["content_item_id", "model_version_id", "input_sha256"]
            )
            .returning(ContentItemPrediction.id)
        ).scalar_one_or_none()

    def content(self, item):
        return self.db.get(CreatorContentItem, item)

    def prediction(self, prediction_id):
        return self.db.get(ContentItemPrediction, prediction_id)

    def current_prediction(self, item, version, input_hash):
        return self.db.execute(
            sa.select(ContentItemPrediction)
            .join(ContentModelVersion, ContentItemPrediction.model_version_id == ContentModelVersion.id)
            .where(
                ContentItemPrediction.content_item_id == item,
                ContentModelVersion.model_version == version,
                ContentItemPrediction.input_sha256 == hash_bytes(input_hash),
            )
        ).scalar_one_or_none()

    def effective_prediction(self, item, input_hash, task="output01_caption"):
        return self.db.execute(
            sa.select(ContentItemPrediction)
            .join(ContentModelVersion, ContentItemPrediction.model_version_id == ContentModelVersion.id)
            .where(
                ContentItemPrediction.content_item_id == item,
                ContentItemPrediction.input_sha256 == hash_bytes(input_hash),
                ContentModelVersion.task == task,
                ContentModelVersion.status == "active",
            )
        ).scalar_one_or_none()

    def has_predictions(self, version):
        model_id = self.model_id(version)
        return model_id is not None and bool(
            self.db.scalar(
                sa.select(
                    sa.exists().where(ContentItemPrediction.model_version_id == model_id)
                )
            )
        )

    def predictions_for(self, version, item_ids=None):
        model_id = self.model_id(version)
        query = sa.select(ContentItemPrediction).where(
            ContentItemPrediction.model_version_id == model_id
        )
        if item_ids is not None:
            query = query.where(ContentItemPrediction.content_item_id.in_(item_ids))
        return list(self.db.scalars(query))

    # -- human labels ------------------------------------------------------------------------
    def prior_human(self, item, input_hash):
        return self.db.scalar(
            sa.select(
                sa.exists().where(
                    ContentItemHumanLabel.content_item_id == item,
                    ContentItemHumanLabel.input_sha256.is_distinct_from(hash_bytes(input_hash)),
                )
            )
        )

    def latest_human(self, item, head, input_hash):
        h = sa.orm.aliased(ContentItemHumanLabel)
        return self.db.execute(
            sa.select(ContentItemHumanLabel).where(
                ContentItemHumanLabel.content_item_id == item,
                ContentItemHumanLabel.head == head,
                ContentItemHumanLabel.input_sha256 == hash_bytes(input_hash),
                ~sa.exists(sa.select(h.id).where(h.supersedes_id == ContentItemHumanLabel.id)),
            )
        ).scalar_one_or_none()

    def append_human(self, values):
        values = dict(values)
        if "input_hash" in values:
            values["input_sha256"] = hash_bytes(values.pop("input_hash"))
        row = ContentItemHumanLabel(**values)
        self.db.add(row)
        self.db.flush()
        return row
