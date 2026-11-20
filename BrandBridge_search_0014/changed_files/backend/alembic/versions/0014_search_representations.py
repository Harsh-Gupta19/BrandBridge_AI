"""Versioned E5 search vectors in Postgres, including encoding provenance."""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision = "0014_search_representations"
down_revision = "0013_brand_vertical"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("creator_representations", sa.Column("source_hash", sa.String(64)))
    for name, length, default in (
        ("encoder_revision", 64, "legacy"), ("recipe_version", 80, "legacy"),
        ("embedding_role", 16, "passage"),
    ):
        op.add_column("creator_representations", sa.Column(
            name, sa.String(length), nullable=False, server_default=sa.text(f"'{default}'"),
        ))
    op.create_check_constraint("ck_creator_repr_role", "creator_representations",
                               "embedding_role IN ('query', 'passage')")
    op.drop_index("uq_repr_current", table_name="creator_representations")
    op.create_index("uq_repr_current", "creator_representations",
                    ["creator_id", "embedding_role"], unique=True,
                    postgresql_where=sa.text("is_current = true"))
    for kind, parent in (("brand", "brand_profiles"), ("campaign", "campaigns")):
        table = f"{kind}_representations"
        op.create_table(
            table,
            sa.Column("id", sa.UUID(), primary_key=True, nullable=False),
            sa.Column(f"{kind}_id", sa.UUID(), sa.ForeignKey(f"{parent}.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("source_text", sa.Text(), nullable=False),
            sa.Column("source_hash", sa.String(64), nullable=False),
            sa.Column("encoder_name", sa.String(80), nullable=False),
            sa.Column("encoder_revision", sa.String(64), nullable=False),
            sa.Column("recipe_version", sa.String(80), nullable=False),
            sa.Column("representation_version", sa.String(32), nullable=False),
            sa.Column("embedding_role", sa.String(16), nullable=False,
                      server_default=sa.text("'passage'")),
            sa.Column("embedding", Vector(384), nullable=False),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.text("now()")),
            sa.CheckConstraint("embedding_role IN ('query', 'passage')",
                               name=f"ck_{kind}_repr_role"),
        )
        op.create_index(f"uq_{kind}_repr_current", table, [f"{kind}_id", "embedding_role"],
                        unique=True, postgresql_where=sa.text("is_current = true"))
        op.create_index(f"ix_{kind}_repr_vec", table, ["embedding"], postgresql_using="hnsw",
                        postgresql_ops={"embedding": "vector_cosine_ops"})


def downgrade() -> None:
    for kind in ("campaign", "brand"):
        op.drop_index(f"ix_{kind}_repr_vec", table_name=f"{kind}_representations")
        op.drop_index(f"uq_{kind}_repr_current", table_name=f"{kind}_representations")
        op.drop_table(f"{kind}_representations")
    op.drop_index("uq_repr_current", table_name="creator_representations")
    # Preserve history, but restore the old invariant of at most one current row per creator.
    op.execute("UPDATE creator_representations SET is_current = false WHERE embedding_role <> 'passage'")
    op.create_index("uq_repr_current", "creator_representations", ["creator_id"], unique=True,
                    postgresql_where=sa.text("is_current = true"))
    op.drop_constraint("ck_creator_repr_role", "creator_representations", type_="check")
    for name in ("embedding_role", "recipe_version", "encoder_revision", "source_hash"):
        op.drop_column("creator_representations", name)
