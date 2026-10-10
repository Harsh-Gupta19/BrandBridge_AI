"""Creator setup flow (A03 -> B09) and in-database social connections.

- creator_profiles: setup progress, publish state, travel scope, custom formats, field
  sources and content analysis. New profiles start hidden (is_discoverable = false).
- creator_preferences: is_paused ("Take a break").
- rate_card_items: rate_format, label and usage_days; one active price per format, with
  custom formats told apart by their label.
- rate_card_bundles: package prices (new).
- creator_content_items: typed view/like/comment/share counts, backfilled from metrics_json.
- social_connections: OAuth state, progress and collected data for each connect attempt
  (new), so the OAuth callback and the worker no longer depend on process memory.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0010_creator_setup"
down_revision = "0009_wall"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def _count(path: str) -> str:
    """A JSON text value as BIGINT, or NULL when it is missing or not a whole number."""
    return f"CASE WHEN ({path}) ~ '^[0-9]+$' THEN ({path})::bigint END"


# Each platform's adapter files its counts under different keys in metrics_json.
BACKFILL_COUNTS = f"""
UPDATE creator_content_items SET
    view_count = {_count("metrics_json -> 'insights' ->> 'views'")},
    like_count = {_count("metrics_json ->> 'like_count'")},
    comment_count = {_count("metrics_json ->> 'comments_count'")},
    share_count = {_count("metrics_json -> 'insights' ->> 'shares'")}
WHERE metrics_json ->> 'provider' = 'instagram';

UPDATE creator_content_items SET
    view_count = {_count("metrics_json -> 'statistics' ->> 'viewCount'")},
    like_count = {_count("metrics_json -> 'statistics' ->> 'likeCount'")},
    comment_count = {_count("metrics_json -> 'statistics' ->> 'commentCount'")}
WHERE metrics_json ->> 'provider' = 'youtube';

UPDATE creator_content_items SET
    like_count = {_count("metrics_json -> 'statistics' ->> 'like_count'")},
    comment_count = {_count("metrics_json -> 'statistics' ->> 'reply_count'")},
    share_count = {_count("metrics_json -> 'statistics' ->> 'repost_count'")}
