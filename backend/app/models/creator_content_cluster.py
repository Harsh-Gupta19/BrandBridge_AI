"""Database mapping for creator_content_clusters.

Since 0015 a cluster is one Output01 category (taxonomy ids, the source of truth) that covers
enough of a creator's completed posts (app.core.content_policy). Its embedding is the centroid
of those posts' E5 vectors from the pinned encoder, with the role in embedding_role, so a
campaign can be compared with each of a creator's content areas. One current set per
creator (is_current); older sets stay for reproducing past match_scores.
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


class CreatorContentCluster(Base):
    __tablename__ = "creator_content_clusters"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    creator_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("creator_profiles.id", ondelete="CASCADE", name="fk_cluster_creator"),
        nullable=False,
    )
    # The creator vector current when the set was built (provenance only).
    representation_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("creator_representations.id", ondelete="SET NULL",
                      name="fk_cluster_representation"),
        nullable=True,
    )
    label: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    share: Mapped[Decimal] = mapped_column(sa.Numeric(5, 4), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    item_count: Mapped[int | None] = mapped_column(sa.SmallInteger(), nullable=True)
    category_id: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    subcategory_id: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    taxonomy_version: Mapped[str | None] = mapped_column(sa.String(32), nullable=True)
    label_source: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'LEGACY'"), default="OUTPUT01"
    )
    model_version_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("model_versions.id", ondelete="RESTRICT", name="fk_cluster_model_version"),
        nullable=True,
    )
    embedding_role: Mapped[str | None] = mapped_column(sa.String(16), nullable=True)
    encoder_name: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    encoder_revision: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    recipe_version: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    source_hash: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    mean_confidence: Mapped[Decimal | None] = mapped_column(sa.Numeric(5, 4), nullable=True)
    top_tag_ids: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    exemplar_item_ids: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    is_current: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("true"), default=True
    )
    # 0018: engagement of the cluster's posts: posts_with_counts, median_views, median_er,
    # creator_median_er, lift, per_platform, computed_at. NULL below 3 posts with counts.
    engagement: Mapped[dict[str, Any] | None] = mapped_column(JSONB(), nullable=True)
    built_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.CheckConstraint("label_source IN ('LEGACY', 'OUTPUT01')",
                           name="ck_cluster_label_source"),
        sa.CheckConstraint("embedding_role IS NULL OR embedding_role IN ('query', 'passage')",
                           name="ck_cluster_role"),
        sa.Index(
            "ix_cluster_vec",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        sa.Index("uq_cluster_current", "creator_id", "label", unique=True,
                 postgresql_where=sa.text("is_current = true"),
                 sqlite_where=sa.text("is_current = true")),
        sa.Index("ix_cluster_creator", "creator_id",
                 postgresql_where=sa.text("is_current = true")),
    )

