"""Live training metadata view; owns no data and changes no source posts or labels."""

from alembic import op

revision = "0019_caption_prose_groups"
down_revision = "0018_matching_inputs"
branch_labels = None
depends_on = None

CREATE_VIEW = r"""
CREATE VIEW content_item_prose_metadata AS
WITH bodies AS (
    SELECT p.id AS post_id, p.creator_id, cp.ml_split AS profile_split,
           regexp_replace(
               regexp_replace(coalesce(p.caption, ''), '#[[:alnum:]_]+', '', 'g'),
               '^[[:space:]]+|[[:space:]]+$', '', 'g'
           ) AS prose_body
    FROM creator_content_items p
    JOIN creator_profiles cp ON cp.id = p.creator_id
), keyed AS (
    SELECT *, CASE WHEN prose_body <> ''
        THEN encode(sha256(convert_to(prose_body, 'UTF8')), 'hex') END AS prose_group_id
    FROM bodies
), groups AS (
    SELECT prose_group_id, count(*) AS prose_group_size,
           count(DISTINCT creator_id) AS prose_creator_count,
           count(DISTINCT profile_split) > 1 AS crosses_profile_splits
    FROM keyed WHERE prose_group_id IS NOT NULL GROUP BY prose_group_id
), split_groups AS (
    SELECT prose_group_id, profile_split, count(*) AS profile_split_group_size
    FROM keyed WHERE prose_group_id IS NOT NULL GROUP BY prose_group_id, profile_split
)
SELECT k.post_id, k.creator_id, k.profile_split,
       'hashtag_removed_exact_v1'::text AS prose_normalization_version,
       k.prose_group_id,
       coalesce(g.prose_group_size, 0) AS prose_group_size,
       coalesce(g.prose_creator_count, 0) AS prose_creator_count,
       coalesce(g.prose_group_size > 1, false) AS is_repeated_prose,
       coalesce(g.crosses_profile_splits, false) AS crosses_profile_splits,
       coalesce(s.profile_split_group_size, 0) AS profile_split_group_size,
       CASE WHEN k.prose_group_id IS NOT NULL AND k.profile_split IS NOT NULL
            THEN 1.0::double precision / s.profile_split_group_size
            ELSE 0.0::double precision END AS profile_sample_weight
FROM keyed k
LEFT JOIN groups g ON g.prose_group_id = k.prose_group_id
LEFT JOIN split_groups s ON s.prose_group_id = k.prose_group_id
    AND s.profile_split IS NOT DISTINCT FROM k.profile_split
"""


def upgrade():
    op.execute(CREATE_VIEW)
    op.execute(
        "COMMENT ON VIEW content_item_prose_metadata IS "
        "'Live exact prose grouping after hashtag removal. Weights do not prevent "
        "cross-split leakage. Annotation splits require dataset-specific weights.'"
    )


def downgrade():
    op.execute("DROP VIEW content_item_prose_metadata")
