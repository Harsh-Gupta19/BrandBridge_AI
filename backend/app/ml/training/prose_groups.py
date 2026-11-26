"""Training-only reader with explicit dataset-specific duplicate weights."""

from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.sql.elements import TextClause

SplitSource = Literal["profile", "annotation"]


def caption_training_statement(split_source: SplitSource = "profile") -> TextClause:
    """Read all splits together so overlap flags see held-out captions too.

    The default split is the creator-level profile split (``creator_profiles.ml_split``),
    the source of truth for model work; it needs only application tables and the
    ``content_item_prose_metadata`` view. ``split_source="annotation"`` is an explicit
    research option: it joins ``annotation.dataset_membership``, a local-only schema that
    is not part of the application's migrations. Weights cover the selected dataset
    across platforms and provenance, separately within each split.
    """
    if split_source == "annotation":
        membership = "JOIN annotation.dataset_membership d ON d.post_id = p.id"
        split = "d.partition"
    elif split_source == "profile":
        membership = ""
        split = "m.profile_split"
    else:
        raise ValueError("split_source must be 'profile' or 'annotation'")
    return text(f"""
        WITH dataset AS (
            SELECT p.id AS post_id, p.creator_id, p.caption, p.data_provenance,
                   s.platform, {split} AS split, m.prose_group_id,
                   m.prose_normalization_version, m.prose_group_size,
                   m.is_repeated_prose, m.prose_creator_count
            FROM creator_content_items p
            JOIN content_item_prose_metadata m ON m.post_id = p.id
            LEFT JOIN social_accounts s ON s.id = p.social_account_id
            {membership}
        ), counted AS (
            SELECT *, count(*) OVER (PARTITION BY prose_group_id, split) AS split_group_size,
                   bool_or(split = 'train') OVER (PARTITION BY prose_group_id) AS seen_in_train,
                   bool_or(split = 'validation') OVER (PARTITION BY prose_group_id)
                       AS seen_in_validation,
                   bool_or(split = 'test') OVER (PARTITION BY prose_group_id) AS seen_in_test
            FROM dataset
        )
        SELECT *, CASE WHEN prose_group_id IS NOT NULL AND split IS NOT NULL
                       THEN 1.0::double precision / split_group_size ELSE 0.0 END
                       AS sample_weight,
               coalesce(prose_group_id IS NOT NULL AND
                   ((seen_in_train AND seen_in_validation) OR
                    (seen_in_train AND seen_in_test) OR
                    (seen_in_validation AND seen_in_test)), false) AS crosses_splits,
               coalesce(prose_group_id IS NOT NULL AND split = 'train' AND
                   (seen_in_validation OR seen_in_test), false) AS training_overlap_risk,
               prose_group_id IS NULL AS missing_prose
        FROM counted
        ORDER BY post_id
    """)


def load_caption_training_rows(
    connection: Connection, split_source: SplitSource = "profile"
) -> list[dict]:
    """Return rows to join with labels by post_id; never write or commit.

    Consumers must use sample_weight (or group-uniform sampling), avoid same-group
    contrastive negatives, and choose an explicit overlap policy. After filtering
    this dataset, recompute weights per (prose_group_id, split). Missing prose has
    zero weight; hashtag-only examples need a separate task-specific policy.
    """
    return [
        dict(row) for row in connection.execute(caption_training_statement(split_source)).mappings()
    ]
