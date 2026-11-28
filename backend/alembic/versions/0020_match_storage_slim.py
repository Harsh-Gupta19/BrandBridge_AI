"""Match storage slim (after 0019_active_role): matching's stored set fits the free database.

Additive, match tables only:

match_scores
  evidence     JSONB, nullable: the pair's evidence as one compact list, written instead of
               match_evidence rows. NULL on rows written before 0020 (their evidence stays in
               match_evidence and is still read).
  run_id       UUID, nullable: the run whose versions apply (match_runs). New rows carry no
               "versions" copy in components.
match_runs                one row per generation run: run_id, versions (JSONB), created_at.
match_campaign_summaries  one row per campaign: run_id, computed_at, counts (candidates,
               eligible, review, excluded, by rule, stored), top_scores (best Sr first), exclusions
               (nullable JSONB: each left-out creator once, by her set of rule outcomes; ids and
               rule codes only). Replaces one eligibility_exclusions row per left-out pair; the
               detail text is computed live from the same rules.

What is stored (app/services/match_storage.py): per campaign the top MATCHING_STORE_PER_CAMPAIGN
(200) ELIGIBLE creators (E01), per creator the top MATCHING_STORE_PER_CREATOR (3) campaigns (B11).

No backfill: the next generate-all writes the new format. match_evidence and
eligibility_exclusions stay (old rows are deleted when their set is regenerated).
Downgrade drops the two tables and the two columns. Rows written after 0020 then lose their
evidence and versions: regenerate (or restore the backup) after a downgrade.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0020_match_storage_slim"
down_revision = "0019_active_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("match_scores", sa.Column("evidence", postgresql.JSONB(), nullable=True))
    op.add_column("match_scores", sa.Column("run_id", postgresql.UUID(as_uuid=True),
                                            nullable=True))
    op.create_table(
        "match_runs",
        sa.Column("run_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("versions", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
    )
    op.create_table(
        "match_campaign_summaries",
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("campaigns.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("counts", postgresql.JSONB(), nullable=False),
        sa.Column("top_scores", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'[]'")),
        sa.Column("exclusions", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("match_campaign_summaries")
    op.drop_table("match_runs")
    op.drop_column("match_scores", "run_id")
    op.drop_column("match_scores", "evidence")
