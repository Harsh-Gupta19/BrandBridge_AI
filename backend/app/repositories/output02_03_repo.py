"""Auxiliary prediction SQL only; transaction ownership stays in the service.

Callers pass model-version text and hex hashes; this layer maps them to UUIDs and bytes.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from app.models.creator_content_item import CreatorContentItem
from app.models.output01_storage import (
    ContentItemHumanLabel,
    ContentItemPrediction,
    ContentModelVersion,
    hash_bytes,
    hash_hex,
)
from app.models.output02_03_storage import CommercialIntentPrediction, LanguagePredictionRecord
from app.models.social_account import SocialAccount

TABLES = {"02": CommercialIntentPrediction, "03": LanguagePredictionRecord}


class AuxiliaryRepository:
    def __init__(self, db):
        self.db = db

    def model_id(self, version):
        return self.db.scalar(
            sa.select(ContentModelVersion.id).where(ContentModelVersion.model_version == version)
        )

    def saved(self, output, version, ids):
        table = TABLES[output]
        return {
            (item, hash_hex(raw))
            for item, raw in self.db.execute(
                sa.select(table.content_item_id, table.input_sha256).where(
                    table.model_version_id == self.model_id(version), table.content_item_id.in_(ids)
                )
            )
        }

    def dependencies(self, ids, version):
        """Output01 rows of the given model, keyed by (content_item_id, hex hash)."""
        rows = self.db.scalars(
            sa.select(ContentItemPrediction).where(
                ContentItemPrediction.content_item_id.in_(ids),
                ContentItemPrediction.model_version_id == self.model_id(version),
            )
        )
        return {(r.content_item_id, r.input_hash): r for r in rows}

    def insert_many(self, output, values):
        table = TABLES[output]
        return (
            list(
                self.db.execute(
                    insert(table)
                    .values(values)
                    .on_conflict_do_nothing(
                        index_elements=["content_item_id", "model_version_id", "input_sha256"]
                    )
                    .returning(table.id)
                ).scalars()
            )
            if values
            else []
        )

    def locked_items(self, ids):
        return {
            r.id: r
            for r in self.db.scalars(
                sa.select(CreatorContentItem)
                .where(CreatorContentItem.id.in_(ids))
                .order_by(CreatorContentItem.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }

    def model(self, version):
        return self.db.scalar(
            sa.select(ContentModelVersion).where(ContentModelVersion.model_version == version)
        )

    def metadata_page(self, cursor, batch_size, platform=None):
        query = sa.select(
            CreatorContentItem.id,
            CreatorContentItem.creator_id,
            SocialAccount.platform,
            CreatorContentItem.metrics_json["output01_shadow_role"].astext.label("role"),
        ).join(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
        if cursor is not None:
            query = query.where(CreatorContentItem.id > cursor)
        if platform:
            query = query.where(SocialAccount.platform == platform)
        return list(self.db.execute(query.order_by(CreatorContentItem.id).limit(batch_size)))

    def current(self, output, item, version, input_hash):
        table = TABLES[output]
        return self.db.scalar(
            sa.select(table).where(
                table.content_item_id == item,
                table.model_version_id == self.model_id(version),
                table.input_sha256 == hash_bytes(input_hash),
            )
        )

    def prediction(self, output, identity):
        return self.db.get(TABLES[output], identity)

    def latest_human(self, item, head, input_hash):
        h = sa.orm.aliased(ContentItemHumanLabel)
        return self.db.scalar(
            sa.select(ContentItemHumanLabel).where(
                ContentItemHumanLabel.content_item_id == item,
                ContentItemHumanLabel.head == head,
                ContentItemHumanLabel.input_sha256 == hash_bytes(input_hash),
                ~sa.exists(sa.select(h.id).where(h.supersedes_id == ContentItemHumanLabel.id)),
            )
        )

    def append_human(self, values):
        values = dict(values)
        if "input_hash" in values:
            values["input_sha256"] = hash_bytes(values.pop("input_hash"))
        row = ContentItemHumanLabel(**values)
        self.db.add(row)
        self.db.flush()
        return row

    def schema_head(self):
        return self.db.scalar(sa.text("SELECT version_num FROM alembic_version"))

    def count_predictions(self, output, version):
        table = TABLES[output]
        return self.db.scalar(
            sa.select(sa.func.count())
            .select_from(table)
            .where(table.model_version_id == self.model_id(version))
        )

    def identity_metadata(self):
        return list(
            self.db.execute(
                sa.select(
                    CreatorContentItem.id,
                    CreatorContentItem.creator_id,
                    CreatorContentItem.metrics_json["output01_shadow_role"].astext.label("role"),
                )
            )
        )

    def prediction_ids(self, output, version):
        table = TABLES[output]
        return list(
            self.db.scalars(
                sa.select(table.content_item_id).where(
                    table.model_version_id == self.model_id(version)
                )
            )
        )

    def rows_for_ids(self, output, version, ids):
        table = TABLES[output]
        return {
            (r.content_item_id, r.input_hash): r
            for r in self.db.scalars(
                sa.select(table).where(
                    table.model_version_id == self.model_id(version),
                    table.content_item_id.in_(ids),
                )
            )
        }

    def source_rows(self, ids):
        return list(
            self.db.execute(
                sa.select(CreatorContentItem, SocialAccount.platform)
                .outerjoin(SocialAccount, SocialAccount.id == CreatorContentItem.social_account_id)
                .where(CreatorContentItem.id.in_(ids))
                .order_by(CreatorContentItem.id)
            )
        )

    def source_fingerprints(self):
        result = {}
        for table in ("creator_content_items", "creator_profiles"):
            row = (
                self.db.execute(
                    sa.text(
                        "SELECT count(*) AS n,md5(string_agg(md5(t::text),'' ORDER BY id)) AS fingerprint FROM "
                        + table
                        + " t"
                    )
                )
                .mappings()
                .one()
            )
            result[table] = dict(row)
        return result
