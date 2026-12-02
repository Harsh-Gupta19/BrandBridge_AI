"""Campaign content requirements for HY matching (after 0023_rag_messages).

Seven content fields on ``campaign_requirements`` (taxonomy ids; empty = not stated):
subcategories, subject_tags, intents, commercial_intents, language_groups, formats_wanted,
formats_not_wanted, plus the requirement text built from them, its SHA-256, its vector (the
pinned e5 search recipe, query role) and the encoder revision that made the vector. The lists
are JSONB like the table's other list columns. Matching reads them only with
MATCHING_HY_ENABLED on (docs/matching/hy_matching.md).

Additive. Downgrade drops the eleven columns (and the values in them).
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0024_campaign_content_reqs"
down_revision = "0023_rag_messages"
branch_labels = None
depends_on = None

LISTS = ("subcategories", "subject_tags", "intents", "commercial_intents", "language_groups",
         "formats_wanted", "formats_not_wanted")


def upgrade() -> None:
    for name in LISTS:
        op.add_column("campaign_requirements", sa.Column(
            name, postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")))
    op.add_column("campaign_requirements", sa.Column("requirement_text", sa.Text(), nullable=True))
    op.add_column("campaign_requirements",
                  sa.Column("requirement_text_hash", sa.String(64), nullable=True))
    op.add_column("campaign_requirements",
                  sa.Column("requirement_embedding", Vector(384), nullable=True))
    op.add_column("campaign_requirements",
                  sa.Column("requirement_encoder_revision", sa.String(64), nullable=True))


def downgrade() -> None:
    for name in ("requirement_encoder_revision", "requirement_embedding", "requirement_text_hash",
                 "requirement_text", *reversed(LISTS)):
        op.drop_column("campaign_requirements", name)
