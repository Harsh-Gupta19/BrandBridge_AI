"""Additive frozen split records; dataset and reference storage is reused."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from app.database.base import Base
from sqlalchemy.orm import Mapped, mapped_column

from tools.caption_classifier.models import JSON


class Split(Base):
    __tablename__ = "classification_splits"
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, default=uuid4)
    dataset_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("classification_datasets.id"), index=True
    )
    reference_id: Mapped[UUID] = mapped_column(sa.ForeignKey("classification_reference_sets.id"))
    version: Mapped[int] = mapped_column(sa.Integer())
    name: Mapped[str] = mapped_column(sa.String(200))
    request_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
    source_fingerprint: Mapped[str] = mapped_column(sa.String(64))
    settings: Mapped[dict] = mapped_column(JSON)
    report: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(sa.String(160))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    __table_args__ = (
        sa.UniqueConstraint("dataset_id", "version", name="uq_classification_split_version"),
    )


class Membership(Base):
    __tablename__ = "classification_split_memberships"
    id: Mapped[UUID] = mapped_column(sa.Uuid(), primary_key=True, default=uuid4)
    split_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("classification_splits.id", ondelete="CASCADE"), index=True
    )
    post_id: Mapped[str] = mapped_column(sa.String(250))
    partition: Mapped[str] = mapped_column(sa.String(20))
    group_id: Mapped[str] = mapped_column(sa.String(64), index=True)
    __table_args__ = (
        sa.UniqueConstraint("split_id", "post_id", name="uq_classification_split_post"),
        sa.CheckConstraint(
            "partition IN ('train','development','test')", name="ck_classification_split_partition"
        ),
    )
