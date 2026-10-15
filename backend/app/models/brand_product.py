"""Database mapping for brand_products."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.enums import BrandProductStatus


class BrandProduct(Base):
    __tablename__ = "brand_products"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    brand_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("brand_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    category: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    price_inr: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 2), nullable=True)
    status: Mapped[BrandProductStatus] = mapped_column(
        sa.Enum(BrandProductStatus, native_enum=False, length=12, validate_strings=True),
        nullable=False,
        server_default=sa.text("'ACTIVE'"),
        default=BrandProductStatus.ACTIVE,
    )
    # Retired products stay on past campaigns; they just stop being offered.
    retired_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
        onupdate=sa.func.now(),
    )

    __table_args__ = (
        sa.Index("ix_brand_products_brand", "brand_id"),
        sa.CheckConstraint("price_inr IS NULL OR price_inr >= 0", name="ck_brand_product_price"),
    )
