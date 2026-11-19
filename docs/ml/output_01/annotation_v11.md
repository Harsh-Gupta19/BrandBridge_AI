# Complete within detailed-finalized — annotation v1.1

Active policy: `complete_within_detailed_finalized_v1.1`. Taxonomy remains v1.0. This supersedes all earlier repair-plan empty-field/mask conventions, including the draft reviewed-unknown-for-empty-multilabel interpretation. No semantic relabelling is authorised; filled labels are preserved.

## Database verification

Verified read-only source: local `brandbridge_annotation_training`, port 5436, account `training_reader`. No application DATABASE_URL is read. There is no standalone `detailed_finalized` Boolean column in `annotation.current_post_annotations`.

Database completion predicate:

- `mapping_metadata.finalized` parses true; OR
- `field_metadata.completion.state = 'ai_finalized'`, bound to run `ai_caption_ig10k_20261118_v1`.

The categorized pool contains **95,877** posts; **57,276** have the database imported-completion marker and **10,000** have the explicit AI-completion marker, with no overlap: **67,276** detailed-finalized, **28,601** outside. This is not the external workbook's finalized column or its wider 59,860-row population. Original AI/mapping provenance is retained; user-assumed human review does not manufacture independently verified human gold.

Caption-free database evidence is sealed in `.local/output_01/annotation_v11/database_verification_20261119_v1/`. It was read using a repeatable-read, read-only transaction. No schema, annotation or database record changed.

## Supervision

- Category: all categorized rows, except source exclusions.
- Subcategory and intent: detailed-finalized only; nonempty single labels required; missing is unknown.
- Tags: detailed-finalized only. Positive and negative home tags have weight 1.0. Cross-cutting positives have weight 1.0; cross-cutting negatives have weight 0.3. Other-category home tags are out of scope with mask/weight zero. Empty tags inside this population produce all in-scope negatives.
- Editorial format: detailed-finalized only, all 16 labels observed with weight 1.0; empty produces all negatives. Preserve the maximum-two-positive-label constraint.
- All detailed heads outside the population are masked, even where labels are filled. Filled values remain stored.
- Gate-Unclear and quarantined/conflict rows have zero observation masks and no model eligibility for every head.
- Training-cell weights apply to loss only; evaluation uses eligibility/observation masks without weights. The BCE utility reduces sum(weight × loss)/sum(weight) over observed cells. Optional TRAIN-derived class balancing is separate.

## Build and outputs

```bash
/opt/anaconda3/envs/brandbridge/bin/python -m experiments.output_01.annotation_v11.verify_database \
  --output .local/output_01/annotation_v11/database_verification_NEW_UNIQUE_ID

/opt/anaconda3/envs/brandbridge/bin/python scripts/build_output01_annotation_v11.py \
  --verification .local/output_01/annotation_v11/database_verification_20261119_v1 \
  --output-root .local/output_01/annotation_v11
```

The first command requires local DB read access; it never restores or changes a container. Verification outputs cannot be overwritten. The builder consumes verified database completion/label metadata and hash-bound frozen Parquet. It fails on database/frozen filled-label drift, membership drift, source checksum mismatch, parent conflicts and malformed labels. Existing frozen exports and historical models/results remain unchanged.

`LATEST.json` identifies only the latest successfully sealed v1.1 snapshot. Incomplete build directories have no valid final manifest and must not be consumed. The snapshot contains:

- `train_validation/`: Train/validation Parquet, taxonomy, preprocessing, annotation contract, membership, cache-alignment metadata and allowlisted policy/reader/loss code. No Test rows or IDs in its membership.
- `protected_internal_test/`: separate mechanically transformed internal Test package. Not scored, not included in training upload.
- `local_quarantine/`: preserved excluded rows, with all supervision masks zero.
- `per_head_counts.csv`, `before_after_eligibility.csv`, `tag_scope_counts.csv`, `per_label_counts.csv`, `outside_detailed_filled_dropped.csv`, `exclusions.csv`: caption-free aggregates.
- `development_coverage.csv`: caption-free Train/validation coverage only; no internal-Test per-post IDs in browseable summaries.
- `summary.json`, `SUMMARY.md`, `report.html`: aggregate counts, identities and limitations.

