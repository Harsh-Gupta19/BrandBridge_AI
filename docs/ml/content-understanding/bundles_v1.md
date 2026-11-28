# Bundles v1 (D187-D190)

Selected systems of record v1, packaged for local inference (CPU, no server). The bundles live in `data/content_understanding/bundles_v1/` and on the private Drive (`bundles_v1/`); only this description is in git. Not registered as model versions.

## Manifest schema

| Field | Meaning |
|---|---|
| `kind` | `content_understanding_bundle_v1` |
| `name` | `output01`, `commercial_intent` or `language` |
| `bundle_id` | SHA-256 of the component list (every file's SHA-256): the content id |
| `dimensions`, `component_of` | dimensions served and the system per dimension (A or C1) |
| `record_sha256`, `taxonomy_sha256` | selection record v1 and the pinned taxonomy |
| `base_encoder` | pinned multilingual-e5-small: model id, revision, tokenizer and weights SHA-256 (weights not bundled) |
| `a_export` | refit platform and the export's reproduction checks |
| `registered` | always `false` here: registration waits for integration |
| `components[]` | `name`, `role`, `files` {path: SHA-256} for preprocess_v2, a_*, c1, rules, calibration, d141_rules, selection_record, base_encoder |

## Bundles

| Bundle | Dimensions | Files | MB | bundle_id | SHA256SUMS sha256 |
|---|---|---|---|---|---|
| output01 | category (A), subcategory (C1), subject_tags (C1), editorial_format (C1), intent (C1) | 27 | 69.3 | `ff2985daacb3e6409b560dc546d94abea44dc7104ef96feb6b11601bdaf957d2` | `bd7012ee909253f1ea20bc837b96b342d6b73b96396fd2b9073f2e19245a15c7` |
| commercial_intent | commercial_intent (A) | 19 | 26.6 | `02d4c414dd929dff47a6e8dd8c20592718fda302ef2eb0e881f5422bed5dbc27` | `3b62f08dc6511a7aabc1baf2ae38b727bfbd50c873b0577b5c832423b71d4514` |
| language | language (A) | 18 | 13.3 | `c0132ea907d654ba4e41215905847b3bdb97efcc146e8d6438b72c1a93d57c7c` | `2a9010102dd21a970d7804992af7c8553cf9b767c418773fd5abd9368f37f2ce` |

Components per bundle:

- **output01**: `preprocess_v2` (6 files); `a_category` (7 files); `c1` (8 files); `calibration` (1 files); `d141_rules` (1 files); `selection_record` (1 files); `base_encoder` (1 files)
- **commercial_intent**: `preprocess_v2` (6 files); `a_commercial_intent` (7 files); `rules` (1 files); `calibration` (1 files); `selection_record` (1 files); `base_encoder` (1 files)
- **language**: `preprocess_v2` (6 files); `a_language` (6 files); `rules` (1 files); `calibration` (1 files); `selection_record` (1 files); `base_encoder` (1 files)

## Check: validation

```json
{
 "posts": 16310,
 "same_model_input_256": 1.0,
 "dimensions": {
  "category": {
   "posts": 16310,
   "component": "A",
   "raw_max_abs_diff": 4.293738320559903e-06,
   "raw_argmax_agreement": 1.0,
   "final_label_match": 1.0,
   "abstain_match": 1.0,
   "confidence_max_abs_diff": 4.3069595536682215e-06,
   "decided_by_rule": 0,
   "reference_vs_validation_page": 1.0
  },
  "subcategory": {
   "posts": 16082,
   "component": "C1",
   "raw_max_abs_diff": 2.8312206268310547e-06,
   "raw_argmax_agreement": 1.0,
   "final_label_match": 1.0,
   "abstain_match": 1.0,
   "confidence_max_abs_diff": 3.4744571444367267e-06,
   "decided_by_rule": 0,
   "reference_vs_validation_page": 1.0
  },
  "subject_tags": {
   "posts": 8052,
   "component": "C1",
   "raw_max_abs_diff": 3.337860107421875e-06,
   "raw_argmax_agreement": 1.0,
   "final_label_sets_match": 1.0,
   "posts_differing": 0
  },
  "editorial_format": {
   "posts": 9578,
   "component": "C1",
   "raw_max_abs_diff": 3.546476364135742e-06,
   "raw_argmax_agreement": 1.0,
   "final_label_sets_match": 1.0,
   "posts_differing": 0
  },
  "intent": {
   "posts": 14493,
   "component": "C1",
   "raw_max_abs_diff": 2.5033950805664062e-06,
   "raw_argmax_agreement": 1.0,
   "final_label_match": 1.0,
   "abstain_match": 1.0,
   "confidence_max_abs_diff": 2.941838495473803e-06,
   "decided_by_rule": 0,
   "reference_vs_validation_page": 1.0
  },
  "commercial_intent": {
   "posts": 16215,
   "component": "A",
   "raw_max_abs_diff": 1.7459568887323584e-06,
   "raw_argmax_agreement": 1.0,
   "final_label_match": 1.0,
   "abstain_match": 1.0,
   "confidence_max_abs_diff": 1.3388886720422377e-06,
   "decided_by_rule": 702,
   "reference_vs_validation_page": 1.0
  },
  "language": {
   "posts": 16310,
   "component": "A",
   "raw_max_abs_diff": 1.304380546907069e-07,
   "raw_argmax_agreement": 1.0,
   "final_label_match": 1.0,
   "abstain_match": 1.0,
   "confidence_max_abs_diff": 1.4014583371579903e-07,
   "decided_by_rule": 202,
   "reference_vs_validation_page": 1.0
  }
 },
 "gate_unclear_posts": 2,
 "seconds": {
  "preprocess": 94.9,
  "models_batched": 290.4,
  "per_post_ms_batched": 23.6
 },
 "peak_rss_mb": 1880.9
}
```

## Check: latency

```json
{
 "captions": 100,
 "load_seconds": 7.3,
 "ms_per_caption": {
  "median": 221.3,
  "p90": 261.9,
  "mean": 245.6
 },
 "peak_rss_mb": {
  "before_load": 111.0,
  "after_load": 1346.5,
  "after_predicting": 1495.7
 },
 "threads": 4
}
```
