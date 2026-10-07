"""Committed ingestion audit. Dry runs are exported locally, never inserted."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class IngestionBatch(Base):
    __tablename__ = "ingestion_batches"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_sha256: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    provenance: Mapped[str] = mapped_column(sa.String(24), nullable=False)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint("source_sha256", "provenance", name="uq_ingestion_source"),
    )
