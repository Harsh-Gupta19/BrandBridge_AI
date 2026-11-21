"""Content-understanding registry, Output01 history and human review trail (immutable).

Labels are taxonomy ids. Every prediction references `content_model_versions` by UUID; the
model-version text and the hex input hash are read-only conveniences for callers.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def uid():
    return mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)


def created():
    return mapped_column(sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def js(default):
    return mapped_column(JSONB, nullable=False, server_default=sa.text("'" + default + "'"))


def text_array():
    return mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))


def item_fk():
    return mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("creator_content_items.id", ondelete="RESTRICT"),
        nullable=False,
    )


def version_fk():
    return mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("content_model_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )


def hash_bytes(value: str | None) -> bytes | None:
    """64-hex input hash -> 32 raw bytes (the stored form)."""
    if value is None:
        return None
    raw = bytes.fromhex(value)
    if len(raw) != 32:
        raise ValueError("Input hash must be 32 bytes")
    return raw


def hash_hex(value: bytes | None) -> str | None:
    return None if value is None else bytes(value).hex()


class ContentModelVersion(Base):
    __tablename__ = "content_model_versions"
    id: Mapped[UUID] = uid()
    model_version: Mapped[str] = mapped_column(sa.String(512), nullable=False)
    task: Mapped[str] = mapped_column(sa.String(40), nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(12), nullable=False, server_default=sa.text("'candidate'")
    )
    taxonomy_version: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    preprocessing_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    output_schema_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    encoder_id: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    encoder_revision: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    storage_uri: Mapped[str] = mapped_column(sa.Text, nullable=False)
    unavailable_label_ids: Mapped[list[str]] = text_array()
    metrics: Mapped[dict[str, Any]] = js("{}")
    provenance: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'AI_DERIVED'")
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    validation_report_uri: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = created()
    activated_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.UniqueConstraint("model_version", name="uq_content_model_version"),
        sa.CheckConstraint(
            "task IN ('output01_caption','output02_commercial_intent','output03_language')",
            name="ck_cmv_task",
        ),
        sa.CheckConstraint("status IN ('candidate','active','retired')", name="ck_cmv_status"),
        sa.CheckConstraint("manifest_sha256 ~ '^[0-9a-f]{64}$'", name="ck_cmv_manifest"),
        sa.CheckConstraint("provenance = 'AI_DERIVED'", name="ck_cmv_provenance"),
        sa.CheckConstraint(
            "status <> 'active' OR (approved_at IS NOT NULL AND validation_report_uri IS NOT NULL)",
            name="ck_cmv_activation_approved",
        ),
        sa.CheckConstraint(
            "NOT (task = 'output02_commercial_intent' AND status = 'active' AND metrics->>'validation_status' = 'not_human_reviewed')",
            name="ck_cmv_commercial_review",
        ),
        sa.Index(
            "uq_cmv_active_task", "task", unique=True, postgresql_where=sa.text("status = 'active'")
        ),
    )


class _Revision:
    """Read-only conveniences shared by the three prediction tables."""

    @property
    def input_hash(self) -> str | None:
        return hash_hex(self.input_sha256)

    @property
    def model_version(self) -> str:
        return self.model.model_version


class ContentItemPrediction(_Revision, Base):
    __tablename__ = "content_item_predictions"
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    model_version_id: Mapped[UUID] = version_fk()
    input_sha256: Mapped[bytes | None] = mapped_column(sa.LargeBinary)
    input_index: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.String(80))
    gate_reason: Mapped[str | None] = mapped_column(sa.String(160))
    head_execution_status: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    category_id: Mapped[str | None] = mapped_column(sa.String(80))
    category_score: Mapped[float | None] = mapped_column(sa.Float)
    category_top3: Mapped[list] = js("[]")
    subcategory_id: Mapped[str | None] = mapped_column(sa.String(160))
    subcategory_score: Mapped[float | None] = mapped_column(sa.Float)
    subject_tags: Mapped[list] = js("[]")
    editorial_formats: Mapped[list] = js("[]")
    intent_id: Mapped[str | None] = mapped_column(sa.String(40))
    intent_score: Mapped[float | None] = mapped_column(sa.Float)
    truncated: Mapped[bool | None] = mapped_column(sa.Boolean)
    original_token_count: Mapped[int | None] = mapped_column(sa.Integer)
    review_flags: Mapped[list] = js("[]")
    predicted_at: Mapped[datetime] = created()
    model: Mapped[ContentModelVersion] = relationship(lazy="joined", innerjoin=True)
    __table_args__ = (
        sa.UniqueConstraint(
            "content_item_id",
            "model_version_id",
            "input_sha256",
            name="uq_cip_revision",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint("status IN ('completed','gated','failed')", name="ck_cip_status"),
        sa.CheckConstraint(
            "CASE WHEN input_sha256 IS NULL THEN status = 'failed' ELSE length(input_sha256) = 32 END",
            name="ck_cip_hash",
        ),
        sa.Index("ix_cip_item", "content_item_id"),
        sa.Index("ix_cip_model_status", "model_version_id", "status"),
    )

    @property
    def editorial_format(self) -> list:
        # Older callers name the head in the singular.
        return self.editorial_formats


class ContentItemHumanLabel(Base):
    __tablename__ = "content_item_human_labels"
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    prediction_table: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    prediction_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    input_sha256: Mapped[bytes] = mapped_column(sa.LargeBinary, nullable=False)
    head: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    label_value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    labelled_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    labelled_at: Mapped[datetime] = created()
    source: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    supersedes_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("content_item_human_labels.id", ondelete="RESTRICT")
    )
    __table_args__ = (
        sa.UniqueConstraint("supersedes_id", name="uq_chl_supersedes"),
        sa.CheckConstraint("length(input_sha256) = 32", name="ck_chl_hash"),
        sa.CheckConstraint(
            "head IN ('category','subcategory','subject_tags','editorial_format','intent','commercial_intent','language_group','script')",
            name="ck_chl_head",
        ),
        sa.CheckConstraint("source IN ('review_queue','manual')", name="ck_chl_source"),
        sa.Index("ix_chl_item_head_input", "content_item_id", "head", "input_sha256", "labelled_at"),
    )

    @property
    def input_hash(self) -> str:
        return hash_hex(self.input_sha256)


TARGET_TABLE = {"01": "output01", "02": "output02", "03": "output03"}
