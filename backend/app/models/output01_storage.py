"""Additive Output01 history; never replaces marketplace/source profile fields."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def uid():
    return mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)


def created():
    return mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def js(default):
    return mapped_column(JSONB, nullable=False, server_default=sa.text("'" + default + "'"))


def item_fk():
    return mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("creator_content_items.id", ondelete="RESTRICT"),
        nullable=False,
    )


def version_fk():
    return mapped_column(
        sa.String(512),
        sa.ForeignKey("ml_model_versions.model_version", ondelete="RESTRICT"),
        nullable=False,
    )


class MLModelVersion(Base):
    __tablename__ = "ml_model_versions"
    model_version: Mapped[str] = mapped_column(sa.String(512), primary_key=True)
    task: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'candidate'")
    )
    taxonomy_version: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    preprocessing_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    output_schema_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    encoder_id: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    encoder_revision: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    manifest_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    storage_uri: Mapped[str] = mapped_column(sa.Text, nullable=False)
    unavailable_tag_ids: Mapped[list[str]] = js("[]")
    metrics_json: Mapped[dict[str, Any]] = js("{}")
    created_at: Mapped[datetime] = created()
    activated_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('candidate','active','retired')", name="ck_ml_registry_status"
        ),
        sa.CheckConstraint("manifest_hash ~ '^[0-9a-f]{64}$'", name="ck_ml_manifest_hash"),
        sa.CheckConstraint(
            "NOT(task='output02_commercial_intent' AND status='active' AND metrics_json->>'validation_status'='not_human_reviewed')",
            name="ck_ml_commercial_activation_review",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(unavailable_tag_ids)='array'", name="ck_ml_unavailable_array"
        ),
        sa.Index(
            "uq_ml_active_task", "task", unique=True, postgresql_where=sa.text("status = 'active'")
        ),
    )


class ContentItemPrediction(Base):
    __tablename__ = "content_item_predictions"
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    model_version: Mapped[str] = version_fk()
    input_index: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.String(80))
    gate_reason: Mapped[str | None] = mapped_column(sa.String(160))
    head_execution_status: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    category_id: Mapped[str | None] = mapped_column(sa.String(120))
    category_score: Mapped[float | None] = mapped_column(sa.Float)
    category_top3: Mapped[list] = js("[]")
    subcategory_id: Mapped[str | None] = mapped_column(sa.String(240))
    subcategory_score: Mapped[float | None] = mapped_column(sa.Float)
    subject_tags: Mapped[list] = js("[]")
    editorial_format: Mapped[list] = js("[]")
    intent_id: Mapped[str | None] = mapped_column(sa.String(80))
    intent_score: Mapped[float | None] = mapped_column(sa.Float)
    truncated: Mapped[bool | None] = mapped_column(sa.Boolean)
    original_token_count: Mapped[int | None] = mapped_column(sa.Integer)
    review_flags: Mapped[list] = js("[]")
    input_hash: Mapped[str | None] = mapped_column(sa.String(64))
    predicted_at: Mapped[datetime] = created()
    __table_args__ = (
        sa.UniqueConstraint(
            "content_item_id",
            "model_version",
            "input_hash",
            name="uq_content_prediction_input",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint("status IN ('completed','gated','failed')", name="ck_prediction_status"),
        sa.CheckConstraint(
            "input_index >= 0 AND (original_token_count IS NULL OR original_token_count >= 0)",
            name="ck_prediction_counts",
        ),
        sa.CheckConstraint(
            "input_hash IS NULL OR input_hash ~ '^[0-9a-f]{64}$'", name="ck_prediction_hash"
        ),
        sa.CheckConstraint(
            "category_score BETWEEN 0 AND 1 AND subcategory_score BETWEEN 0 AND 1 AND intent_score BETWEEN 0 AND 1",
            name="ck_prediction_scores",
        ),
        sa.CheckConstraint(
            "output01_scored_labels_valid(category_top3,3) AND output01_scored_labels_valid(subject_tags,NULL) AND output01_scored_labels_valid(editorial_format,2)",
            name="ck_prediction_label_lists",
        ),
        sa.CheckConstraint(
            "(status='completed' AND category_id IS NOT NULL AND category_score IS NOT NULL AND subcategory_id IS NOT NULL AND subcategory_score IS NOT NULL AND intent_id IS NOT NULL AND intent_score IS NOT NULL AND input_hash IS NOT NULL AND truncated IS NOT NULL AND original_token_count IS NOT NULL AND error_code IS NULL AND gate_reason IS NULL) OR (status='gated' AND category_id='unclear' AND category_score IS NULL AND gate_reason IS NOT NULL AND error_code IS NULL AND subcategory_id IS NULL AND intent_id IS NULL AND subject_tags='[]'::jsonb AND editorial_format='[]'::jsonb AND category_top3='[]'::jsonb) OR (status='failed' AND error_code IS NOT NULL AND category_id IS NULL AND subcategory_id IS NULL AND intent_id IS NULL AND subject_tags='[]'::jsonb AND editorial_format='[]'::jsonb AND category_top3='[]'::jsonb)",
            name="ck_prediction_state",
        ),
        sa.Index("ix_prediction_version_status", "model_version", "status"),
        sa.Index("ix_prediction_content_item", "content_item_id"),
    )


class ContentItemHumanLabel(Base):
    __tablename__ = "content_item_human_labels"
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    head: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    label_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    labelled_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    prediction_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey(
            "content_item_predictions.id", name="fk_human_prediction_revision", ondelete="RESTRICT"
        ),
    )
    input_hash: Mapped[str | None] = mapped_column(sa.String(64))
    commercial_prediction_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey(
            "content_item_commercial_intent_predictions.id",
            name="fk_human_commercial_revision",
            ondelete="RESTRICT",
        ),
    )
    language_prediction_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey(
            "content_item_language_predictions.id",
            name="fk_human_language_revision",
            ondelete="RESTRICT",
        ),
    )
    labelled_at: Mapped[datetime] = created()
    source: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    model_version: Mapped[str | None] = mapped_column(
        sa.String(512), sa.ForeignKey("ml_model_versions.model_version", ondelete="RESTRICT")
    )
    supersedes_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("content_item_human_labels.id", ondelete="RESTRICT")
    )
    __table_args__ = (
        sa.CheckConstraint(
            "head IN ('category','subcategory','subject_tags','editorial_format','intent','commercial_intent','language_group','script')",
            name="ck_human_head",
        ),
        sa.CheckConstraint("source IN ('review_queue','manual')", name="ck_human_source"),
        sa.CheckConstraint(
            "(head IN ('category','subcategory','intent','commercial_intent','language_group','script') AND jsonb_typeof(label_value)='string') OR (head IN ('subject_tags','editorial_format') AND jsonb_typeof(label_value)='array')",
            name="ck_human_value_type",
        ),
        sa.CheckConstraint(
            "head <> 'editorial_format' OR jsonb_array_length(label_value)<=2",
            name="ck_human_format_cap",
        ),
        sa.CheckConstraint(
            "input_hash IS NULL OR input_hash ~ '^[0-9a-f]{64}$'", name="ck_human_revision_hash"
        ),
        sa.Index(
            "ix_human_item_head_input", "content_item_id", "head", "input_hash", "labelled_at"
        ),
        sa.UniqueConstraint("supersedes_id", name="uq_human_supersedes"),
        sa.CheckConstraint(
            "(head IN ('category','subcategory','subject_tags','editorial_format','intent') AND commercial_prediction_id IS NULL AND language_prediction_id IS NULL) OR (head='commercial_intent' AND commercial_prediction_id IS NOT NULL AND prediction_id IS NULL AND language_prediction_id IS NULL) OR (head IN ('language_group','script') AND language_prediction_id IS NOT NULL AND prediction_id IS NULL AND commercial_prediction_id IS NULL)",
            name="ck_human_target_family",
        ),
        sa.Index("ix_human_item_head", "content_item_id", "head", "labelled_at"),
    )


class ContentItemEmbedding(Base):
    __tablename__ = "content_item_embeddings"
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    encoder_id: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    encoder_revision: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    input_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    created_at: Mapped[datetime] = created()
    __table_args__ = (
        sa.UniqueConstraint(
            "content_item_id", "encoder_revision", "input_hash", name="uq_content_embedding_input"
        ),
        sa.CheckConstraint("input_hash ~ '^[0-9a-f]{64}$'", name="ck_embedding_input_hash"),
    )


class CreatorContentAnalysis(Base):
    __tablename__ = "creator_content_analysis"
    id: Mapped[UUID] = uid()
    creator_profile_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("creator_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    model_version: Mapped[str] = version_fk()
    completed_count: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    gated_count: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    failed_count: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    category_shares: Mapped[dict] = js("{}")
    subcategory_shares: Mapped[dict] = js("{}")
    top_tags: Mapped[list] = js("[]")
    eligible_for_matching: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
    computed_at: Mapped[datetime] = created()
    __table_args__ = (
        sa.UniqueConstraint(
            "creator_profile_id", "model_version", name="uq_creator_analysis_version"
        ),
        sa.CheckConstraint(
            "completed_count>=0 AND gated_count>=0 AND failed_count>=0", name="ck_analysis_counts"
        ),
        sa.CheckConstraint(
            "eligible_for_matching = (completed_count >= 10)", name="ck_analysis_eligibility"
        ),
        sa.Index("ix_analysis_creator", "creator_profile_id"),
    )


class ContentItemReviewQueue(Base):
    __tablename__ = "content_item_review_queue"
    id: Mapped[UUID] = uid()
    prediction_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_item_predictions.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'pending'")
    )
    reasons: Mapped[list] = js("[]")
    sample_seed: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    score_threshold: Mapped[float] = mapped_column(sa.Float, nullable=False)
    created_at: Mapped[datetime] = created()
    resolved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    resolved_by_label_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("content_item_human_labels.id", ondelete="RESTRICT")
    )
    __table_args__ = (
        sa.CheckConstraint("status IN ('pending','done','skipped')", name="ck_review_status"),
        sa.CheckConstraint("score_threshold BETWEEN 0 AND 1", name="ck_review_threshold"),
        sa.Index("ix_review_status", "status"),
    )
