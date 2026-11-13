# Supplementary prepared-dataset review

Reviewed 12 November 2026. This is an aggregate-only review of the **existing saved
Train/Development assignments**, not a new preparation or model evaluation. No dataset
file, split or frozen-database record was changed. No Test captions, campaigns or pair
labels were read. No training, split regeneration or Test evaluation was performed.

## Evidence and verification

Local source: `experiments/category_classification/datasets/freeze_v1_caption_v1/`.
The loader verified saved file, audit and configuration hashes. This review independently
recomputed caption/template hashes and checked that the saved split manifest agrees
with the dataset. All original artifact hashes were checked again after analysis.

- Dataset SHA-256: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.
- Split manifest SHA-256: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.
- The source manifest records `brandbridge-freeze:v1` as a configured tag, not an
  independently verified immutable image ID. Historical/current source equality cannot
  be established from a shared tag alone.

The snapshot includes 139,416 pool records: 35,102 have category labels, 104,314 lack
labels. Excluding 1,406 duplicate rows and two conflicting-label rows leaves **33,694**
eligible captions. `non_pool_records_not_retained=0` describes this already pool-only
extraction; it does not mean the source database contains no protected creators.

## 1. Per-category eligible split counts

All 23 categories appear in both splits. Counts below use included rows only.

| Category | Train posts | Train creators | Train groups | Development posts | Development creators | Development groups |
| --- | --- | --- | --- | --- | --- | --- |
| art | 81 | 7 | 7 | 2 | 2 | 2 |
| auto | 159 | 21 | 14 | 3 | 1 | 1 |
| beauty | 2510 | 125 | 89 | 852 | 39 | 39 |
| comedy | 1522 | 93 | 60 | 450 | 24 | 24 |
| dance | 508 | 27 | 15 | 54 | 3 | 3 |
| education | 382 | 53 | 34 | 135 | 12 | 12 |
| fashion | 3183 | 138 | 99 | 448 | 19 | 19 |
| film | 447 | 33 | 28 | 253 | 16 | 16 |
| finance | 36 | 4 | 4 | 10 | 2 | 2 |
| fitness | 1847 | 104 | 86 | 442 | 26 | 26 |
| food | 2888 | 130 | 99 | 893 | 47 | 47 |
| gaming | 46 | 7 | 5 | 10 | 2 | 2 |
| kids | 1171 | 67 | 40 | 255 | 16 | 16 |
| lifestyle | 3030 | 220 | 161 | 880 | 68 | 68 |
| music | 2154 | 111 | 52 | 388 | 22 | 22 |
| nutrition | 404 | 27 | 25 | 141 | 13 | 13 |
| parenting | 250 | 13 | 13 | 57 | 4 | 4 |
| pets | 9 | 2 | 2 | 2 | 1 | 1 |
| sports | 58 | 4 | 4 | 1 | 1 | 1 |
| sustainability | 6 | 1 | 1 | 22 | 1 | 1 |
| tech | 2978 | 116 | 79 | 746 | 28 | 28 |
| travel | 2070 | 106 | 79 | 684 | 30 | 30 |
| yoga | 969 | 59 | 50 | 258 | 20 | 20 |

| Split | Posts | Distinct creators | Distinct final groups |
|---|---:|---:|---:|
| Train | 26,708 | 937 | 636 |
| Development | 6,986 | 234 | 234 |
| Total | 33,694 | 1,171 | 870 |

Creator and group counts **must not be summed down the category table**: a creator
or connected group may contribute posts to several categories. Post counts do sum.
Development has 19.98% of eligible creators and 20.73% of eligible captions; its share
of final groups is 26.90%. The target was creator balance, not group-count balance.

## 2. Record provenance within eligible data

| split | PUBLIC_OBSERVABLE | SYNTHETIC |
| --- | --- | --- |
| Train | 2244 | 24464 |
| Development | 469 | 6517 |

Eligible totals: **30,981 SYNTHETIC (91.95%)**, **2,713 PUBLIC_OBSERVABLE (8.05%)**.
There are no unknown record-provenance values among eligible rows. However,
**label_provenance is unknown for every eligible caption** (26,708 Train; 6,986
Development). Record provenance does not establish that a category was human-reviewed.
The original audit's 106,602/32,814 provenance counts include excluded/unlabelled pool
records and therefore do not describe the training/evaluation population.

## 3. Explicit overlap checks on final eligible splits

| Field | Distinct shared values |
| --- | --- |
| post_id | 0 |
| creator_id | 0 |
| identity_group | 0 |
| group_id | 0 |
| processed_caption | 0 |
| caption_hash | 0 |

`identity_group` is the saved creator-profile user ID. `group_id` is the final connected
component used for assignment. Normalised exact captions are `processed_caption`:
NFC + URL/mention placeholders + collapsed whitespace, **case-sensitive**. Lowercasing
is a separate TF-IDF setting. Zero overlap does not imply no semantically equivalent
or case-only/template variants. Hash and direct-text intersection checks both pass.

## 4. Exact meaning of template_overlap_groups = 1,576

The code computes the set intersection of template hashes for final **eligible Train**
and **eligible Development** rows. It is a count of **distinct shared template keys**,
not posts, creators, duplicate pairs, final creator groups, or all repeated templates.
Recomputation confirms that **all 1,576 reported template groups actually span the final
split**. There are 18,402 distinct template keys across eligible data overall.

