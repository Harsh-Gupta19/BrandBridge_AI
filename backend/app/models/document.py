"""Database mapping for documents (RAG v1, docs/rag/README.md)."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    # Kept for compatibility; brand_profile_id is the owner for RAG.
    owner_type: Mapped[str] = mapped_column(sa.String(12), nullable=False)
    owner_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    document_type: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    filename: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    storage_uri: Mapped[str] = mapped_column(sa.String(500), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(sa.String(80), nullable=True)
    # sha256 of the file; unique per brand.
    checksum: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    page_count: Mapped[int | None] = mapped_column(sa.SmallInteger(), nullable=True)
    ingest_status: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, server_default=sa.text("'PENDING'")
    )
    uploaded_by: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )
    brand_profile_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey(
            "brand_profiles.id", ondelete="CASCADE", name="fk_documents_brand_profile"
        ),
        nullable=True,
    )
    product_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("brand_products.id", ondelete="SET NULL", name="fk_documents_product"),
        nullable=True,
    )
    # Only for campaign-specific documents; product sheets reach creators through
    # campaigns.product_id = documents.product_id.
    campaign_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("campaigns.id", ondelete="SET NULL", name="fk_documents_campaign"),
        nullable=True,
    )
    visibility: Mapped[str] = mapped_column(
        sa.String(24), nullable=False, server_default=sa.text("'INTERNAL'")
    )
    title: Mapped[str] = mapped_column(sa.String(255), nullable=False)
    language: Mapped[str | None] = mapped_column(sa.String(8), nullable=True)
    # Plain-language reason shown to the brand; details go to the log.
    ingest_error: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
        onupdate=sa.func.now(),
    )

    __table_args__ = (
        sa.CheckConstraint(
            "document_type IN ('PRODUCT_SHEET', 'GUIDELINE', 'OTHER')", name="ck_document_type"
        ),
        sa.CheckConstraint(
            "visibility IN ('INTERNAL', 'SHARED_WITH_CREATORS')", name="ck_document_visibility"
        ),
        sa.CheckConstraint(
            "ingest_status IN ('PENDING', 'PROCESSING', 'READY', 'FAILED')",
            name="ck_document_ingest_status",
        ),
        sa.UniqueConstraint("brand_profile_id", "checksum", name="uq_document_brand_sha256"),
        sa.Index("ix_documents_brand_status", "brand_profile_id", "ingest_status"),
        sa.Index("ix_documents_campaign", "campaign_id"),
        sa.Index("ix_documents_product", "product_id"),
    )
