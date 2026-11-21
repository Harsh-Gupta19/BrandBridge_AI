"""Local research tables (schema `research`); separate metadata, never in the product schema.

Created only by the research Alembic tree (backend/alembic/research). Foreign keys into public
tables exist in the database; they are not declared here so this metadata stays independent.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.models.output01_storage import hash_hex


class ResearchBase(DeclarativeBase):
    metadata = sa.MetaData(schema="research")


class ContentItemEmbedding(ResearchBase):
    __tablename__ = "content_item_embeddings"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    content_item_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    model_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    input_sha256: Mapped[bytes] = mapped_column(sa.LargeBinary, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint(
            "content_item_id", "model_version_id", "input_sha256", name="uq_research_embedding_input"
        ),
    )

    @property
    def input_hash(self) -> str:
        return hash_hex(self.input_sha256)


class ContentItemReviewQueue(ResearchBase):
    __tablename__ = "content_item_review_queue"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    prediction_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'pending'")
    )
    reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=sa.text("'[]'"))
    sample_seed: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    score_threshold: Mapped[float] = mapped_column(sa.Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    resolved_by_label_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    __table_args__ = (sa.UniqueConstraint("prediction_id", name="uq_research_review_prediction"),)
