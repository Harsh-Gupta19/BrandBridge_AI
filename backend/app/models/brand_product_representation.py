"""Database mapping for brand_product_representations (migration 0014).

One versioned vector per product, in the same space as creators. ``source_text`` is the exact
text that was embedded (brand names masked), so a vector can be rebuilt and a match explained;
``has_description`` tells the ranker how much to trust it. One ``is_current`` row per product;
old rows stay because campaign_representations.product_repr_id and match scores point at them.
"""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class BrandProductRepresentation(Base):
    __tablename__ = "brand_product_representations"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    product_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("brand_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    representation_version: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    encoder_name: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    source_text: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    has_description: Mapped[bool] = mapped_column(sa.Boolean(), nullable=False)
    is_current: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.Index(
            "ix_prod_repr_vec",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        sa.Index(
            "uq_prod_repr_current",
            "product_id",
            unique=True,
            postgresql_where=sa.text("is_current = true"),
            sqlite_where=sa.text("is_current = true"),
        ),
    )
