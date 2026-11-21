"""Database mapping for model_versions."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    model_version: Mapped[str] = mapped_column(sa.String(512), nullable=False)
    algorithm: Mapped[str] = mapped_column(sa.String(40), nullable=False)
    feature_version: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    trained_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    train_rows: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'{}'"), default=dict
    )
    artifact_path: Mapped[str | None] = mapped_column(sa.String(1024), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("false")
    )
    # 0015: one registry for the match ranker and the content models (Output01/02/03).
    task: Mapped[str] = mapped_column(
        sa.String(40), nullable=False, server_default=sa.text("'match_ranker'"),
        default="match_ranker",
    )
    status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'candidate'"), default="candidate"
    )
    taxonomy_version: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    output_schema_version: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    encoder_name: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    encoder_revision: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    manifest_sha256: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    unavailable_label_ids: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    approved_by: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_model_approved_by"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    validation_report_uri: Mapped[str | None] = mapped_column(sa.String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )
    activated_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        sa.UniqueConstraint("model_version", name="uq_model_version"),
        sa.CheckConstraint(
            "task IN ('match_ranker', 'output01_caption', 'output02_commercial_intent', "
            "'output03_language')", name="ck_model_task"),
        sa.CheckConstraint("status IN ('candidate', 'active', 'retired')",
                           name="ck_model_status"),
        sa.CheckConstraint("is_active = (status = 'active')", name="ck_model_active_status"),
        sa.CheckConstraint(
            "task = 'match_ranker' OR status <> 'active' "
            "OR (approved_at IS NOT NULL AND validation_report_uri IS NOT NULL)",
            name="ck_model_activation_approved"),
        sa.CheckConstraint(
            "task <> 'output02_commercial_intent' OR status <> 'active' "
            "OR coalesce(metrics ->> 'validation_status', '') <> 'not_human_reviewed'",
            name="ck_model_output02_reviewed"),
        sa.CheckConstraint("status <> 'retired' OR retired_at IS NOT NULL",
                           name="ck_model_retired_at"),
        sa.Index("uq_model_active_task", "task", unique=True,
                 postgresql_where=sa.text("is_active = true"),
                 sqlite_where=sa.text("is_active = true")),
    )
