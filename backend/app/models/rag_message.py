"""Database mapping for rag_messages: a user's saved Ask questions and answers (B4)."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class RagMessage(Base):
    __tablename__ = "rag_messages"

    id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), primary_key=True, nullable=False, default=uuid4
    )
    # A thread is every row with the same conversation_id; it has no table of its own.
    conversation_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    campaign_id: Mapped[UUID | None] = mapped_column(PostgresUUID(as_uuid=True), nullable=True)
    product_id: Mapped[UUID | None] = mapped_column(PostgresUUID(as_uuid=True), nullable=True)
    question: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    answer: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    # The citations as shown (KnowledgeCitationOut dicts, incl. source_kind) and the B2 label.
    citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    disclaimer: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        sa.CheckConstraint("role IN ('BRAND', 'CREATOR')", name="ck_rag_message_role"),
        sa.CheckConstraint("status IN ('ANSWERED', 'NOT_COVERED', 'OUT_OF_SCOPE')",
                           name="ck_rag_message_status"),
        sa.Index("ix_rag_messages_thread", "user_id", "conversation_id", "created_at"),
        sa.Index("ix_rag_messages_user_created", "user_id", "created_at"),
    )