WHERE metrics_json ->> 'provider' = 'bluesky';
"""


def upgrade() -> None:
    # ---- creator_profiles ---------------------------------------------------
    op.add_column(
        "creator_profiles",
        sa.Column(
            "status", sa.String(length=16), server_default=sa.text("'DRAFT'"), nullable=False
        ),
    )
    op.add_column(
        "creator_profiles",
        sa.Column(
            "setup_step",
            sa.String(length=24),
            server_default=sa.text("'CONNECT_ACCOUNTS'"),
            nullable=False,
        ),
    )
    op.add_column(
        "creator_profiles",
        sa.Column("completed_steps", JSONB, server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "creator_profiles", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "creator_profiles",
        sa.Column(
            "travel_scope", sa.String(length=16), server_default=sa.text("'NONE'"), nullable=False
        ),
    )
    op.add_column(
        "creator_profiles",
        sa.Column("custom_formats", JSONB, server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "creator_profiles",
        sa.Column("field_sources", JSONB, server_default=sa.text("'{}'"), nullable=False),
    )
    op.add_column(
        "creator_profiles",
        sa.Column("content_analysis", JSONB, server_default=sa.text("'{}'"), nullable=False),
    )
    # Existing rows keep their value; new profiles stay hidden until published.
    op.alter_column("creator_profiles", "is_discoverable", server_default=sa.text("false"))

    # ---- creator_preferences ------------------------------------------------
    op.add_column(
        "creator_preferences",
        sa.Column("is_paused", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    # ---- rate_card_items ----------------------------------------------------
    op.add_column("rate_card_items", sa.Column("rate_format", sa.String(length=32), nullable=True))
    op.add_column("rate_card_items", sa.Column("label", sa.String(length=80), nullable=True))
    op.add_column("rate_card_items", sa.Column("usage_days", sa.SmallInteger(), nullable=True))
    op.drop_index(
        "uq_rate_active", table_name="rate_card_items", postgresql_where=sa.text("active = true")
    )
    op.create_index(
        "uq_rate_active",
        "rate_card_items",
        ["creator_id", "platform", "content_type", sa.text("coalesce(label, '')")],
        unique=True,
        postgresql_where=sa.text("active = true"),
    )

    # ---- rate_card_bundles --------------------------------------------------
    op.create_table(
        "rate_card_bundles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("creator_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("items", JSONB, server_default=sa.text("'[]'"), nullable=False),
        sa.Column("price_inr", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("price_inr >= 0", name="ck_bundle_price_nonnegative"),
        sa.ForeignKeyConstraint(["creator_id"], ["creator_profiles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bundle_creator", "rate_card_bundles", ["creator_id"], unique=False)

    # ---- creator_content_items ----------------------------------------------
    for column in ("view_count", "like_count", "comment_count", "share_count"):
        op.add_column("creator_content_items", sa.Column(column, sa.BigInteger(), nullable=True))
    op.execute(BACKFILL_COUNTS)

    # ---- social_connections -------------------------------------------------
    op.create_table(
        "social_connections",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("creator_id", sa.UUID(), nullable=True),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("stage", sa.String(length=24), nullable=False),
        sa.Column("handle", sa.String(length=120), nullable=True),
        sa.Column("external_account_id", sa.String(length=128), nullable=True),
        sa.Column("oauth_state", sa.String(length=128), nullable=True),
        sa.Column("pkce_verifier_ciphertext", sa.Text(), nullable=True),
        sa.Column("credentials_ciphertext", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("progress", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("progress_message", sa.String(length=200), nullable=True),
        sa.Column("posts_read", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("posts_total", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("preview", JSONB, server_default=sa.text("'{}'"), nullable=False),
        sa.Column("payload", JSONB, nullable=True),
        sa.Column("social_account_id", sa.UUID(), nullable=True),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["creator_id"], ["creator_profiles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["social_account_id"], ["social_accounts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("oauth_state"),
    )
    op.create_index(
        "ix_social_connection_user", "social_connections", ["user_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_social_connection_user", table_name="social_connections")
    op.drop_table("social_connections")

    for column in ("share_count", "comment_count", "like_count", "view_count"):
        op.drop_column("creator_content_items", column)

    op.drop_index("ix_bundle_creator", table_name="rate_card_bundles")
    op.drop_table("rate_card_bundles")

    op.drop_index(
        "uq_rate_active", table_name="rate_card_items", postgresql_where=sa.text("active = true")
    )
    # Custom-format rows share (platform, content_type); keep one active row each so the
    # original unique index can be rebuilt.
    op.execute(
        """
        UPDATE rate_card_items SET active = false
        WHERE active AND id NOT IN (
            SELECT DISTINCT ON (creator_id, platform, content_type) id
            FROM rate_card_items WHERE active
            ORDER BY creator_id, platform, content_type, created_at DESC
        )
        """
    )
    op.create_index(
        "uq_rate_active",
        "rate_card_items",
        ["creator_id", "platform", "content_type"],
        unique=True,
        postgresql_where=sa.text("active = true"),
    )
    op.drop_column("rate_card_items", "usage_days")
    op.drop_column("rate_card_items", "label")
    op.drop_column("rate_card_items", "rate_format")

    op.drop_column("creator_preferences", "is_paused")

    op.alter_column("creator_profiles", "is_discoverable", server_default=sa.text("true"))
    for column in (
        "content_analysis",
        "field_sources",
        "custom_formats",
        "travel_scope",
        "published_at",
        "completed_steps",
        "setup_step",
        "status",
    ):
        op.drop_column("creator_profiles", column)
