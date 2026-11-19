"""Isolated research schema; never registered with production ORM metadata."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = sa.MetaData(schema="annotation")
# Reference-only stubs; application source tables are restored from frozen v2 DDL.
sa.Table(
    "creator_content_items",
    metadata,
    sa.Column("id", UUID(as_uuid=False), primary_key=True),
    schema="public",
)
sa.Table(
    "creator_profiles",
    metadata,
    sa.Column("id", UUID(as_uuid=False), primary_key=True),
    schema="public",
)

taxonomy_versions = sa.Table(
    "content_taxonomy_versions",
    metadata,
    sa.Column("id", sa.String(64), primary_key=True),
    sa.Column("display_version", sa.String(32), nullable=False),
    sa.Column("source_sha256", sa.String(64), nullable=False),
    sa.Column("definition", JSONB, nullable=False),
    sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    ),
)
terms = sa.Table(
    "content_taxonomy_terms",
    metadata,
    sa.Column(
        "taxonomy_id",
        sa.String(64),
        sa.ForeignKey(taxonomy_versions.c.id),
        primary_key=True,
    ),
    sa.Column("kind", sa.String(32), primary_key=True),
    sa.Column("id", sa.String(160), primary_key=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("parent_id", sa.String(160)),
    sa.Column("definition", sa.Text),
    sa.Column("rules", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    sa.CheckConstraint(
        "kind IN ('category','subcategory','subject_tag','editorial_format','intent','commercial_intent','language')",
        name="ck_term_kind",
    ),
)
runs = sa.Table(
    "content_annotation_runs",
    metadata,
    sa.Column("id", sa.String(80), primary_key=True),
    sa.Column(
        "taxonomy_id",
        sa.String(64),
        sa.ForeignKey(taxonomy_versions.c.id),
        nullable=False,
    ),
    sa.Column("source", sa.String(32), nullable=False),
    sa.Column("config", JSONB, nullable=False),
    sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    ),
)
annotations = sa.Table(
    "content_post_annotations",
    metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("post_id", UUID(as_uuid=False), nullable=False),
    sa.Column("run_id", sa.String(80), sa.ForeignKey(runs.c.id), nullable=False),
    sa.Column(
        "taxonomy_id",
        sa.String(64),
        sa.ForeignKey(taxonomy_versions.c.id),
        nullable=False,
    ),
    sa.Column("caption_sha256", sa.String(64), nullable=False),
    sa.Column("category_id", sa.String(160)),
    sa.Column("subcategory_id", sa.String(160)),
    sa.Column("secondary_category_id", sa.String(160)),
    sa.Column("secondary_subcategory_id", sa.String(160)),
    sa.Column(
        "subject_tag_ids", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    ),
    sa.Column(
        "editorial_format_ids",
        JSONB,
        nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    ),
    sa.Column("topics", JSONB),
    sa.Column("hashtags", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    sa.Column("intent_id", sa.String(160)),
    sa.Column("commercial_intent_id", sa.String(160)),
    sa.Column("language_id", sa.String(160)),
    sa.Column("language_detail", sa.Text),
    sa.Column("script", sa.String(32)),
    sa.Column("original_style", sa.Text),
    sa.Column("original_purpose", sa.Text),
    sa.Column("intended_audience", sa.Text),
    sa.Column("status", sa.String(24), nullable=False),
    sa.Column("is_current", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column("field_metadata", JSONB, nullable=False),
    sa.Column("original_labels", JSONB, nullable=False),
    sa.Column("mapping_metadata", JSONB, nullable=False),
    sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    ),
    sa.UniqueConstraint("post_id", "run_id", name="uq_annotation_post_run"),
    sa.ForeignKeyConstraint(
        ["post_id"],
        ["public.creator_content_items.id"],
        name="fk_annotation_post",
        ondelete="CASCADE",
    ),
    sa.CheckConstraint(
        "status IN ('imported_partial','imported_finalized','model_prediction','human_reviewed')",
        name="ck_annotation_status",
    ),
    sa.CheckConstraint(
        "jsonb_typeof(subject_tag_ids) = 'array' AND jsonb_typeof(editorial_format_ids) = 'array' AND jsonb_typeof(hashtags) = 'array'",
        name="ck_annotation_arrays",
    ),
    sa.CheckConstraint(
        "jsonb_array_length(editorial_format_ids) <= 2",
        name="ck_editorial_format_limit",
    ),
    sa.Index(
        "uq_annotation_current",
        "post_id",
        unique=True,
        postgresql_where=sa.text("is_current = true"),
    ),
    sa.Index("ix_annotation_category", "category_id"),
    sa.Index("ix_annotation_tags", "subject_tag_ids", postgresql_using="gin"),
    sa.Index("ix_annotation_formats", "editorial_format_ids", postgresql_using="gin"),
)
membership = sa.Table(
    "dataset_membership",
    metadata,
    sa.Column("post_id", UUID(as_uuid=False), primary_key=True),
    sa.Column("creator_id", UUID(as_uuid=False), nullable=False),
    sa.Column("identity_group", UUID(as_uuid=False), nullable=False),
    sa.Column("partition", sa.String(16), nullable=False),
    sa.Column("inclusion_source", sa.String(40), nullable=False),
    sa.Column("data_provenance", sa.String(32), nullable=False),
    sa.Column("explored", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column("split_version", sa.String(64), nullable=False),
    sa.ForeignKeyConstraint(
        ["post_id"],
        ["public.creator_content_items.id"],
        name="fk_membership_post",
        ondelete="CASCADE",
    ),
    sa.ForeignKeyConstraint(
        ["creator_id"], ["public.creator_profiles.id"], name="fk_membership_creator"
    ),
    sa.CheckConstraint(
        "partition IN ('train','validation')", name="ck_dataset_partition"
    ),
    sa.CheckConstraint(
        "inclusion_source IN ('v2_category','inferred_from_subcategory')",
        name="ck_dataset_inclusion",
    ),
    sa.Index("ix_dataset_creator", "creator_id"),
)
