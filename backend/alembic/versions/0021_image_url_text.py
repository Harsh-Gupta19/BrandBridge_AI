"""Image URLs as TEXT (after 0020_match_storage_slim): signed CDN URLs fit.

brand_profiles.logo_uri and creator_profiles.profile_image_url were VARCHAR(500). Instagram
profile picture URLs carry signed query strings and often run past 500 characters: a brand's
Instagram prefill then failed with StringDataRightTruncation (HTTP 500), and the creator sync
skipped the picture. Both become TEXT; existing values are kept as they are.

Downgrade returns them to VARCHAR(500) and cuts longer values to 500 characters (such a cut
signed URL no longer loads: reconnect the account to fetch a fresh one).
"""

import sqlalchemy as sa

from alembic import op

revision = "0021_image_url_text"
down_revision = "0020_match_storage_slim"
branch_labels = None
depends_on = None

COLUMNS = (("brand_profiles", "logo_uri"), ("creator_profiles", "profile_image_url"))


def upgrade() -> None:
    for table, column in COLUMNS:
        op.alter_column(
            table, column, type_=sa.Text(), existing_type=sa.String(500), existing_nullable=True
        )


def downgrade() -> None:
    for table, column in COLUMNS:
        op.alter_column(
            table,
            column,
            type_=sa.String(500),
            existing_type=sa.Text(),
            existing_nullable=True,
            postgresql_using=f"left({column}, 500)",
        )
