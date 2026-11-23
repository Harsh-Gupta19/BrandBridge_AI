"""ai_execution_logs: cache_hit and a whitelisted details JSON for RAG answers.

- cache_hit BOOLEAN NULL: whether an answer came from the answer cache (NULL for workflows
  without a cache).
- details JSONB NOT NULL DEFAULT '{}': only the keys the application whitelists (route,
  fallback, question_len, chunks [{id, score}], violations, timings_ms); never question or
  chunk text (enforced in app/repositories/ai_log_repo.py).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0018_ai_log_rag_fields"
down_revision = "0017_rag_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_execution_logs", sa.Column("cache_hit", sa.Boolean(), nullable=True))
    op.add_column(
        "ai_execution_logs",
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("ai_execution_logs", "details")
    op.drop_column("ai_execution_logs", "cache_hit")
