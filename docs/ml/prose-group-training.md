# Repeated-caption handling

Migration `0024_caption_prose_groups` adds the live database view
`public.content_item_prose_metadata`. It adds no table or source column, and never
rewrites captions, labels, provenance or split assignments. New/edited captions
are reflected automatically, without a backfill or refresh job.

The view assigns a SHA-256 `prose_group_id` after removing hashtag tokens and
trimming outer whitespace. Wording, case, punctuation, emoji, handles, URLs and
internal whitespace remain significant. The version is
`hashtag_removed_exact_v1`. PostgreSQL's Unicode alphanumeric/underscore token rule
is conservative: combining marks can remain. This is exact matching, not semantic
or template clustering. Empty/hashtag-only bodies have no group ID and zero default
weight; a hashtag-specific task can define a separate policy for them.

Fields include `is_repeated_prose`, `prose_group_size`, `prose_creator_count`,
`profile_split_group_size`, `profile_sample_weight` and `crosses_profile_splits`.
Global counts cover all content, platforms and provenance. Do not use global group
size as the denominator for split-specific training weights.

## Reading training data

```python
from app.ml.training.prose_groups import load_caption_training_rows

# Default: the creator-level profile split (creator_profiles.ml_split),
# the source of truth for model work.
rows = load_caption_training_rows(connection)
# Research option only: the local annotation schema's dataset membership.
# rows = load_caption_training_rows(connection, split_source="annotation")
```

The `annotation` schema is local research data and not part of the application's
migrations, so the `annotation` option fails on any database without it.

Join annotations to these rows by `post_id`. The reader returns all splits together
and calculates `sample_weight = 1 / split_group_size` separately within each split
and selected assignment. Singleton prose receives weight 1. There is no extra
synthetic-only multiplier. If you filter by platform, provenance, label availability,
or remove overlapping groups, recompute weights within the resulting dataset.

Neither a view nor a reader automatically changes existing training scripts.
Classifiers must pass `sample_weight` to a supported estimator, or calculate a
weighted per-example loss. For neural losses, normalize weights consistently across
the training population; a per-batch ratio is a self-normalized estimate and can
cancel weighting in singleton batches. Group-uniform sampling is an alternative;
do not apply both sampling and weighting accidentally. Check weighted class support
before adding class-balancing weights.

Embedding fine-tuning must use a suitable weighted objective or group sampling.
Keep members of the same prose group out of one another's contrastive negatives.
Do not assume identical prose implies identical commercial labels: hashtags such
as `#ad` remain in the original caption and can change the target.

## Split overlap

`crosses_splits` and `training_overlap_risk` are computed from the chosen assignment,
not from whichever split a downstream caller happens to load first. Weighting does
not prevent leakage. Decide explicitly whether to exclude flagged training rows,
or to report a separate prose-unseen evaluation set. The reader does not silently
drop rows or move creators. Use `seen_in_train` to identify familiar validation
prose. Keep an audited public-observable held-out evaluation alongside synthetic
metrics. Report ordinary, group-weighted and prose-unseen metrics separately.

Weights and flags are dynamic. Save the exported rows, source revision and split
version with each model run to reproduce a fixed training snapshot. This migration
does not retrain models or change production inference.

## Commercial review state and masks

Commercial intent retains four taxonomy classes. The metadata key
`field_metadata.field_review.commercial_intent.state` distinguishes `assigned`,
`reviewed_unresolved` and `pending_review`. An unresolved state is not a class.
It preserves a reviewed ambiguity; pending means no explicit review decision was
recorded, not proof that nobody has ever read the caption. Existing assigned labels
retain their original weak/AI/human provenance.

`app.ml.training.commercial_review.prepare_commercial_training_rows(records)` adds
an explicit loss mask and `commercial_sample_weight`. Unresolved/pending records
get zero weight. Assigned records use 1/n within the selected population/split;
the denominator excludes masked rows. Assigned hashtag-only records have individual
post weights, since commercial disclosure may be hashtag-only. The training loop
must consume the returned weights; no existing classifier is silently retrained.

Other reviewed fields may use `assigned`, `reviewed_empty`, `pending_review` or
`not_applicable`, plus a reason code. Reviewed-empty with insufficient evidence is
masked; a genuinely reviewed absence of applicable multi-label tags/formats may
serve as an all-negative label set. Missing review metadata is not a confirmed
negative. Promotion-to-null intent remains an intentional policy blank.
