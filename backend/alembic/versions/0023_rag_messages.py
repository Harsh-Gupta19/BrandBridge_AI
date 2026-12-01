"""Saved Ask conversations (after 0022_content_account_index): one table, ``rag_messages``.

One row per question and answer of a signed-in user's Ask thread (B4). A thread is every row
with the same ``conversation_id``; it has no table of its own (its title is its first question,
its date the first row's ``created_at``). Rows belong to the user and go with the user
(``ON DELETE CASCADE``). Nothing is written unless RAG_CONVERSATIONS_ENABLED is on, so the
table stays empty until the flag is switched on.

``citations`` and ``disclaimer`` keep the answer as it was shown (the B2 label and each
citation's ``source_kind``), so a stored thread never re-labels itself.

Additive. Downgrade drops the table (and with it every saved thread).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0023_rag_messages"
down_revision = "0022_content_account_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("citations", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'[]'")),
        sa.Column("disclaimer", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint("role IN ('BRAND', 'CREATOR')", name="ck_rag_message_role"),
        sa.CheckConstraint("status IN ('ANSWERED', 'NOT_COVERED', 'OUT_OF_SCOPE')",
                           name="ck_rag_message_status"),
    )
    op.create_index("ix_rag_messages_thread", "rag_messages",
                    ["user_id", "conversation_id", "created_at"])
    op.create_index("ix_rag_messages_user_created", "rag_messages", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_rag_messages_user_created", table_name="rag_messages")
    op.drop_index("ix_rag_messages_thread", table_name="rag_messages")
    op.drop_table("rag_messages")
