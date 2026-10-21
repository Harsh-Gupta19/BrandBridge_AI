"""Brand presence: brand setup (D01 -> D04), brand social accounts and campaign additions.

From the V6 data map ("V6 Changes", proposed there as 0010_brand_presence; 0010 was taken by
creator setup):

- brand_profiles: company, contact and billing fields, completeness, publishing, setup progress
  (status, setup_step, completed_steps, field_sources), brand search (search_tsv), a
  case-insensitive unique brand name and the GSTIN / payment-terms checks.
- brand_products: price, status (ACTIVE | RETIRED) and retired_at.
- social_accounts: creator_id becomes profile_id with profile_kind (CREATOR | BRAND), so brands
  connect accounts in the same table. The foreign key to creator_profiles is replaced by
  triggers that check the owner exists and remove a profile's accounts when it is deleted.
  external_account_id may be NULL for a brand Instagram added by handle.
- social_connections: profile_kind and brand_id for brand connections.
- collaborations: paid_at (the "pays within N days" trust number).
- campaigns: product_id, is_discoverable, setup_step; campaign_requirements: exclusivity.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0011_brand_presence"
down_revision = "0010_creator_setup"
branch_labels = None
depends_on = None

SEARCH_TSV = (
    "to_tsvector('simple', coalesce(brand_name,'') || ' ' || coalesce(industry,'') || ' ' || "
    "coalesce(city,'') || ' ' || coalesce(description,''))"
)

PROFILE_CHECK = """
CREATE FUNCTION social_profile_check() RETURNS trigger AS $$
BEGIN
  IF NEW.profile_kind = 'CREATOR'
     AND NOT EXISTS (SELECT 1 FROM creator_profiles WHERE id = NEW.profile_id) THEN
    RAISE EXCEPTION 'social_accounts.profile_id % is not a creator profile', NEW.profile_id;
  ELSIF NEW.profile_kind = 'BRAND'
     AND NOT EXISTS (SELECT 1 FROM brand_profiles WHERE id = NEW.profile_id) THEN
    RAISE EXCEPTION 'social_accounts.profile_id % is not a brand profile', NEW.profile_id;
  ELSIF NEW.profile_kind NOT IN ('CREATOR', 'BRAND') THEN
    RAISE EXCEPTION 'unknown profile_kind %', NEW.profile_kind;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER trg_social_profile_check BEFORE INSERT OR UPDATE OF profile_id, profile_kind
  ON social_accounts FOR EACH ROW EXECUTE FUNCTION social_profile_check();

CREATE FUNCTION social_profile_cleanup() RETURNS trigger AS $$
BEGIN
  DELETE FROM social_accounts WHERE profile_kind = TG_ARGV[0] AND profile_id = OLD.id;
  RETURN OLD;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER trg_creator_profile_social_cleanup AFTER DELETE ON creator_profiles
  FOR EACH ROW EXECUTE FUNCTION social_profile_cleanup('CREATOR');
CREATE TRIGGER trg_brand_profile_social_cleanup AFTER DELETE ON brand_profiles
  FOR EACH ROW EXECUTE FUNCTION social_profile_cleanup('BRAND');
