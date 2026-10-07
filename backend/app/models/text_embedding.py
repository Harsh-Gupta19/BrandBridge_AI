"""Auditable text embeddings, independent of the legacy creator representation tables."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class EmbeddingConfiguration(Base):
    __tablename__ = "embedding_configurations"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    fingerprint: Mapped[str] = mapped_column(sa.String(64), unique=True)
    model_key: Mapped[str] = mapped_column(sa.String(16))
    model_id: Mapped[str] = mapped_column(sa.String(160))
    revision: Mapped[str] = mapped_column(sa.String(40))
    dimensions: Mapped[int] = mapped_column(sa.Integer)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.CheckConstraint("dimensions BETWEEN 1 AND 16000", name="ck_embedding_config_dimensions"),
        sa.UniqueConstraint("id", "dimensions", name="uq_embedding_config_dimension"),
    )


class EmbeddingRun(Base):
    __tablename__ = "embedding_runs"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    configuration_id: Mapped[UUID] = mapped_column(sa.ForeignKey("embedding_configurations.id"))
    operator: Mapped[str] = mapped_column(sa.String(160))
    status: Mapped[str] = mapped_column(sa.String(24))
    runtime: Mapped[dict[str, Any]] = mapped_column(JSONB)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(sa.Text)
    started_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.UniqueConstraint("id", "configuration_id", name="uq_embedding_run_configuration"),
        sa.CheckConstraint("length(trim(operator)) > 0", name="ck_embedding_run_operator"),
    )


class EmbeddingJob(Base):
    __tablename__ = "embedding_jobs"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    configuration_id: Mapped[UUID] = mapped_column(sa.ForeignKey("embedding_configurations.id"))
    run_id: Mapped[UUID] = mapped_column(sa.UUID())
    creator_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("creator_profiles.id", ondelete="CASCADE")
    )
    content_id: Mapped[UUID | None] = mapped_column(
        sa.ForeignKey("creator_content_items.id", ondelete="CASCADE")
    )
    source_key: Mapped[str] = mapped_column(sa.String(80))
    source_kind: Mapped[str] = mapped_column(sa.String(16))
    source_hash: Mapped[str] = mapped_column(sa.String(64))
    provenance: Mapped[str] = mapped_column(sa.String(24))
    status: Mapped[str] = mapped_column(sa.String(16))
    attempts: Mapped[int] = mapped_column(sa.Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(sa.Integer, default=0)
    error: Mapped[str | None] = mapped_column(sa.Text)
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint("id", "configuration_id", name="uq_embedding_job_configuration"),
        sa.ForeignKeyConstraint(
            ["run_id", "configuration_id"], ["embedding_runs.id", "embedding_runs.configuration_id"]
        ),
        sa.UniqueConstraint(
            "configuration_id", "source_key", "source_hash", name="uq_embedding_job_source"
        ),
        sa.CheckConstraint("source_kind IN ('caption', 'bio')", name="ck_embedding_job_kind"),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'READY', 'FAILED', 'STALE')", name="ck_embedding_job_status"
        ),
        sa.Index("ix_embedding_job_configuration_status", "configuration_id", "status"),
    )


class TextEmbedding(Base):
    __tablename__ = "text_embeddings"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    job_id: Mapped[UUID] = mapped_column(sa.UUID())
    configuration_id: Mapped[UUID] = mapped_column(sa.UUID())
    dimensions: Mapped[int] = mapped_column(sa.Integer)
    chunk_index: Mapped[int] = mapped_column(sa.Integer)
    chunk_text: Mapped[str] = mapped_column(sa.Text)
    embedded_text: Mapped[str] = mapped_column(sa.Text)
    start_offset: Mapped[int] = mapped_column(sa.Integer)
    end_offset: Mapped[int] = mapped_column(sa.Integer)
    token_count: Mapped[int] = mapped_column(sa.Integer)
    forced_split: Mapped[bool] = mapped_column(sa.Boolean)
    # No fixed typmod: one table can hold 384, 1024 or future dimensions.
    embedding: Mapped[Any] = mapped_column(Vector())
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["job_id", "configuration_id"],
            ["embedding_jobs.id", "embedding_jobs.configuration_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["configuration_id", "dimensions"],
            ["embedding_configurations.id", "embedding_configurations.dimensions"],
        ),
        sa.UniqueConstraint("job_id", "chunk_index", name="uq_text_embedding_chunk"),
        sa.CheckConstraint(
            "vector_dims(embedding) = dimensions", name="ck_text_embedding_dimension"
        ),
        sa.CheckConstraint(
            "start_offset >= 0 AND end_offset > start_offset", name="ck_text_embedding_offsets"
        ),
        sa.CheckConstraint("chunk_index >= 0 AND token_count > 0", name="ck_text_embedding_chunk"),
    )
