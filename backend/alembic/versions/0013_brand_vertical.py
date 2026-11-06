"""Brand vertical: one market vertical per brand, next to the free-text industry.

- brand_profiles.vertical: NULL or one of the twelve verticals the campaign generator and matching use
  (beauty, fashion, food, tech, travel, fitness, kids, lifestyle, entertainment, education, finance, auto).
  industry stays as it is. Filled for the existing brands by the brands pipeline (25_post_fixes.py C3).
"""

import sqlalchemy as sa

from alembic import op

revision = "0013_brand_vertical"
down_revision = "0012_creator_gender"
branch_labels = None
depends_on = None

VERTICALS = (
    "beauty",
    "fashion",
    "food",
    "tech",
    "travel",
    "fitness",
    "kids",
    "lifestyle",
    "entertainment",
    "education",
    "finance",
    "auto",
)
CHECK = "vertical IS NULL OR vertical IN (" + ", ".join(f"'{v}'" for v in VERTICALS) + ")"


def upgrade() -> None:
    op.add_column("brand_profiles", sa.Column("vertical", sa.String(length=32), nullable=True))
    op.create_check_constraint("ck_brand_vertical", "brand_profiles", CHECK)
    op.create_index("ix_brand_vertical", "brand_profiles", ["vertical"])


def downgrade() -> None:
    op.drop_index("ix_brand_vertical", table_name="brand_profiles")
    op.drop_constraint("ck_brand_vertical", "brand_profiles", type_="check")
    op.drop_column("brand_profiles", "vertical")