"""

DROP_PROFILE_CHECK = """
DROP TRIGGER IF EXISTS trg_brand_profile_social_cleanup ON brand_profiles;
DROP TRIGGER IF EXISTS trg_creator_profile_social_cleanup ON creator_profiles;
DROP TRIGGER IF EXISTS trg_social_profile_check ON social_accounts;
DROP FUNCTION IF EXISTS social_profile_cleanup();
DROP FUNCTION IF EXISTS social_profile_check();
"""


def upgrade() -> None:
    # ---- brand_profiles -----------------------------------------------------
    for column in (
        sa.Column("logo_uri", sa.String(length=500), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column(
            "country_code", sa.CHAR(length=2), server_default=sa.text("'IN'"), nullable=False
        ),
        sa.Column("contact_name", sa.String(length=160), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column(
            "default_payment_terms_days",
            sa.SmallInteger(),
            server_default=sa.text("14"),
            nullable=False,
        ),
        sa.Column(
            "completeness_score", sa.Numeric(4, 3), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("is_discoverable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("website_verified_at", sa.DateTime(timezone=True), nullable=True),
        # Brand setup progress (mirrors creator_profiles; values are the API enums).
        sa.Column(
            "status", sa.String(length=16), server_default=sa.text("'NOT_STARTED'"), nullable=False
        ),
        sa.Column(
            "setup_step",
            sa.String(length=24),
            server_default=sa.text("'CONNECT_ACCOUNTS'"),
            nullable=False,
        ),
        sa.Column(
            "completed_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column(
            "field_sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "search_tsv",
            postgresql.TSVECTOR(),
            sa.Computed(SEARCH_TSV, persisted=True),
            nullable=True,
        ),
    ):
        op.add_column("brand_profiles", column)
    op.create_check_constraint(
        "ck_brand_gstin_format",
        "brand_profiles",
        "gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$'",
    )
    op.create_check_constraint(
        "ck_brand_payment_terms",
        "brand_profiles",
        "default_payment_terms_days BETWEEN 0 AND 120",
    )
    op.create_index(
        "uq_brand_name_ci", "brand_profiles", [sa.text("lower(brand_name)")], unique=True
    )
    op.create_index("ix_brand_search", "brand_profiles", ["search_tsv"], postgresql_using="gin")
    op.create_index(
        "ix_brand_discoverable",
        "brand_profiles",
        ["is_discoverable"],
        postgresql_where=sa.text("is_discoverable = true"),
    )

    # ---- brand_products -----------------------------------------------------
    op.add_column("brand_products", sa.Column("price_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "brand_products",
        sa.Column(
            "status", sa.String(length=12), server_default=sa.text("'ACTIVE'"), nullable=False
        ),
    )
    op.add_column(
        "brand_products", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_brand_product_price", "brand_products", "price_inr IS NULL OR price_inr >= 0"
    )

    # ---- social_accounts: one owner column for creators and brands -----------
    op.drop_constraint("social_accounts_creator_id_fkey", "social_accounts", type_="foreignkey")
    op.drop_index("ix_social_creator", table_name="social_accounts")
    op.alter_column("social_accounts", "creator_id", new_column_name="profile_id")
    op.add_column(
        "social_accounts",
        sa.Column(
            "profile_kind", sa.String(length=8), server_default=sa.text("'CREATOR'"), nullable=False
        ),
    )
    op.alter_column(
        "social_accounts", "external_account_id", existing_type=sa.String(length=128), nullable=True
    )
    op.create_check_constraint(
        "ck_social_external_id",
        "social_accounts",
        "external_account_id IS NOT NULL OR profile_kind = 'BRAND'",
    )
    op.create_index("ix_social_profile", "social_accounts", ["profile_kind", "profile_id"])
    # Handle lookups: the adapters find an account by handle when it has no platform id yet.
    op.create_index("ix_social_handle", "social_accounts", ["platform", sa.text("lower(handle)")])
    # An account's identity is its platform id (uq_social_platform_account); handles can repeat,
    # because people rename accounts and a platform can give one account different ids per app.
    # Only an account saved without an id (a brand's Instagram added by handle) is identified
    # by its handle, so the handle is unique there.
    op.create_index(
        "uq_social_handle_only",
        "social_accounts",
        ["platform", sa.text("lower(handle)")],
        unique=True,
        postgresql_where=sa.text("external_account_id IS NULL"),
    )
    op.execute(PROFILE_CHECK)

    # ---- social_connections: brand connections -------------------------------
    op.add_column(
        "social_connections",
        sa.Column(
            "profile_kind", sa.String(length=8), server_default=sa.text("'CREATOR'"), nullable=False
        ),
    )
    op.add_column("social_connections", sa.Column("brand_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "social_connections_brand_id_fkey",
        "social_connections",
        "brand_profiles",
        ["brand_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # ---- collaborations -----------------------------------------------------
    op.add_column("collaborations", sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True))

    # ---- campaigns ----------------------------------------------------------
    op.add_column("campaigns", sa.Column("product_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "campaigns_product_id_fkey",
        "campaigns",
        "brand_products",
        ["product_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "campaigns",
        sa.Column("is_discoverable", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "setup_step", sa.String(length=16), server_default=sa.text("'DESCRIBE'"), nullable=False
        ),
    )
    op.create_index("ix_campaign_brand", "campaigns", ["brand_profile_id", "updated_at"])
    op.add_column(
        "campaign_requirements", sa.Column("exclusivity_days", sa.SmallInteger(), nullable=True)
    )
    op.add_column(
        "campaign_requirements",
        sa.Column("exclusivity_scope", sa.String(length=120), nullable=True),
    )
    op.create_check_constraint(
        "ck_campaign_exclusivity_days",
        "campaign_requirements",
        "exclusivity_days IS NULL OR exclusivity_days BETWEEN 0 AND 365",
    )


def downgrade() -> None:
    op.drop_constraint("ck_campaign_exclusivity_days", "campaign_requirements", type_="check")
    op.drop_column("campaign_requirements", "exclusivity_scope")
    op.drop_column("campaign_requirements", "exclusivity_days")
    op.drop_index("ix_campaign_brand", table_name="campaigns")
    op.drop_column("campaigns", "setup_step")
    op.drop_column("campaigns", "is_discoverable")
    op.drop_constraint("campaigns_product_id_fkey", "campaigns", type_="foreignkey")
    op.drop_column("campaigns", "product_id")

    op.drop_column("collaborations", "paid_at")

    op.drop_constraint("social_connections_brand_id_fkey", "social_connections", type_="foreignkey")
    op.drop_column("social_connections", "brand_id")
    op.drop_column("social_connections", "profile_kind")

    # Brand accounts can't go back into a creator-only table.
    op.execute(DROP_PROFILE_CHECK)
    op.execute("DELETE FROM social_accounts WHERE profile_kind <> 'CREATOR'")
    op.drop_index("uq_social_handle_only", table_name="social_accounts")
    op.drop_index("ix_social_handle", table_name="social_accounts")
    op.drop_index("ix_social_profile", table_name="social_accounts")
    op.drop_constraint("ck_social_external_id", "social_accounts", type_="check")
    op.alter_column(
        "social_accounts",
        "external_account_id",
        existing_type=sa.String(length=128),
        nullable=False,
    )
    op.drop_column("social_accounts", "profile_kind")
    op.alter_column("social_accounts", "profile_id", new_column_name="creator_id")
    op.create_index("ix_social_creator", "social_accounts", ["creator_id"])
    op.create_foreign_key(
        "social_accounts_creator_id_fkey",
        "social_accounts",
        "creator_profiles",
        ["creator_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("ck_brand_product_price", "brand_products", type_="check")
    op.drop_column("brand_products", "retired_at")
    op.drop_column("brand_products", "status")
    op.drop_column("brand_products", "price_inr")

    op.drop_index("ix_brand_discoverable", table_name="brand_profiles")
    op.drop_index("ix_brand_search", table_name="brand_profiles")
    op.drop_index("uq_brand_name_ci", table_name="brand_profiles")
    op.drop_constraint("ck_brand_payment_terms", "brand_profiles", type_="check")
    op.drop_constraint("ck_brand_gstin_format", "brand_profiles", type_="check")
    for column in (
        "search_tsv",
        "field_sources",
        "completed_steps",
        "setup_step",
        "status",
        "website_verified_at",
        "published_at",
        "is_discoverable",
        "completeness_score",
        "default_payment_terms_days",
        "gstin",
        "contact_email",
        "contact_name",
        "country_code",
        "city",
        "logo_uri",
    ):
        op.drop_column("brand_profiles", column)
