"""Immutable per-creator summaries (typed evidence) and the durable post-sync job queue."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.output01_storage import PGUUID, created, js, text_array, uid


class CreatorContentSnapshot(Base):
    __tablename__ = "creator_content_snapshots"
    id: Mapped[UUID] = uid()
    creator_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("creator_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    contract_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    input_digest: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    model_version_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(PGUUID(as_uuid=True)), nullable=False
    )
    summary: Mapped[dict] = js("{}")
    posts_analysed: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    evidence_category_ids: Mapped[list[str]] = text_array()
    evidence_iso_codes: Mapped[list[str]] = text_array()
    sponsored_share: Mapped[Decimal | None] = mapped_column(sa.Numeric(5, 4))
    sufficient_support: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
    data_provenance: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'AI_DERIVED'")
    )
    computed_at: Mapped[datetime] = created()
    __table_args__ = (
        sa.UniqueConstraint("creator_id", "contract_hash", "input_digest", name="uq_ccs_input"),
        sa.CheckConstraint(
            "contract_hash ~ '^[0-9a-f]{64}$' AND input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_ccs_hashes",
        ),
        sa.CheckConstraint("data_provenance = 'AI_DERIVED'", name="ck_ccs_provenance"),
        sa.Index("ix_ccs_latest", "creator_id", "computed_at"),
    )


class ContentProcessingJob(Base):
    __tablename__ = "content_processing_jobs"
    id: Mapped[UUID] = uid()
    account_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        sa.ForeignKey("social_accounts.id", ondelete="RESTRICT"),
        nullable=False,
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
        sa.UniqueConstraint("account_id", name="uq_content_job_account"),
        sa.CheckConstraint(
            "status IN ('pending','running','completed','failed')", name="ck_content_job_status"
        ),
        sa.CheckConstraint(
            "requested_generation>=processed_generation AND processed_generation>=0 AND attempts>=0",
            name="ck_content_job_generations",
        ),
        sa.Index("ix_content_job_pending", "status", "updated_at"),
    )
