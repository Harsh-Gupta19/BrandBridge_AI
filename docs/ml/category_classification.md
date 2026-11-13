# Caption category classification methodology

Status: planned protocol, 12 November 2026. No extraction, model or evaluation is
implemented here. Follow the [working agreement](category_classification_working_agreement.md)
and [experiment guide](../../experiments/category_classification/README.md).

Method 01 has since been implemented offline; see its
[commands and behavior](category_classification_method_01_TF_IDF.md). The remaining
approach 04 below remains proposed. Method 03 now has a separate
[XLM-R implementation and feasibility handoff](category_classification_method_03_feasibility.md);
full training has not run because its local MPS optimiser benchmark failed on memory.
Method 02 has an offline
[frozen E5 workflow](category_classification_method_02_FROZEN_EMBEDDINGS.md), implemented
as a separate package under the existing training directory rather than the originally
proposed single `a2_frozen_embeddings.py` file.

## Objective and alternatives

Predict **one primary category per caption**, initially using caption text alone.
Topics are outside scope. Creator profile categories, tags, engagement and other
metadata are not model inputs; IDs and provenance are retained for audit/evaluation.

| ID | Alternative | Initial status |
|---|---|---|
| A1 | TF-IDF + Logistic Regression / Linear SVM | Start with word TF-IDF + Logistic Regression |
| A2 | Frozen pretrained embeddings + classifier | Later comparison |
| A3 | Fine-tuned transformer classifier | Later comparison |
| A4 | Fine-tuned embedding model + classifier | Later comparison |

These are independent alternative experiments, not mandatory stages of one pipeline.
Learned embedding adaptation in A4 and transformer fine-tuning in A3 use Train only.
For A2, record the pretrained encoder identity/revision and keep its weights frozen.

## Existing code and proposed layout

The existing [bbdata loader](../../backend/app/ml/bbdata/data.py) reads frozen Parquet
exports using `BB_DATA` (default `~/brandbridge_data`), validates schema columns and
provides fingerprint/leakage helpers. Reuse suitable parts after inspection. Its
generic `load_table()` does **not** filter protected records, and campaign split
helpers do not establish caption splits. The
[freeze checker](../../backend/app/modeldev/check_freeze_data.py) inspects all exported
tables and reads pair labels: do not run it blindly as part of a protected-data-safe
classification task. [data_load.py](../../backend/app/modeldev/data_load.py) is a
campaign development example with reads at module scope, not a classifier runner.
Ranking feature/training/inference/evaluation files are largely placeholders.

Proposed future map (paths below do not imply implemented files):

```text
backend/app/ml/
  bbdata/                                   existing frozen-source helpers
  training/category_classification/
    dataset.py                              loading, eligibility, cleaning, audit
    splits.py                               creator groups, duplicate policy, assignments
    category_classification_method_01_TF_IDF/ implemented A1 pipeline builder
    a2_frozen_embeddings.py                  frozen encoder + classifier
    a3_transformer.py                       transformer fine-tuning
    a4_tuned_embeddings.py                  embedding fine-tuning + classifier
  evaluation/category_classification.py      common metrics and reports
  inference/category_classification.py       shared artifact loading/prediction contract
scripts/
  train_category_classifier.py               thin configured training entry point
  evaluate_category_classifier.py            thin guarded evaluation entry point
experiments/category_classification/
  configs/<name>.yaml                        tracked inputs, created when needed
  runs/<YYYY-MM-DD>_<approach>_<unique-id>/   small reviewed config/aggregate records
  comparison.md                             aggregate comparison register
notebooks/model_experiments/                 exploratory category notebooks
<configured persistent output root>/
  category_classification/<run-id>/          generated outputs, outside Git
```

Keep training modules free of service/API dependencies; repository SQL stays in
repositories if a database reader is later introduced. Prefer the existing verified
Parquet access where suitable. Scripts orchestrate reusable modules rather than own
business logic. Future model interfaces should accept ordered caption strings and
return aligned category predictions; artifact loading restores preprocessing, label
mapping, model version and optional probability/decision-score capabilities consistently
across A1–A4. No implementation stubs are needed for this documentation task.

## Source contract: verify before implementation

Reported source: separate frozen PostgreSQL/pgvector image `brandbridge-freeze:v1`,
at `127.0.0.1:5433`, database `brandbridge`, read-only user `trainer`. The application
Supabase database is separate. Never include credentials in recorded source identity.

| Purpose | Reported field/source |
|---|---|
| Post identity/group | `public.creator_content_items.id`, `.creator_id` |
| Only prediction input | `public.creator_content_items.caption` |
| Target | `metrics_json->>'content_category'` |
| Creator membership | `splits.creator_role` (`creator_id`, `role`) |
| Label/source audit | `data_provenance`, relevant synthetic/label metadata if present |

