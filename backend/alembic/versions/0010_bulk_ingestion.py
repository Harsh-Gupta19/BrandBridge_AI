"""Unclaimed research profiles, provisional identities and audited bulk import."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0010_bulk_ingestion"
down_revision = "0009_wall"
branch_labels = None
depends_on = None


def upgrade():
    """Add import identity/audit fields without fabricating platform IDs or users."""
    op.alter_column(
        "creator_profiles", "profile_image_url", existing_type=sa.String(500), type_=sa.Text()
    )
    op.alter_column("creator_profiles", "user_id", existing_type=sa.UUID(), nullable=True)
    op.alter_column(
        "creator_profiles", "travel_willingness", existing_type=sa.Boolean(), nullable=True
    )
    op.add_column("creator_profiles", sa.Column("import_key", sa.String(240), nullable=True))
    op.create_unique_constraint(
        "uq_creator_profiles_import_key", "creator_profiles", ["import_key"]
    )
    op.add_column(
        "creator_profiles",
        sa.Column("import_metadata", JSONB(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.alter_column(
        "social_accounts", "external_account_id", existing_type=sa.String(128), nullable=True
    )
    op.add_column("social_accounts", sa.Column("provisional_key", sa.String(240), nullable=True))
    op.create_unique_constraint(
        "uq_social_accounts_provisional_key", "social_accounts", ["provisional_key"]
    )
    op.add_column("creator_content_items", sa.Column("import_key", sa.String(420), nullable=True))
    op.create_unique_constraint(
        "uq_creator_content_items_import_key", "creator_content_items", ["import_key"]
    )
    op.add_column(
        "creator_content_items",
        sa.Column("source_metadata", JSONB(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_table(
        "ingestion_batches",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("provenance", sa.String(24), nullable=False),
        sa.Column("report", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_sha256", "provenance", name="uq_ingestion_source"),
    )


def downgrade():
    """Restore the original schema only when no imported data would be lost."""
    # Refuse to discard imported identities or silently change unknowns to false.
    bind = op.get_bind()
    for table, condition in [
        (
            "creator_profiles",
            "user_id IS NULL OR travel_willingness IS NULL OR import_key IS NOT NULL",
        ),
        ("social_accounts", "external_account_id IS NULL OR provisional_key IS NOT NULL"),
        ("creator_content_items", "import_key IS NOT NULL"),
        ("ingestion_batches", "true"),
    ]:
        if bind.execute(
            sa.text(f"SELECT EXISTS (SELECT 1 FROM {table} WHERE {condition})")
        ).scalar():
            raise RuntimeError(
                "Downgrade blocked: export imported data and resolve unclaimed identities first"
            )
    if bind.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM creator_profiles WHERE length(profile_image_url) > 500)"
        )
    ).scalar():
        raise RuntimeError("Downgrade blocked: profile image URLs exceed original limit")
    op.alter_column(
        "creator_profiles", "profile_image_url", existing_type=sa.Text(), type_=sa.String(500)
    )
    op.drop_table("ingestion_batches")
    op.drop_column("creator_content_items", "source_metadata")
    op.drop_constraint(
        "uq_creator_content_items_import_key", "creator_content_items", type_="unique"
    )
    op.drop_column("creator_content_items", "import_key")
    op.drop_constraint("uq_social_accounts_provisional_key", "social_accounts", type_="unique")
    op.drop_column("social_accounts", "provisional_key")
    op.alter_column(
        "social_accounts", "external_account_id", existing_type=sa.String(128), nullable=False
    )
    op.drop_column("creator_profiles", "import_metadata")
    op.drop_constraint("uq_creator_profiles_import_key", "creator_profiles", type_="unique")
    op.drop_column("creator_profiles", "import_key")
    op.alter_column(
        "creator_profiles", "travel_willingness", existing_type=sa.Boolean(), nullable=False
    )
    op.alter_column("creator_profiles", "user_id", existing_type=sa.UUID(), nullable=False)
