"""Creator-level train / validation / test split for model work.

creator_profiles gains ml_split ('train' | 'validation' | 'test', NULL = not in the split) and
ml_split_assigned_at. The split is assigned once by backend/scripts/creator_splits.py and never
changed; creators added later keep NULL. Nothing in the API reads or returns these columns.
"""

import sqlalchemy as sa

from alembic import op

revision = "0016_creator_ml_split"
down_revision = "0015_content_intelligence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("creator_profiles", sa.Column("ml_split", sa.String(16)))
    op.add_column("creator_profiles",
                  sa.Column("ml_split_assigned_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_creator_ml_split", "creator_profiles",
        "ml_split IS NULL OR ml_split IN ('train', 'validation', 'test')")
    op.create_check_constraint(
        "ck_creator_ml_split_assigned", "creator_profiles",
        "(ml_split IS NULL) = (ml_split_assigned_at IS NULL)")
    op.create_index("ix_creator_ml_split", "creator_profiles", ["ml_split"],
                    postgresql_where=sa.text("ml_split IS NOT NULL"))


def downgrade() -> None:
    op.execute("""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM creator_profiles WHERE ml_split IS NOT NULL) THEN
                RAISE EXCEPTION 'Creators have an ml_split: export it (creator_splits.py export) before downgrading 0016';
            END IF;
        END
        $guard$;
    """)
    op.drop_index("ix_creator_ml_split", table_name="creator_profiles")
    op.drop_constraint("ck_creator_ml_split_assigned", "creator_profiles", type_="check")
    op.drop_constraint("ck_creator_ml_split", "creator_profiles", type_="check")
    op.drop_column("creator_profiles", "ml_split_assigned_at")
    op.drop_column("creator_profiles", "ml_split")
