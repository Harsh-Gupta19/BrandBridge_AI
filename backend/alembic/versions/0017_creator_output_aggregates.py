"""All-output creator snapshots and recoverable local post-sync work."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0017_creator_output_aggregates"
down_revision = "0016_output02_03_predictions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "creator_output_snapshots",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "creator_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("creator_profiles.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("contract_hash", sa.String(64), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("model_versions", pg.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("summary", pg.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "computed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "creator_id", "contract_hash", "input_digest", name="uq_creator_snapshot_input"
        ),
        sa.CheckConstraint(
            "contract_hash ~ '^[0-9a-f]{64}$' AND input_digest ~ '^[0-9a-f]{64}$'",
            name="ck_creator_snapshot_hashes",
        ),
    )
    op.create_index(
        "ix_creator_snapshot_latest", "creator_output_snapshots", ["creator_id", "computed_at"]
    )
    op.execute(
        "CREATE TRIGGER trg_creator_output_snapshots_immutable BEFORE UPDATE OR DELETE ON creator_output_snapshots FOR EACH ROW EXECUTE FUNCTION output01_reject_history_mutation()"
    )
    op.create_table(
        "content_processing_jobs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "account_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("social_accounts.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("requested_generation", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("processed_generation", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("lease_token", pg.UUID(as_uuid=True)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("error_code", sa.String(80)),
        sa.Column("result", pg.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "status IN ('pending','running','completed','failed')", name="ck_content_job_status"
        ),
        sa.CheckConstraint(
            "requested_generation>=processed_generation AND processed_generation>=0 AND attempts>=0",
            name="ck_content_job_generations",
        ),
    )
    op.create_index("ix_content_job_pending", "content_processing_jobs", ["status", "updated_at"])


def downgrade():
    op.execute(
        "DO $$ BEGIN IF EXISTS(SELECT 1 FROM creator_output_snapshots) OR EXISTS(SELECT 1 FROM content_processing_jobs) THEN RAISE EXCEPTION 'Refusing to discard creator snapshots or processing work'; END IF; END $$"
    )
    op.drop_table("content_processing_jobs")
    op.drop_table("creator_output_snapshots")
