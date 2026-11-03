"""Creator gender: an optional, self-declared field on creator_profiles.

- creator_profiles.gender: NULL until the creator chooses a value on the Basics step. Never
  pre-filled from a platform. Allowed values are enforced by the API schema
  (app/schemas/creator.py CreatorGender), like travel_scope and status.
"""

import sqlalchemy as sa

from alembic import op

revision = "0012_creator_gender"
down_revision = "0011_brand_presence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("creator_profiles", sa.Column("gender", sa.String(length=24), nullable=True))


def downgrade() -> None:
    op.drop_column("creator_profiles", "gender")
