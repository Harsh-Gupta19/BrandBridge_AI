"""Versioned all-output creator summaries and durable local account processing."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.output01_storage import PGUUID, created, js, uid


class CreatorOutputSnapshot(Base):
    __tablename__ = "creator_output_snapshots"
    id: Mapped[UUID] = uid()
    creator_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("creator_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    contract_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    input_digest: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    model_versions: Mapped[dict] = js("{}")
    summary: Mapped[dict] = js("{}")
    computed_at: Mapped[datetime] = created()
    __table_args__ = (
        sa.UniqueConstraint(
            "creator_id", "contract_hash", "input_digest", name="uq_creator_snapshot_input"
        ),
        sa.Index("ix_creator_snapshot_latest", "creator_id", "computed_at"),
        sa.CheckConstraint(
            "contract_hash ~ '^[0-9a-f]{64}$' AND input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_creator_snapshot_hashes",
        ),
    )


class ContentProcessingJob(Base):
    __tablename__ = "content_processing_jobs"
    id: Mapped[UUID] = uid()
    account_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("social_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    requested_generation: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    processed_generation: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'pending'")
    )
    lease_token: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    lease_until: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"))
    error_code: Mapped[str | None] = mapped_column(sa.String(80))
    result: Mapped[dict] = js("{}")
    updated_at: Mapped[datetime] = created()
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('pending','running','completed','failed')", name="ck_content_job_status"
        ),
        sa.CheckConstraint(
            "requested_generation>=processed_generation AND processed_generation>=0 AND attempts>=0",
            name="ck_content_job_generations",
        ),
        sa.Index("ix_content_job_pending", "status", "updated_at"),
    )
