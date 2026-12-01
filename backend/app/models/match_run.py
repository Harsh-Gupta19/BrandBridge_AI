"""Database mapping for match_runs and match_campaign_summaries (0020_match_storage_slim).

match_runs: one row per generation run with the versions every stored row of the run shares
(rule and scoring config SHA-256s, encoder revision, ...), instead of a copy in each row.

match_campaign_summaries: one row per campaign with the counts of its last run (candidates,
eligible, review, excluded, by rule) and the top reciprocal scores the recovery suggestion
compares against, and the compact exclusion list (who was left out by which rules: creator ids
and rule codes only), instead of one eligibility_exclusions row per excluded pair. E03 reads the
list; the detail text of the rows on a page comes live from the same rules (DiscoveryService).
"""

from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class MatchRun(Base):
    __tablename__ = "match_runs"

    run_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), primary_key=True)
    versions: Mapped[dict[str, Any]] = mapped_column(JSONB(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


class MatchCampaignSummary(Base):
    __tablename__ = "match_campaign_summaries"

    campaign_id: Mapped[UUID] = mapped_column(
        PostgresUUID(as_uuid=True),
        sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
        primary_key=True,
    )
    run_id: Mapped[UUID] = mapped_column(PostgresUUID(as_uuid=True), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    # {"candidates", "eligible", "review", "excluded", "excluded_by_rule", "review_by_rule",
    #  "stored"}
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB(), nullable=False)
    # The best reciprocal scores of the full ranking (eligible and review), highest first.
    top_scores: Mapped[list[float]] = mapped_column(
        JSONB(), nullable=False, server_default=sa.text("'[]'"), default=list
    )
    # {"groups": [["<CODE>:<FAIL|REVIEW>,...", "<creator ids, 22-char url-safe base64 each>"]]}:
    # each creator once, grouped by her set of flagged rule outcomes (match_storage).
    exclusions: Mapped[dict[str, Any] | None] = mapped_column(JSONB(), nullable=True)
