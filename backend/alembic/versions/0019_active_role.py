"""Active role (after 0018_matching_inputs): the role a dual-role user last worked in.

users
  active_role    CREATOR | BRAND; NULL = no choice stored yet (GET /auth/me then uses the
                 default rule: the role whose profile is furthest along, CREATOR on a tie).
                 Written by PUT /auth/me/active-role. It is a preference only: every request
                 still sends X-Active-Role and access is checked against user_roles.

No backfill. Downgrade drops the column (only a preference is lost).
"""

import sqlalchemy as sa

from alembic import op

revision = "0019_active_role"
down_revision = "0018_matching_inputs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("active_role", sa.String(length=16), nullable=True))
    op.create_check_constraint(
        "ck_users_active_role",
        "users",
        "active_role IS NULL OR active_role IN ('CREATOR', 'BRAND')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_active_role", "users", type_="check")
    op.drop_column("users", "active_role")