New columns include `detailed_finalized`, policy/taxonomy versions, per-head target vectors/indices, element masks, training-cell weights and user review-assumption flags. Original mapped label columns remain unedited; `database_source_*` preserves the exact database null/list values. Original review/provenance JSON remains unchanged.

## Compatibility and pending execution

The old Colab training notebooks are **not** v1.1-weight-aware. Do not feed the new package to them as if compatible. `annotation_v11.reader.read_supervision` loads explicit v1.1 targets/masks/weights and rejects legacy datasets; `annotation_v11.loss.weighted_bce` supplies the weighted finite BCE reduction. Internal-Test loading needs explicit reader opt-in; no model fitting or scoring is performed by the reader.

Existing frozen embeddings may be reused only after exact post-ID/order/input/model/preprocessing alignment. New runs must bind the NEW label/mask/weight hashes; never reuse the old label-bound run identity. The separate 256-token experiment still requires new embeddings and remains unexecuted. A separate [v1.1 notebook and CLI](annotation_v11_training.md) now implement the new orchestration. Real hosted retraining, threshold fitting and new validation comparison remain pending user-run Colab execution.

## Reporting caveats

Tag/format results must say: **proxy reference: rule-derived from human annotations; negatives = absence within detailed-finalized**. Report home and cross-cutting tags separately. Keyword mappings can miss synonyms; cross-cutting omissions are weaker; Poetry/Story mapping issues remain diagnostic. Independently human-reviewed explicit none-apply references are needed for a stronger precision assessment. Historical Test scores use the old contract and cannot be directly presented as v1.1 results.

Counts: `positive_cells`/`negative_cells` cover only observed supervision; CE uses one positive row and zero one-vs-rest negatives. `unknown_rows` counts unavailable annotation heads; `masked_cells` includes out-of-scope and source-excluded cells. Rows remain in their historical split irrespective of head eligibility.

## Verified snapshot — 19 November 2026

Snapshot: `.local/output_01/annotation_v11/snapshot_20261119T075103514088Z/`.
Manifest SHA256: `bfe20c9ab1062fae965379c4dc74e783cf7db236ca876f45fc08516d715ab538`.
The independent QA directory is separate from the immutable snapshot; its later `_r2` version contains the numeric Excel counts workbook.

| Head | Train eligible | Validation eligible | Internal Test eligible |
|---|---:|---:|---:|
| Category | 75,346 | 9,150 | 9,103 |
| Subcategory | 50,630 | 6,089 | 6,114 |
| Subject tags | 52,852 | 6,477 | 6,493 |
| Editorial format | 52,852 | 6,477 | 6,493 |
| Intent | 48,061 | 5,851 | 5,561 |

All 95,877 posts remain stored, including 2,278 source-excluded rows. Of 67,276 database detailed-finalized posts, 65,822 are usable after exclusions. Category and subcategory eligibility are unchanged; tag/format populations are narrowed deliberately. The policy drops 4,689 stored nonempty tag rows, 8,849 format rows and 21 intent rows outside detailed-finalized from detailed-head supervision (some stored rows may already have source exclusions). No filled subcategories exist outside that population in this frozen dataset.

No source labels, captions, hashes, creator/component/split assignments or provenance fields were changed. No fitting, threshold tuning, model loading or Test scoring occurred.

Validation completed: **211 Output01 tests passed** (`backend/tests/unit/test_output01_*.py`), including 15 focused v1.1 tests; scoped Ruff checks passed. Independent live-artifact QA compared all 95,877 rows against the original Parquet for exact label/text/provenance/membership preservation and independently checked eligibility, tag scope and 0.3/1.0 training weights. All snapshot/package checksums passed. QA manifest SHA256: `428c1c6000ac9d4bf62d96ab0d3a6dfc8a7e55a1d597d56b570261ea96331ce4`.
