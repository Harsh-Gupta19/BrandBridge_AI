"""Database mapping for campaign_representations (migrations 0014 and 0015).

The table is shared with Global Search (Mayank's 0014_search_representations): one row per
campaign *and role*. Search stores the campaign as a ``passage`` (so a free-text query can
find it); discovery stores the campaign as a ``query`` (the vector that searches the creators'
passage vectors in stage 2 and that Direction B compares a creator against). Both are current
at once under ``uq_campaign_repr_current (campaign_id, embedding_role)``.

Discovery's columns (0015): ``product_id`` / ``product_repr_id`` point at the product text
that filled the product slot, and ``text_source`` says whether the product text or the brand
description did (BRAND_FALLBACK marks a weaker vector). Search rows leave them NULL.
``source_text`` is the exact text that was embedded and ``source_hash`` its SHA-256. Old rows
stay because match_scores.campaign_representation_version points at them.
"""

from enum import StrEnum
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.search_representation import RepresentationFields

QUERY_ROLE = "query"  # discovery's row
PASSAGE_ROLE = "passage"  # search's row


class TextSource(StrEnum):
    PRODUCT = "PRODUCT"
    BRAND_FALLBACK = "BRAND_FALLBACK"


class CampaignRepresentation(RepresentationFields, Base):
    __tablename__ = "campaign_representations"

    campaign_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    # ---- discovery only (0015); NULL on search rows ----
    product_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("brand_products.id", ondelete="SET NULL", name="fk_camp_repr_product"),
        nullable=True,
    )
    product_repr_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey(
            "brand_product_representations.id",
            ondelete="SET NULL",
            name="fk_camp_repr_product_repr",
        ),
        nullable=True,
    )
    text_source: Mapped[str | None] = mapped_column(sa.String(16), nullable=True)

    __table_args__ = (
        sa.CheckConstraint("embedding_role IN ('query', 'passage')", name="ck_campaign_repr_role"),
        sa.CheckConstraint(
            "text_source IS NULL OR text_source IN ('PRODUCT', 'BRAND_FALLBACK')",
            name="ck_camp_repr_text_source",
        ),
        sa.Index(
            "uq_campaign_repr_current",
            "campaign_id",
            "embedding_role",
            unique=True,
            postgresql_where=sa.text("is_current = true"),
            sqlite_where=sa.text("is_current = true"),
        ),
        sa.Index(
            "ix_campaign_repr_vec",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
