"""Database mapping for rate_card_bundles."""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin


class RateCardBundle(TimestampMixin, Base):
    """A package price for several deliverables, e.g. "1 Reel + 3 Stories" (B06 bundle modal)."""

    __tablename__ = "rate_card_bundles"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    creator_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("creator_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(sa.String(120), nullable=False)
    # [{"rate_key": "INSTAGRAM_REEL", "quantity": 1}, ...]; rate_key matches a rate card row.
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    price_inr: Mapped[Decimal] = mapped_column(sa.Numeric(12, 2), nullable=False)
    active: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("true"), default=True
    )

    __table_args__ = (
        sa.CheckConstraint("price_inr >= 0", name="ck_bundle_price_nonnegative"),
        sa.Index("ix_bundle_creator", "creator_id"),
    )
