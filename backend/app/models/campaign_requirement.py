"""Database mapping for campaign_requirements."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class CampaignRequirement(Base):
    __tablename__ = "campaign_requirements"

    campaign_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    category: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    target_age_min: Mapped[int | None] = mapped_column(sa.SmallInteger(), nullable=True)
    target_age_max: Mapped[int | None] = mapped_column(sa.SmallInteger(), nullable=True)
    geographies: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    languages: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    platforms: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    content_types: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    preferred_categories: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    mandatory_constraints: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    min_followers: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    max_rate_inr: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 2), nullable=True)
    physical_attendance: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("false")
    )
    attendance_city: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    # Exclusivity asked for in the brief: days, and against whom ("competing millet brands").
    exclusivity_days: Mapped[int | None] = mapped_column(sa.SmallInteger(), nullable=True)
    exclusivity_scope: Mapped[str | None] = mapped_column(sa.String(120), nullable=True)
    # 0018_matching_inputs: the terms the matching rules need, confirmed on D08 with the rest.
    # PAID | AFFILIATE | BARTER | GIFTING (CollaborationType; BARTER_PLUS_FEE is not supported).
    collaboration_model: Mapped[str | None] = mapped_column(sa.String(16), nullable=True)
    # [{"content_type": "INSTAGRAM_REEL", "count": 1}, ...] (content_type: a Deliverable value).
    deliverables: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    # True: the budget stretch is off (the limit is max_rate_inr itself).
    strict_budget: Mapped[bool] = mapped_column(
        sa.Boolean(), nullable=False, server_default=sa.text("false"), default=False
    )
    # 0024_campaign_content_reqs: content requirements (taxonomy ids; empty = not stated) and the
    # requirement text / vector HY matching reads (docs/matching/hy_matching.md).
    subcategories: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    subject_tags: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    intents: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    commercial_intents: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    language_groups: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    formats_wanted: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    formats_not_wanted: Mapped[list[str]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    requirement_text: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    requirement_text_hash: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    requirement_embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)
    requirement_encoder_revision: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)
    extraction_confidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'{}'"), default=dict
    )
    confirmed_by_user_id: Mapped[UUID | None] = mapped_column(
        PostgresUUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        sa.CheckConstraint(
            "exclusivity_days IS NULL OR exclusivity_days BETWEEN 0 AND 365",
            name="ck_campaign_exclusivity_days",
        ),
        sa.CheckConstraint(
            "collaboration_model IS NULL OR collaboration_model IN "
            "('PAID', 'AFFILIATE', 'BARTER', 'GIFTING')",
            name="ck_req_collaboration_model",
        ),
        # jsonb_typeof is PostgreSQL only (the unit tests run on SQLite).
        sa.CheckConstraint(
            "jsonb_typeof(deliverables) = 'array'", name="ck_req_deliverables_array"
        ).ddl_if(dialect="postgresql"),
    )
