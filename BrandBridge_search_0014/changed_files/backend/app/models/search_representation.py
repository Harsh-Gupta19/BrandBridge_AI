"""Shared fields for versioned brand/campaign search representations."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class RepresentationFields:
    id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_text: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    source_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    encoder_name: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    encoder_revision: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    recipe_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    representation_version: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    embedding_role: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'passage'")
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    is_current: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


class BrandRepresentation(RepresentationFields, Base):
    __tablename__ = "brand_representations"

    brand_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("brand_profiles.id", ondelete="CASCADE"), nullable=False,
    )
    __table_args__ = (
        sa.CheckConstraint("embedding_role IN ('query', 'passage')", name="ck_brand_repr_role"),
        sa.Index("uq_brand_repr_current", "brand_id", "embedding_role", unique=True,
                 postgresql_where=sa.text("is_current = true"),
                 sqlite_where=sa.text("is_current = true")),
        sa.Index("ix_brand_repr_vec", "embedding", postgresql_using="hnsw",
                 postgresql_ops={"embedding": "vector_cosine_ops"}),
    )


class CampaignRepresentation(RepresentationFields, Base):
    __tablename__ = "campaign_representations"

    campaign_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False,
    )
    __table_args__ = (
        sa.CheckConstraint("embedding_role IN ('query', 'passage')", name="ck_campaign_repr_role"),
        sa.Index("uq_campaign_repr_current", "campaign_id", "embedding_role", unique=True,
                 postgresql_where=sa.text("is_current = true"),
                 sqlite_where=sa.text("is_current = true")),
        sa.Index("ix_campaign_repr_vec", "embedding", postgresql_using="hnsw",
                 postgresql_ops={"embedding": "vector_cosine_ops"}),
    )
