# Output 01 Step 2: private canonical snapshot and internal split

[Original request](prompt_2_original.txt) explicitly supersedes the original
contract's no-new-Test restriction **for an internal split of the explored
95,877-post pool**. Existing database/workbook partitions remain source fields.
External protected/unseen data is not opened. No embeddings, tokenization, model
download, class weights, estimators, thresholds or fitting run in this stage.

Run `scripts/run_output_01.py prepare-snapshot --config
experiments/output_01/configs/prompt_0.yaml` with the three root environment
variables documented in the experiment README. Point the audit output variable
at `.local/output_01/step2`. This reads only the explicit, manifest-hash-bound
Step 1 snapshot configured in `step2`. Every listed artifact is rehashed before
reading records; missing/corrupt sources stop execution, without fallback to DB.

The versioned preprocessing JSON stores the appendix's literal reach vocabulary,
three commercial patterns and model input template. Unicode NFC, original spans,
whole emoji graphemes, merged unique hashtag counts and overlapping commercial
families are preserved. Hashtags are not segmented. URL fragments are not treated
as caption hashtags. Gate evidence excludes original hashtag spans before adding
back only substantive non-reach/non-disclosure tags, so placeholder, inline reach
and disclosure letters cannot manufacture content. Unknown hashtags survive.
Gated rows have rule-only outputs and no training/evaluation eligibility.

The private `canonical_posts.jsonl.gz` retains **every source record**, including
caption, old partition, labels, assessment/provenance, prepared fields, elementwise
masks, membership, per-head flags and exclusion reasons. `membership.csv` contains
no captions. Unknown labels remain unknown; only the owner-confirmed finalized
assessment or historical-topic evidence permits the relevant negative targets.
Single-label reviewed-empty fields skip CE. Format targets are the existing
explicit mapped/AI labels, never regenerated from `original_style`.

## Duplicate and identity policy, version 1

Creator IDs span platforms. Documented source identity-group links also connect
creators. Unknown creators are quarantined. An account mapped to multiple creators
is a hard integrity failure; no split is published in that case.

Raw/NFC and conservative hash candidates are compared using actual text. The
conservative key keeps real URL/mention identities and meaningful non-reach,
non-disclosure hashtags. Posts remain present. Verified matching content links
creators into connected components; conflicting observed labels quarantine the
matching rows. Hashes alone never establish equality.

A fixed conservative generic safeguard requires at least **six Unicode body
words and three distinct words** to connect a matching caption. Shorter or
hashtag-only matches are flags, even if exact. This is a heuristic, not proof of
semantic independence: generic wording longer than the threshold may still link
creators, and short real duplicates may remain separated. Reports preserve those
matches for a policy review. Aggressive lowercase/no-URL/no-mention/no-hashtag
matches never connect creators. The historical `template_key` algorithm from
`backend/app/ml/training/category_classification/dataset.py` is independently
reproduced (casefold, strip hashtags, replace digit runs with `<number>`, collapse
whitespace) **for flags only**. No source near-duplicate flag was exported by
Step 1; that evidence is unavailable rather than inferred.

Before any assignment, fewer than three components or one component containing
more than **50%** of posts blocks the split and requires an explicit duplicate
policy decision. The threshold is a guard, not a claim that every smaller
component yields ideal balance. No account/post-level fallback exists.

## Fixed assignment and evaluation policy

Components are ordered by decreasing category rarity pressure, then size, then
SHA256(seed, component ID). One deterministic greedy pass minimizes the incremental
category-normalized squared deviation from 80/10/10 targets, with size weight 0.2.
A final empty-split safeguard reserves remaining components when necessary. Ties
use SHA256(seed, component, split), with seed **42**. There is no seed search or
model-performance selection. Language and head support are diagnostics, not
reasons to leak creators.

Membership is independent of each head. Weak/inferred/rule labels can train only
in TRAIN; held-out creators never move back to train for another head. Reference
metrics are provisional. DIRECT + effective-finalized supplies an optional cleaner
proxy stratum, not human gold. Each head needs its own explicit human-review flag
for human metrics. Later reports must publish per-head `n_eval`, full fixed-label
macro-F1, and separate supported/adequately-supported denominators. Rare labels
are never removed from the primary taxonomy. No evaluation metrics are calculated
here.

`label_language_coverage.csv` reports positive observed and usable support, posts,
creators and independent components. The configured <30 posts / <3 components
flags are diagnostics. Zero positive TRAIN support is explicitly flagged before
fitting. Reviewed-empty multilabel rows still appear in per-head eligibility.
Duplicate counts are reported even within components; future optional secondary
metrics may select one stable post ID per verified duplicate cluster, separately
from the primary full-row metrics.

## Frozen membership and future updates

Each run creates a unique directory and checksummed file manifest. It records
source hashes, code hashes, seed, split/preprocessing versions and configuration.
The creator/component assignment map is independent of the per-head masks.
The `splits.inherit` helper accepts frozen creator membership for a **future**
snapshot. Existing creators inherit their split. New creators remain unassigned
until a new version/assignment policy is authorized. Contradictory assignments
raise an error; new cross-split identity/duplicate links create a conflict audit,
never silent reassignment. Existing snapshot files must remain immutable.

## Verified run — 18 November 2026

Authoritative snapshot:
`.local/output_01/step2/snapshot_20261118T131611050618Z/`.
The caption-free [verified audit](step_2_audit_2026-11-18.json) records its exact
manifest hash, source identity, environment and independent integrity checks.
`LATEST.json` outside the frozen directory explicitly points to this run; the
previous implementation-check run is retained as historical evidence.

There are **95,877 posts, 1,437 creators, 2,494 accounts and 1,122 components**.
Instagram contributes 35,252 posts; YouTube 60,625. Original source splits are
unchanged. New internal membership and eligible row counts are:

| Rows | Train | Validation | Test |
|---|---:|---:|---:|
| All posts | 77,524 | 9,184 | 9,169 |
| Category eligible | 75,346 | 9,150 | 9,103 |
| Subcategory eligible | 50,630 | 6,089 | 6,114 |
| Subject tags eligible | 69,719 | 8,994 | 9,006 |
| Editorial format eligible | 59,419 | 7,467 | 7,361 |
| Intent eligible | 48,075 | 5,854 | 5,565 |

Validation/Test figures are provisional reference eligibility, not calculated
metrics. Human-reviewed eligibility is **zero** for every head. There are no
creator, component or verified duplicate-cluster leaks, and no held-out rows
eligible for training. All checksummed artifacts and all 95,877 source-record
hashes passed independent verification; canonical membership matches the CSV.

**2,278 retained rows are excluded** from model use: 2,263 with conflicting labels
on verified duplicate content and 15 gate/source-category disagreements.
There are 3,705 posts in 970 verified duplicate clusters. The largest creator
component contains 17,533 posts and 307 creators (18.3% of posts); its concentration
is flagged in `component_sizes.csv`. It fits entirely in Train and does not
prevent the requested approximate split. Some held-out subcategories/tags/formats/
intents have low support: inspect the full coverage CSV rather than inferring
balance from creator counts. Every fixed label has positive Train support.

Validation: **68 fixture tests passed; Ruff passed**. No source changes, external
unseen access, embeddings or training were performed.
