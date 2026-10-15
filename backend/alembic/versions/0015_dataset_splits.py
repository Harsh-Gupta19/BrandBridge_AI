"""Versioned creator-separated classification splits."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015_dataset_splits"
down_revision = "0014_classification_datasets"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "classification_splits",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "dataset_id", sa.UUID(), sa.ForeignKey("classification_datasets.id"), nullable=False
        ),
        sa.Column(
            "reference_id",
            sa.UUID(),
            sa.ForeignKey("classification_reference_sets.id"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("settings", JSONB(), nullable=False),
        sa.Column("report", JSONB(), nullable=False),
        sa.Column("created_by", sa.String(160), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("dataset_id", "version", name="uq_classification_split_version"),
    )
    op.create_index("ix_classification_splits_dataset_id", "classification_splits", ["dataset_id"])
    op.create_table(
        "classification_split_memberships",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "split_id",
            sa.UUID(),
            sa.ForeignKey("classification_splits.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("post_id", sa.String(250), nullable=False),
        sa.Column("partition", sa.String(20), nullable=False),
        sa.Column("group_id", sa.String(64), nullable=False),
        sa.UniqueConstraint("split_id", "post_id", name="uq_classification_split_post"),
        sa.CheckConstraint(
            "partition IN ('train','development','test')", name="ck_classification_split_partition"
        ),
    )
    op.create_index(
        "ix_classification_split_memberships_split_id",
        "classification_split_memberships",
        ["split_id"],
    )
    op.create_index(
        "ix_classification_split_memberships_group_id",
        "classification_split_memberships",
        ["group_id"],
    )


def downgrade():
    op.drop_table("classification_split_memberships")
    op.drop_table("classification_splits")
