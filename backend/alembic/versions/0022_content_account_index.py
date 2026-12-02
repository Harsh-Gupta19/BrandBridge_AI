"""Index creator_content_items.social_account_id (after 0021_image_url_text).

The profile page (GET /creators/me: SocialRepository.content_counts) and the creator's
opportunities (B11) count posts per connected account. Without an index on social_account_id
each count read the whole table (158k rows, ~250 MB on 29 Nov 2026): 84 ms warm to 2 s cold on a
local copy, and statement timeouts on Supabase. With the index the same count takes ~0.6 ms.

Built CONCURRENTLY so posts can still be written while it builds (Postgres runs that outside a
transaction, hence the autocommit block). IF NOT EXISTS / IF EXISTS make a re-run after a failed
concurrent build safe: drop the INVALID index by hand (DROP INDEX CONCURRENTLY
ix_content_social_account) and upgrade again. No data changes. Downgrade drops the index.

When the caller hands Alembic its own connection (config.attributes["connection"]: the
PostgreSQL integration tests, which migrate inside one transaction and roll it back), an
autocommit block is impossible, so the same index is built plainly inside that transaction.
`alembic upgrade` and the offline SQL still build it CONCURRENTLY.
"""

from alembic import op

revision = "0022_content_account_index"
down_revision = "0021_image_url_text"
branch_labels = None
depends_on = None

INDEX = "ix_content_social_account"


def _caller_owns_transaction() -> bool:
    context = op.get_context()
    return (not context.as_sql and context.config is not None
            and context.config.attributes.get("connection") is not None)


def upgrade() -> None:
    if _caller_owns_transaction():
        op.execute(f"CREATE INDEX IF NOT EXISTS {INDEX} ON creator_content_items (social_account_id)")
        return
    with op.get_context().autocommit_block():
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDEX} "
            "ON creator_content_items (social_account_id)"
        )


def downgrade() -> None:
    if _caller_owns_transaction():
        op.execute(f"DROP INDEX IF EXISTS {INDEX}")
        return
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDEX}")
