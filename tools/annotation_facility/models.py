"""Additive task tables; source IDs and immutable snapshots retain selection history."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from app.database.base import Base
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

JSON = sa.JSON().with_variant(JSONB(), "postgresql")


class Task(Base):
    __tablename__ = "annotation_tasks"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(sa.String(200))
    task_type: Mapped[str] = mapped_column(sa.String(120), index=True)
    created_by: Mapped[str] = mapped_column(sa.String(160))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    filters: Mapped[dict[str, Any]] = mapped_column(JSON)
    label_schema: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (sa.CheckConstraint("length(trim(name)) > 0", name="ck_annotation_task_name"),)


class Item(Base):
    __tablename__ = "annotation_task_items"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(sa.ForeignKey("annotation_tasks.id", ondelete="CASCADE"))
    source_id: Mapped[UUID] = mapped_column(sa.UUID(), index=True)
    # Deliberately retain source identity even when a marketplace post is deleted.
    creator_id: Mapped[UUID] = mapped_column(sa.UUID())
    caption: Mapped[str] = mapped_column(sa.Text())
    caption_hash: Mapped[str] = mapped_column(sa.String(64))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    ordinal: Mapped[int] = mapped_column(sa.Integer())
    __table_args__ = (
        sa.UniqueConstraint("task_id", "source_id", name="uq_annotation_task_source"),
    )


class Suggestion(Base):
    __tablename__ = "annotation_suggestions"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    item_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("annotation_task_items.id", ondelete="CASCADE")
    )
    batch_id: Mapped[UUID] = mapped_column(sa.UUID())
    payload_hash: Mapped[str] = mapped_column(sa.String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    imported_by: Mapped[str] = mapped_column(sa.String(160))
    imported_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint("item_id", "payload_hash", name="uq_annotation_suggestion_hash"),
    )


class Exposure(Base):
    __tablename__ = "annotation_suggestion_exposures"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    item_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("annotation_task_items.id", ondelete="CASCADE")
    )
    reviewer_key: Mapped[str] = mapped_column(sa.String(160))
    suggestion_id: Mapped[UUID] = mapped_column(sa.ForeignKey("annotation_suggestions.id"))
    seen_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint(
            "item_id", "reviewer_key", "suggestion_id", name="uq_annotation_exposure"
        ),
    )


class Decision(Base):
    __tablename__ = "annotation_decisions"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    item_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("annotation_task_items.id", ondelete="CASCADE")
    )
    reviewer_key: Mapped[str] = mapped_column(sa.String(160))
    reviewer: Mapped[str] = mapped_column(sa.String(160))
    status: Mapped[str] = mapped_column(sa.String(24))
    origin: Mapped[str] = mapped_column(sa.String(24))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(sa.Integer())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.UniqueConstraint("item_id", "reviewer_key", name="uq_annotation_item_reviewer"),
        sa.CheckConstraint(
            "status IN ('Saved','Draft','Skipped','Needs another look')",
            name="ck_annotation_status",
        ),
        sa.CheckConstraint(
            "origin IN ('human independent','AI-assisted')", name="ck_annotation_origin"
        ),
    )


class Revision(Base):
    __tablename__ = "annotation_decision_history"
    id: Mapped[UUID] = mapped_column(sa.UUID(), primary_key=True, default=uuid4)
    decision_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("annotation_decisions.id", ondelete="CASCADE")
    )
    revision: Mapped[int] = mapped_column(sa.Integer())
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    saved_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    __table_args__ = (
        sa.UniqueConstraint("decision_id", "revision", name="uq_annotation_revision"),
    )


TABLES = [
    Task.__table__,
    Item.__table__,
    Suggestion.__table__,
    Exposure.__table__,
    Decision.__table__,
    Revision.__table__,
]
