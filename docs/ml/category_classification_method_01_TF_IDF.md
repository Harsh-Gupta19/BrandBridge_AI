# category_classification_method_01_TF_IDF

## Final archive

Method 01 is archived as v1.0.0. Start with the
[final summary](../../experiments/category_classification/archives/method_01_v1_20261112T163454Z_7ee1102a/METHOD_01_SUMMARY.md),
[portable loading/verification instructions](../../experiments/category_classification/archives/method_01_v1_20261112T163454Z_7ee1102a/README.md)
and [archive manifest](../../experiments/category_classification/archives/method_01_v1_20261112T163454Z_7ee1102a/archive_manifest.json).
Both selected pipelines and one shared dataset copy are preserved locally, with native
scores, reports, search history and checksums. LR is the provisional macro-F1 winner;
SVM is retained as an alternative. Neither model is approved for production. No further
training, tuning, Test evaluation or Method 02 work is implied by this handoff.

Offline caption-only TF-IDF classification. A1 now includes the authorised Logistic
Regression / Linear SVM comparison; it adds no production integration or Test evaluation. Read the
[working agreement](category_classification_working_agreement.md) and
[methodology](category_classification.md) first.

For the verified saved-run audit, opt-in Food/Nutrition taxonomy sensitivity and
the controlled follow-up sequence, see the
[taxonomy and follow-up protocol](category_classification_method_01_taxonomy_and_followups.md).
The subsequently authorised [Step 2 results](category_classification_method_01_step02_results.md)
are available, followed by the authorised
[Step 3 results](category_classification_method_01_step03_results.md).
The [Step 4 bounded-search results](category_classification_method_01_taxonomy_and_followups.md#step-4--completed-bounded-search)
are now available, followed by the completed
[Step 5 Linear SVM comparison](category_classification_method_01_taxonomy_and_followups.md#step-5--completed-linear-svm-comparison). New runs retain per-candidate models, predictions,
per-category metrics and provenance breakdowns as well as selected-model outputs.

## Setup and private source configuration

All commands below start in the repository root. Activate the existing environment:

```bash
conda activate brandbridge
python -m pip install -r backend/requirements-category-classification.txt
```

No transformer/PyTorch dependencies are required. PyArrow writes reusable datasets;
Matplotlib generates local plots; PyYAML parses tracked configs. The reader accepts
only the explicitly configured local frozen endpoint/user, uses a read-only transaction
and never imports application settings or loads the root `.env`.

Use `--prompt-password` for interactive source reads, or privately supply the environment
variable named by `source.password_env` (default `BB_CATEGORY_DB_PASSWORD`). Never put
passwords in the YAML, command arguments or Git. The source is expected to be
`brandbridge-freeze:v1`; manifests distinguish configured image identity from independently
verified Docker image hashes. Missing credentials fail; no alternative DB is substituted.

## Commands

Inspect candidate settings without database access or fitting:

```bash
python scripts/train_category_classifier.py inspect
```

Read-only source/schema/role inspection and aggregate dataset audit (no saved snapshot):

```bash
python scripts/train_category_classifier.py audit --prompt-password
```

Create a new immutable dataset and split, then verify/reuse it:

```bash
python scripts/train_category_classifier.py prepare --prompt-password
python scripts/train_category_classifier.py reuse
```

Preparation refuses an existing destination. `reuse`, `baseline` and `tune` verify saved
fingerprints and never reconnect or regenerate assignments. For a deliberate new data
version, choose a new `dataset_dir` in configuration; do not delete/overwrite old results.

Run the fixed word baseline and two-candidate default search:

```bash
python scripts/train_category_classifier.py baseline
python scripts/train_category_classifier.py tune
```

Edit [the default configuration](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF.yaml)
or pass `--config path/to/config.yaml`. The
[expanded example](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF_expanded.yaml)
has 24 candidates; it is not run automatically. Inspect it explicitly before deciding
to tune. All commands accept `--config`.

The runner prints candidate count/settings/progress and the final HTML report path.
Open that file in a browser (replace the run directory with the printed one):

```bash
open experiments/category_classification/outputs/<run-id>/report.html
```

Classify new captions using a **trusted local** saved artifact:

```bash
python scripts/train_category_classifier.py predict \
  --artifact experiments/category_classification/outputs/<run-id>/pipeline.joblib \
  --caption "आज नया खाना बनाया 😋" --caption "A mountain trip with friends"
```

Joblib loading can execute code. Never load artifacts from untrusted sources. Prediction
uses the saved cleaner/model/label mapping; it does not use the YAML's feature settings
to rebuild the model. Probabilities are named by category, not anonymous decision scores.

## Data selection, audit and duplicate policy

SQL lives in [category_dataset_repo.py](../../backend/app/repositories/category_dataset_repo.py).
The reader verifies required fields and known creator roles, counts labelled records
by creator role without exposing protected category distributions, and extracts **pool
records only**, including unlabelled ones so missingness is auditable. It reads no test
captions, campaigns or pair labels. Source query and schema fields are recorded.

The shared preparation code retains raw captions unchanged. Blank captions/labels are
excluded. All records for identical cleaned captions with conflicting labels are excluded.
For same-label exact duplicates, retain the smallest sorted post ID and exclude others.
Before deduplication, group linked creators and creators sharing duplicate text, so
retaining one caption does not separate their remaining content across splits. Identity
links use common `creator_profiles.user_id`; there is no inferred cross-profile identity
matching. Exact duplicate fingerprints follow the versioned NFC/whitespace/placeholder
cleaner and are case-sensitive. Casefolded/no-hashtag/number-masked template overlap is
reported separately. This is not semantic deduplication.

Pool creator groups are assigned approximately 80/20 using seeded group permutations.
Choose the candidate split with fewest missing Train categories, then fewest coverable
Development categories, then closest creator ratio, then lexicographic group tie-break.
Categories with insufficient independent groups or absent Development support remain
visible. Training stops if Train misses an eligible category or has fewer than two.
Template overlap is a reported evaluation limitation, not claimed resolved leakage.

Snapshots contain:

- `dataset.parquet`: original/processed captions, IDs, category, role, provenance,
  group/hash, split and inclusion/exclusion reason.
- `split_manifest.parquet` and `.csv`: exact assignments including exclusions.
- `excluded_records.parquet`: excluded pool records with reasons.
- `data_audit.json`, `dataset_summary.md`, `dataset_manifest.json` (versions, hashes,
  preparation config/source), and preparation status.

These files live in the configured persistent `dataset_dir`, are private local data,
and must not enter Git. Future approaches reuse these exact snapshots/assignments.

## Cleaning and feature modes

Cleaning applies NFC, whitespace normalization, `BBURL` and `BBMENTION` placeholders.
It preserves Devanagari, Hinglish, numbers, hashtag text, punctuation and emojis. There
is no translation, transliteration, stemming or stopword removal. TF-IDF lowercasing is
separate and configurable (Unicode lowercase, including Latin; not casefold).

- `word`: custom Unicode tokenizer keeps letters/numbers and combining marks together,
  preserves hashtag tokens, and optionally emits emoji features. Punctuation alone is
  not a word. Practical emoji handling covers ZWJ, skin tones, variation selectors,
  flags and keycaps; it is not a complete Unicode grapheme/property implementation.
- `character`: standard `char` analyzer, default n-grams 3–5, including spaces,
  punctuation and emojis. N-grams may split Unicode grapheme/emoji sequences.
- `word_plus_character`: `FeatureUnion` of both TF-IDF branches. Both fit on Train only.

## Tuning, timing and results

The fixed Pipeline performs cleaner -> TF-IDF -> Logistic Regression. All vocabulary,
IDF and classifier fitting uses Train. Tuning explicitly predicts fixed Development;
there is no caption-level CV or implicit refit. Default search changes only C (0.5, 2.0).
Feature mode, word/char n-grams, min/max document frequency, max features, sublinear TF,
C, class weight and max iterations can be configured. Workers are intentionally fixed
at one; BLAS/OpenMP thread limits are configurable. Candidate caps are checked before
training. Among converged candidates, highest Development Macro-F1 wins; exact ties use
the first deterministic ParameterGrid candidate. Failed/unconverged candidates remain
recorded and cannot win. The selected model stays fitted on Train only.

Macro-F1 uses alphabetical fixed categories including unsupported Development classes
as zero, with `zero_division=0`. Per-category support and missing coverage are explicit.
Creator-average accuracy is the unweighted mean of each Development creator's accuracy.
The majority baseline uses the most frequent Train category, with alphabetical ties.

Training timing includes cleaner/TF-IDF/classifier fitting. Selected-model end-to-end
inference includes batched raw-caption cleaning, TF-IDF, predictions and probabilities;
it excludes disk/model loading and reports/plots. Candidate predictions warm the selected
pipeline first. CPU/hardware, batch size, threads and boundaries are recorded.

Each unique output directory contains resolved config, manifest (revision/dirty status,
dependencies/hardware/commands, data hashes, statuses and output hashes), candidate JSON,
`tuning_results.csv`, `metrics.json`, `data_audit.json`, per-category metrics, caption-bearing
predictions/probabilities, count/normalised confusion CSVs and PNG, pipeline artifact,
`summary.md`, `example_errors.csv` and self-contained escaped `report.html`.

The append-only comparison register is one exclusive JSON record per run under
`<output_root>/comparison_register/`, containing method/run IDs, dataset/split hashes,
Development identity, metrics, timings and artifact location. Outputs and data are
narrowly ignored; persistent paths outside the repo are also supported. Never publish
caption-bearing reports automatically.

An explicit ordered `candidate_list` of parameter overrides is also supported. Set
`search: {}` when using it; the runner rejects simultaneous grid/list definitions, empty
lists, unsupported parameters and budgets above `max_candidates`. Baseline mode still
uses fixed settings only. Exact ties select the first declared list candidate.

## Checks and current execution status

Fixture tests cover protected exclusions, creator identity isolation, saved split reuse
and hash checks, conflicts/duplicates, Unicode/emoji handling, Train-only vocabulary/IDF,
fixed Development predictions, metrics, report escaping, serialization and convergence
failure. They require no database, APIs or model downloads.

```bash
conda activate brandbridge
cd backend
pytest tests/unit/test_category_classification.py
ruff check . ../scripts/train_category_classifier.py
```

Do not report fixture scores as real dataset results. Record actual live preparation/
baseline/tuning status in the handoff; lack of private ML credentials is a valid reason
to stop at verified fixtures. No Test evaluation is implemented in this CLI.

Implementation verification on 12 November 2026: 14 category fixture tests and the
existing fixture-only leakage-helper test passed. The tracked
[comparison register](../../experiments/category_classification/comparison.md) records
the live-run limitation. A broader existing backend unit run returned 235 passed and
34 failed (YouTube/environment behavior and missing local social payload fixtures).
Whole-backend Ruff reported 15 issues in unchanged modeldev/synthetic files; the new
classification files passed their focused Ruff checks. Those unrelated files were not
modified. Frozen-data-dependent tests were excluded to avoid protected-data reads.

## Linear SVM output contract

Set `model_type: linear_svm` explicitly; old configurations default to Logistic
Regression. The Step 5 configuration defines three C candidates and max_iter=5000.
SVM predictions and inference expose named `decision_scores` / `decision_score__*`,
not probabilities. No calibration or softmax conversion occurs. Binary scores use
[-margin, margin] in classes_ order; multiclass scores are one-vs-rest margins.
Saved artifacts and reports record model type and native score type. Probability-only
diagnostics reject SVMs explicitly. Use the same CLI commands with the Step 5 config.
