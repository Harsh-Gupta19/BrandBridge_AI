"""Product vectors, discovery's campaign columns, score pinning, label provenance, gender visibility.

Build Manual v1.2 Supplement, Part 5, rebased on 0014_search_representations (Global Search),
which already created ``campaign_representations`` and ``brand_representations`` with the E5
role column. Discovery shares the campaign table (role ``query``) and adds:

- brand_product_representations: one versioned vector per product (brand names masked in the
  text, see services/campaign_representation.py), one current row per product, HNSW index.
- campaign_representations.product_id / product_repr_id / text_source: which product text
  filled the campaign text, or BRAND_FALLBACK when the brand description did. NULL on the
  search rows.
- match_scores.campaign_representation_version: the fourth version string on every score, so
  both sides of the similarity are pinned.
- creator_profiles.gender_visible: the "show on my card" switch next to gender (B03).
- pair_labels.ai_assisted: a human rating made with AI help, so evaluation can report it apart.

Value sets that need no DDL: documents.owner_type gains PRODUCT and document_type gains
PRODUCT_SHEET; eligibility_exclusions.rule_code is listed in app/domain/vocab.py.
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision = "0015_representations_and_labels"
down_revision = "0014_search_representations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. product vectors ---------------------------------------------------------------
    op.create_table(
        "brand_product_representations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("product_id", sa.UUID(), nullable=False),
        sa.Column("representation_version", sa.String(length=32), nullable=False),
        sa.Column("encoder_name", sa.String(length=80), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column("has_description", sa.Boolean(), nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["product_id"], ["brand_products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_prod_repr_current",
        "brand_product_representations",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("is_current = true"),
    )
    op.create_index(
        "ix_prod_repr_vec",
        "brand_product_representations",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    # 2. discovery's columns on the shared campaign table --------------------------------
    op.add_column("campaign_representations", sa.Column("product_id", sa.UUID(), nullable=True))
    op.add_column(
        "campaign_representations", sa.Column("product_repr_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "campaign_representations", sa.Column("text_source", sa.String(length=16), nullable=True)
    )
    op.create_foreign_key(
        "fk_camp_repr_product",
        "campaign_representations",
        "brand_products",
        ["product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_camp_repr_product_repr",
        "campaign_representations",
        "brand_product_representations",
        ["product_repr_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_camp_repr_text_source",
        "campaign_representations",
        "text_source IS NULL OR text_source IN ('PRODUCT', 'BRAND_FALLBACK')",
    )

    # 3. pin the campaign side of every score ------------------------------------------
    op.add_column(
        "match_scores",
        sa.Column("campaign_representation_version", sa.String(length=32), nullable=True),
    )

    # 4. gender visibility (B03) ---------------------------------------------------------
    op.add_column(
        "creator_profiles",
        sa.Column("gender_visible", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    # 5. label provenance ----------------------------------------------------------------
    op.add_column(
        "pair_labels",
        sa.Column("ai_assisted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("pair_labels", "ai_assisted")
    op.drop_column("creator_profiles", "gender_visible")
    op.drop_column("match_scores", "campaign_representation_version")
    op.drop_constraint("ck_camp_repr_text_source", "campaign_representations", type_="check")
    op.drop_constraint("fk_camp_repr_product_repr", "campaign_representations", type_="foreignkey")
    op.drop_constraint("fk_camp_repr_product", "campaign_representations", type_="foreignkey")
    op.drop_column("campaign_representations", "text_source")
    op.drop_column("campaign_representations", "product_repr_id")
    op.drop_column("campaign_representations", "product_id")
    op.drop_index(
        "ix_prod_repr_vec",
        table_name="brand_product_representations",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_index(
        "uq_prod_repr_current",
        table_name="brand_product_representations",
        postgresql_where=sa.text("is_current = true"),
    )
    op.drop_table("brand_product_representations")