A template key is constructed from the cleaned caption by:

1. `casefold()`;
2. removing matches of Python's `#[\w]+` regex;
3. replacing digit runs (`\d+`) with the literal `<number>`;
4. collapsing whitespace;
5. hashing the resulting string with the project's `digest()` function (SHA-256 of
   the JSON-encoded string).

This is a heuristic, not semantic deduplication. Python `\w` does not consistently
include Devanagari combining marks, so hashtag removal may leave fragments in Hindi.
Punctuation, much boilerplate and most words remain. No template-based grouping was
used in the saved assignment algorithm.

| split | posts | creators | groups |
| --- | --- | --- | --- |
| Train | 10715 | 864 | 564 |
| Development | 3408 | 213 | 213 |

These shared keys cover **14,123 posts**, including **3,408 / 6,986 Development posts
(48.78%)**, and 213 / 234 Development creators. One key can cover many captions; the
largest template group across the eligible dataset has 260 posts. Template overlap is
therefore material even though exact-caption and creator overlap are zero.

## 5. Reconciliation of 35,102 versus the historical 34,807

The snapshot omits `content_topic`, so a single necessary **aggregate pool-only** query
was run against the frozen `freeze` container/database `brandbridge`, as `trainer`,
inside `BEGIN READ ONLY` followed by `ROLLBACK`. No captions were fetched. The exact
query is saved in [pool_label_verification.sql](pool_label_verification.sql).

| Current pool measurement | Count |
|---|---:|
| All pool posts | 139,416 |
| Nonblank category | 35,102 |
| Nonblank category AND nonblank topic | 35,102 |
| Nonblank category but missing/blank topic | 0 |

**Category-only records do not explain the 295-record difference.** Both the saved
preparation manifest and the current read-only aggregate agree on 35,102. The earlier
34,807 figure cannot be reproduced with the current pool membership/source using the
claimed both-label criterion. It remains a historical observation, not a verified count
for this snapshot. There is no retained historical per-post assignment/source hash in
these artifacts sufficient to establish whether source versions, role membership or
an earlier reporting/query issue caused the discrepancy. Do not invent a cause or
change the saved data to match the old number.

## 6. Meaning and distribution of final groups

`Groups` is a deterministic union-find over creator IDs. A creator starts in its own
component. Creators are linked when they have the same known user ID, or share a
normalised exact caption after blank/conflicting-label exclusions and **before**
same-label duplicate rows are removed. Links are transitive: if A shares a caption
with B and B with C, all three are kept together. The group ID is the smallest creator
ID in the connected component, not a topic, category or template label.

In this snapshot, **zero user-ID values link multiple creators**. There are **408
same-label exact-caption keys linking multiple creators** before deduplication.
Thus multi-creator components here arise from exact-caption links, not known shared
user IDs. Final eligible group size distribution:

| split | eligible_creators_per_group | number_of_groups |
| --- | --- | --- |
| Development | 1 | 234 |
| Train | 1 | 634 |
| Train | 3 | 1 |
| Train | 300 | 1 |

Train: 634 singleton groups + one three-creator group + one **300-creator group** =
636 groups and 937 creators. Development: 234 singleton groups = 234 groups/creators.
The largest component contains **7,604 eligible posts across 20 categories**, all in
Train. The three-creator component has 88 eligible posts across three categories.
Excluded-only creators do not count in these eligible split summaries.

“Independent groups” means disjoint connected components under these known links;
it does **not** prove statistical/semantic independence. This explains why creator
and group counts differ markedly and why per-category group totals are not additive.

## Evaluation limitations and recommendation

- **Do not train yet under this review.** Zero hard overlap passes the implemented
  identity/exact-duplicate boundary, but shared templates affect almost half of
  Development posts. Future performance could largely measure template recognition.
- Labels are of unknown label provenance; eligible data is 91.95% synthetic. Do not
  call future scores human-ground-truth or real-world accuracy without separate evidence.
- Development coverage is nominal, not strong support: sports has one post/creator,
  art and pets have two posts each, auto has three posts from one creator, and
  sustainability has 22 Development versus six Train posts, one creator per split.
  Macro-F1 and per-category scores can be highly unstable despite all 23 labels existing.
- The 300-creator connected component constrains the holdout and concentrates many
  dependent creators in Train. An 80/20 creator ratio alone does not establish a
  representative or independent evaluation population.
- Cross-profile identity links are limited to known user IDs; unknown aliases remain.
  The template heuristic misses semantic variants and may mis-handle Hindi hashtags.
- The historical count discrepancy remains unresolved beyond rejecting the category-only
  hypothesis. Use the verified dataset/split hashes when referring to these findings.
- Any future template-disjoint sensitivity split must be a separately requested,
  versioned experiment. This report does not alter or replace the current split.

## Supplementary files

- [Machine-readable review](review.json)
- [Per-category split counts](per_category_split_counts.csv)
- [Eligible provenance](eligible_provenance_by_split.csv)
- [Group-size distribution](group_size_distribution.csv)
- [Shared-template affected counts](template_overlap_affected_counts.csv)
- [Pool-only label verification SQL](pool_label_verification.sql)

Only aggregate findings are included; no captions, credentials or identity lists are
copied into this report directory. No model metrics were calculated.