Reported snapshot facts from prior project context, **not newly verified by this
documentation task**: 23 categories; 38,942 posts with category and topic labels;
34,807 labelled pool posts; 4,135 labelled test-only creator posts. These are not
guaranteed eligible-caption counts. Category classification does not require a topic
label. Verify schema, counts and eligibility before implementation. No database was
connected to for this documentation task.

For each future dataset version record source image/snapshot identity (including
available image ID, T0 and export hashes), tables/views, fields, exact queries or
Parquet selection, eligibility rules and input hashes. Record counts at every stage,
exclusions, cleaning, duplicates, conflicting labels and label provenance limitations.
Do not infer trustworthy labels merely from `PUBLIC_OBSERVABLE` provenance.

Future eligibility must explicitly address missing/blank captions or categories,
unknown creator roles, orphan IDs, malformed JSON and conflicting labels. Reject or
quarantine invalid records with reasons. Define normalization/versioned duplicate
fingerprints and preserve raw text separately from model input. Do not invent labels
or silently collapse categories. Keep human-reviewed gold data separate.

## Leakage-safe splits and model selection

1. Preserve existing `test_only` creators for explicitly requested final evaluation.
   Exclude them from fitting, preprocessing selection and Development labels. Test
   campaigns and `eval/pair_labels.json` are not training/tuning sources.
2. Campaign Train/Validation/Test assignments are not caption splits. Split eligible
   **pool creator groups** approximately 80% Train / 20% Development with a recorded
   seed, subject to category coverage and audit; report both creator and post ratios.
3. Keep creator identities and linked accounts together where known. Inspect exact,
   near-duplicate and template captions across creators and proposed splits. Record
   the detection method and resolve leakage using a fixed grouping/exclusion policy;
   do not use final Test outcomes to choose that policy.
4. Audit category support by creators as well as posts. Document exclusions or
   limitations where meaningful evaluation is impossible. Do not force unsafe splits
   to achieve category coverage or merge labels without an explicit decision.
5. Save exact post/group/creator assignments, dataset and split versions, hashes,
   algorithm/version, seed, exclusions and category mapping. Reuse them for A1–A4.
   Shared inputs must be fixed before comparing approaches; version any change.
6. Fit vocabulary, IDF, learned preprocessing, feature transforms, model parameters
   and fine-tuning on Train only. Select hyperparameters and thresholds using
   Development. Keep the same inputs, split and evaluation definitions across models.
7. No final Test evaluation until explicitly requested. Freeze the chosen procedure
   first. Record whether final refitting on Train + Development occurs and use a
   consistent documented policy across approaches; never use the refitted model to
   claim an independent Development score.

## Metrics and comparison protocol

Mandatory: Macro-F1 (primary), accuracy, weighted-F1, per-category precision/recall/F1
and support, count and row-normalised confusion matrices, creator-average accuracy,
training duration and end-to-end inference throughput.

Creator-average accuracy is the unweighted mean of per-creator post accuracy within
the evaluated split. Record the creator count and exclude no creator silently.
Fix and record category ordering and evaluated category coverage. Proposed default:
zero-division scores and zero-support normalised rows are zero and explicitly flagged;
report absent/unevaluable categories alongside the fixed metric label set, rather than
silently changing the Macro-F1 denominator between runs.

Record hardware, device, batch size, warm-up, model-loading inclusion/exclusion and
timing boundaries. Training timing includes fitted preprocessing/feature generation
and model fitting; report components separately. End-to-end inference includes raw
caption preprocessing, embedding generation when relevant and prediction; separately
report cold loading and steady-state timings. Synchronise accelerators for timing.
For embedding approaches record generation duration, cache use, model revision and
actual monetary cost (including zero/local or unavailable with explanation).

Predeclare tuning budgets (trials, search space, seed and time/compute budget) and
report differences; do not imply equal effort when budgets differ. Report provenance
and duplicate/template limitations and category imbalance. Later extensions include
calibration, coverage versus accuracy, learning curves, multiple seeds and uncertainty
estimates grouped by creator. Do not add these to the initial A1 scope automatically.

## Decisions to resolve during the first data audit

Exact eligible counts; label quality and generation process; linked identity coverage;
duplicate/template thresholds; rare-category evaluation policy; exact grouping seed;
final-refit policy; hardware and tuning budgets. Select a persistent output root and
verify optional dependencies then. None of these justify accessing the database or
training a model during this documentation-only task.
