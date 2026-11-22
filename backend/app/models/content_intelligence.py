"""Database mappings for the content-intelligence tables (migration 0015).

Every row hangs off one post through the composite key (content_item_id, creator_id), which
cascades: deleting a post or a creator removes its predictions, embeddings and labels.
A model version with stored outputs cannot be deleted (RESTRICT); retire it instead.
Rows are history: the content_history_guard trigger lets only is_current change (true -> false).
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

EMBED_DIM = 384
OUTPUT_TYPES = ("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE")
LABEL_FIELDS = (
    "CATEGORY", "SUBCATEGORY", "SUBJECT_TAGS", "EDITORIAL_FORMAT", "INTENT",
    "COMMERCIAL_INTENT", "LANGUAGE_GROUP", "SCRIPT",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _item_fk(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["content_item_id", "creator_id"],
        ["creator_content_items.id", "creator_content_items.creator_id"],
        ondelete="CASCADE", name=name,
    )


def _model_fk(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["model_version_id"], ["model_versions.id"],
                                   ondelete="RESTRICT", name=name)


class _ItemRow:
    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    content_item_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    creator_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    is_current: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("true"), default=True
    )


class ContentItemPrediction(_ItemRow, Base):
    """One current row per (post, output_type, model version).

    OUTPUT01:          label = category id, sublabel = subcategory id, result = {"category_top3",
                       "subcategory_score", "subject_tags": [{id, score}], "editorial_formats":
                       [{id, score}] (max 2), "intent": {id, score}, "head_execution_status",
                       "truncated", "original_token_count", "review_flags"}; GATED rows have
                       label 'unclear'.
    COMMERCIAL_INTENT: label = commercial intent id, label_score = score, result =
                       {"confidence_band", "sponsored_candidate", "needs_review",
                       "probabilities": {4 ids}}; dependency_prediction_id = the Output01 row
                       whose caption vector was used.
    LANGUAGE:          label = language group id, sublabel = script, result = {"iso_codes",
                       "label_source", "script_shares", "review_reason"}.
    """

    __tablename__ = "content_item_predictions"

    model_version_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    output_type: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    taxonomy_version: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    input_hash: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    label: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    label_score: Mapped[Decimal | None] = mapped_column(sa.Numeric(5, 4), nullable=True)
    sublabel: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    result: Mapped[dict[str, Any]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'{}'"), default=dict
    )
    decided_by: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'MODEL'"), default="MODEL"
    )
    rule_name: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    error_code: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    dependency_prediction_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True), nullable=True
    )
    predicted_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.CheckConstraint(_in("output_type", OUTPUT_TYPES), name="ck_item_pred_output_type"),
        sa.CheckConstraint("status IN ('COMPLETED', 'GATED', 'FAILED')",
                           name="ck_item_pred_status"),
        sa.CheckConstraint("decided_by IN ('MODEL', 'RULE', 'MODEL_RULE', 'GATE_DEFAULT')",
                           name="ck_item_pred_decided_by"),
        sa.CheckConstraint("label_score IS NULL OR (label_score >= 0 AND label_score <= 1)",
                           name="ck_item_pred_score"),
        sa.CheckConstraint("status <> 'COMPLETED' OR label IS NOT NULL",
                           name="ck_item_pred_completed_label"),
        sa.CheckConstraint("status = 'FAILED' OR input_hash IS NOT NULL",
                           name="ck_item_pred_input_hash"),
        sa.CheckConstraint("status <> 'GATED' OR output_type <> 'OUTPUT01' OR label = 'unclear'",
                           name="ck_item_pred_gated_unclear"),
        sa.CheckConstraint(
            "output_type <> 'COMMERCIAL_INTENT' OR status <> 'COMPLETED' "
            "OR dependency_prediction_id IS NOT NULL", name="ck_item_pred_dependency"),
        _item_fk("fk_item_pred_item"),
        _model_fk("fk_item_pred_model"),
        sa.ForeignKeyConstraint(["dependency_prediction_id"], ["content_item_predictions.id"],
                                name="fk_item_pred_dependency"),
        sa.Index("uq_item_pred_current", "content_item_id", "output_type", "model_version_id",
                 unique=True, postgresql_where=sa.text("is_current = true")),
        sa.Index("ix_item_pred_creator", "creator_id", "output_type", "model_version_id",
                 postgresql_where=sa.text("is_current = true")),
        sa.Index("ix_item_pred_review", "output_type", "label_score",
                 postgresql_where=sa.text("is_current = true AND status = 'COMPLETED'")),
        sa.Index("ix_item_pred_model", "model_version_id"),
        sa.Index("ix_item_pred_dependency", "dependency_prediction_id"),
    )


class ContentItemEmbedding(_ItemRow, Base):
    """A post vector with its E5 role. Output01 uses 'query'; clusters may use 'passage'."""

    __tablename__ = "content_item_embeddings"

    model_version_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    embedding_role: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    input_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.CheckConstraint("embedding_role IN ('query', 'passage')", name="ck_item_emb_role"),
        _item_fk("fk_item_emb_item"),
        _model_fk("fk_item_emb_model"),
        sa.Index("uq_item_emb_current", "content_item_id", "model_version_id", "embedding_role",
                 unique=True, postgresql_where=sa.text("is_current = true")),
        sa.Index("ix_item_emb_creator", "creator_id", "model_version_id", "embedding_role",
                 postgresql_where=sa.text("is_current = true")),
        sa.Index("ix_item_emb_model", "model_version_id"),
        sa.Index("ix_item_emb_vec", "embedding", postgresql_using="hnsw",
                 postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class ContentItemHumanLabel(_ItemRow, Base):
    """A person's correction of one field for one caption revision (input_hash).

    The newest current row per (post, field, caption revision) wins. source = CREATOR (the
    creator fixed their own post) or REVIEWER (team check). No role check is enforced here.
    """

    __tablename__ = "content_item_human_labels"

    prediction_id: Mapped[UUID | None] = mapped_column(PostgresUUID(as_uuid=True), nullable=True)
    input_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    field: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    value: Mapped[Any] = mapped_column(JSONB(), nullable=False)
    taxonomy_version: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    source: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    labelled_by: Mapped[UUID | None] = mapped_column(PostgresUUID(as_uuid=True), nullable=True)
    note: Mapped[str | None] = mapped_column(sa.String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.CheckConstraint(_in("field", LABEL_FIELDS), name="ck_item_label_field"),
        sa.CheckConstraint("source IN ('CREATOR', 'REVIEWER')", name="ck_item_label_source"),
        _item_fk("fk_item_label_item"),
        sa.ForeignKeyConstraint(["prediction_id"], ["content_item_predictions.id"],
                                ondelete="SET NULL", name="fk_item_label_prediction"),
        sa.ForeignKeyConstraint(["labelled_by"], ["users.id"], ondelete="SET NULL",
                                name="fk_item_label_user"),
        sa.Index("uq_item_label_current", "content_item_id", "field", "input_hash", unique=True,
                 postgresql_where=sa.text("is_current = true")),
        sa.Index("ix_item_label_creator", "creator_id",
                 postgresql_where=sa.text("is_current = true")),
        sa.Index("ix_item_label_prediction", "prediction_id"),
    )
