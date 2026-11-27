"""Matching inputs (after 0017_rag_documents): brand split, campaign terms the rules need, FAIL vs REVIEW, evidence sources.

Matching v3 adds no table. It uses the matching tables of 0007 (match_scores, match_evidence,
eligibility_exclusions, experiment_runs) and adds only the columns that a rule, a screen or
traceability needs:

brand_profiles
  ml_split, ml_split_assigned_at   brand-level train / validation / test split (same shape as the
                                   creator split of 0016). Restored from the data freeze's
                                   splits_v1.json by scripts/brand_splits.py; NULL = brand created
                                   after the freeze.
  ck_brand_vertical                widened: the 12 legacy verticals OR a taxonomy 1.1-draft
                                   category id (new writes store ids; old values stay valid).
campaign_requirements
  collaboration_model              PAID | AFFILIATE | BARTER | GIFTING (the CollaborationType /
                                   creator_preferences.preferred_models vocabulary); rule R10.
                                   BARTER_PLUS_FEE is not supported (data is remapped, not stored).
  deliverables                     [{"content_type": "INSTAGRAM_REEL", "count": 1}, ...];
                                   package price (R5) and partial coverage (R3).
  strict_budget                    true: the budget stretch is off (limit = budget).
eligibility_exclusions
  outcome                          FAIL | REVIEW; NULL = a row written before 0018.
match_evidence
  source_table, source_id          the row a shown number came from.
creator_content_clusters
  engagement                       median views / engagement of the cluster's posts and lift.
pair_labels
  ml_split                         train | validation | test: the split of the label's campaign
                                   (its brand's split), stored on the label. The existing labels
                                   are marked 'test' by scripts/pair_label_splits.py; the loader
                                   sets it on every new label. NULL = not yet marked.

Downgrade is refused while any of these columns holds data (export first), and while a brand
vertical uses a taxonomy id that the 0013 check would reject.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID

from alembic import op

revision = "0018_matching_inputs"
down_revision = "0017_rag_documents"
branch_labels = None
depends_on = None

LEGACY_VERTICALS = (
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
# Selectable category ids of backend/app/core/taxonomy/brandbridge_taxonomy.json (1.1-draft).
TAXONOMY_CATEGORY_IDS = (
    "food_and_cooking",
    "health_and_wellness",
    "beauty_and_personal_care",
    "fashion",
    "travel",
    "tech_and_gadgets",
    "music_and_dance",
    "comedy",
    "film_and_tv",
    "kids_and_parenting",
    "education_and_finance",
    "lifestyle_and_daily_life",
    "spirituality_and_motivation",
    "other",
)
# Exactly the creator vocabulary (CollaborationType). BARTER_PLUS_FEE is not supported: legacy
# values in creator_preferences.preferred_models are remapped by a script, never stored here.
COLLABORATION_MODELS = ("PAID", "AFFILIATE", "BARTER", "GIFTING")


def _in(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _vertical_check(values) -> str:
    return f"vertical IS NULL OR vertical IN ({_in(values)})"


def upgrade() -> None:
    # brand_profiles: split (same shape as creator_profiles in 0016) and the wider vertical check.
    op.add_column("brand_profiles", sa.Column("ml_split", sa.String(16)))
    op.add_column("brand_profiles", sa.Column("ml_split_assigned_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_brand_ml_split",
        "brand_profiles",
        "ml_split IS NULL OR ml_split IN ('train', 'validation', 'test')",
    )
    op.create_check_constraint(
        "ck_brand_ml_split_assigned",
        "brand_profiles",
        "(ml_split IS NULL) = (ml_split_assigned_at IS NULL)",
    )
    op.create_index(
        "ix_brand_ml_split",
        "brand_profiles",
        ["ml_split"],
        postgresql_where=sa.text("ml_split IS NOT NULL"),
    )
    op.drop_constraint("ck_brand_vertical", "brand_profiles", type_="check")
    op.create_check_constraint(
        "ck_brand_vertical",
        "brand_profiles",
        _vertical_check(
            LEGACY_VERTICALS + tuple(v for v in TAXONOMY_CATEGORY_IDS if v not in LEGACY_VERTICALS)
        ),
    )

    # campaign_requirements: the three terms the rules need, confirmed on D08.
    op.add_column(
        "campaign_requirements", sa.Column("collaboration_model", sa.String(16), nullable=True)
    )
    op.add_column(
        "campaign_requirements",
        sa.Column("deliverables", JSONB(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "campaign_requirements",
        sa.Column("strict_budget", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_check_constraint(
        "ck_req_collaboration_model",
        "campaign_requirements",
        f"collaboration_model IS NULL OR collaboration_model IN ({_in(COLLABORATION_MODELS)})",
    )
    op.create_check_constraint(
        "ck_req_deliverables_array", "campaign_requirements", "jsonb_typeof(deliverables) = 'array'"
    )

    # eligibility_exclusions: FAIL vs REVIEW made explicit (NULL = written before 0018).
    op.add_column("eligibility_exclusions", sa.Column("outcome", sa.String(8), nullable=True))
    op.create_check_constraint(
        "ck_excl_outcome",
        "eligibility_exclusions",
        "outcome IS NULL OR outcome IN ('FAIL', 'REVIEW')",
    )
    op.create_index(
        "ix_excl_campaign_outcome",
        "eligibility_exclusions",
        ["campaign_id", "outcome", "rule_code"],
    )

    # match_evidence: which row a shown number came from.
    op.add_column("match_evidence", sa.Column("source_table", sa.String(48), nullable=True))
    op.add_column(
        "match_evidence", sa.Column("source_id", PostgresUUID(as_uuid=True), nullable=True)
    )

    # creator_content_clusters: engagement of the cluster's posts.
    op.add_column("creator_content_clusters", sa.Column("engagement", JSONB(), nullable=True))

    # pair_labels: the split the label belongs to (= its campaign's brand split).
    op.add_column("pair_labels", sa.Column("ml_split", sa.String(16), nullable=True))
    op.create_check_constraint(
        "ck_pair_label_ml_split",
        "pair_labels",
        "ml_split IS NULL OR ml_split IN ('train', 'validation', 'test')",
    )
    op.create_index(
        "ix_pair_label_ml_split",
        "pair_labels",
        ["ml_split", "label_source"],
        postgresql_where=sa.text("ml_split IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute(f"""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM brand_profiles WHERE ml_split IS NOT NULL) THEN
                RAISE EXCEPTION 'Brands have an ml_split: export it (brand_splits.py export) before downgrading 0018';
            END IF;
            IF EXISTS (SELECT 1 FROM brand_profiles
                       WHERE vertical IS NOT NULL AND vertical NOT IN ({_in(LEGACY_VERTICALS)})) THEN
                RAISE EXCEPTION 'Brands use taxonomy vertical ids: map them back to the 12 legacy verticals before downgrading 0018';
            END IF;
            IF EXISTS (SELECT 1 FROM campaign_requirements
                       WHERE collaboration_model IS NOT NULL OR deliverables <> '[]'::jsonb
                          OR strict_budget) THEN
                RAISE EXCEPTION 'Campaign requirements use 0018 terms: export them before downgrading 0018';
            END IF;
            IF EXISTS (SELECT 1 FROM eligibility_exclusions WHERE outcome IS NOT NULL)
               OR EXISTS (SELECT 1 FROM match_evidence
                          WHERE source_table IS NOT NULL OR source_id IS NOT NULL)
               OR EXISTS (SELECT 1 FROM creator_content_clusters WHERE engagement IS NOT NULL)
               OR EXISTS (SELECT 1 FROM pair_labels WHERE ml_split IS NOT NULL) THEN
                RAISE EXCEPTION 'Matching rows use 0018 columns: regenerate or clear them before downgrading 0018';
            END IF;
        END
        $guard$;
    """)
    op.drop_index("ix_pair_label_ml_split", table_name="pair_labels")
    op.drop_constraint("ck_pair_label_ml_split", "pair_labels", type_="check")
    op.drop_column("pair_labels", "ml_split")
    op.drop_column("creator_content_clusters", "engagement")
    op.drop_column("match_evidence", "source_id")
    op.drop_column("match_evidence", "source_table")
    op.drop_index("ix_excl_campaign_outcome", table_name="eligibility_exclusions")
    op.drop_constraint("ck_excl_outcome", "eligibility_exclusions", type_="check")
    op.drop_column("eligibility_exclusions", "outcome")
    op.drop_constraint("ck_req_deliverables_array", "campaign_requirements", type_="check")
    op.drop_constraint("ck_req_collaboration_model", "campaign_requirements", type_="check")
    op.drop_column("campaign_requirements", "strict_budget")
    op.drop_column("campaign_requirements", "deliverables")
    op.drop_column("campaign_requirements", "collaboration_model")
    op.drop_constraint("ck_brand_vertical", "brand_profiles", type_="check")
    op.create_check_constraint(
        "ck_brand_vertical", "brand_profiles", _vertical_check(LEGACY_VERTICALS)
    )
    op.drop_index("ix_brand_ml_split", table_name="brand_profiles")
    op.drop_constraint("ck_brand_ml_split_assigned", "brand_profiles", type_="check")
    op.drop_constraint("ck_brand_ml_split", "brand_profiles", type_="check")
    op.drop_column("brand_profiles", "ml_split_assigned_at")
    op.drop_column("brand_profiles", "ml_split")
