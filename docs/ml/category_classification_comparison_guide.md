# Frozen comparison report: two taxonomy views

This offline saved-prediction report extends the existing
[comparison register](../../experiments/category_classification/comparison.md) and
[preservation archives](../../experiments/category_classification/archives/README.md).
The [frozen candidate register](category_classification_frozen_register.md) records
which historical candidates are designated and which evidence is missing.

## Scenarios and verified populations

| Scenario | Fixed targets | Included posts | Excluded posts | Creators | Public-observable | Synthetic |
|---|---:|---:|---:|---:|---:|---:|
| original_23 | 23 | 6,986 | 0 | 234 | 469 | 6,517 |
| reduced_12 | 12 | 6,836 | 150 | 234 | 410 | 6,426 |

Definitions are versioned at
[original_23_v1.json](../../experiments/category_classification/taxonomies/original_23_v1.json)
and [reduced_12_v1.json](../../experiments/category_classification/taxonomies/reduced_12_v1.json).
Every original label has an explicit mapping. Source labels, prepared dataset,
splits and trained models remain unchanged.

Reduced targets merge Beauty/Fashion; Fitness/Sports/Yoga; Food/Nutrition.
**Lifestyle remains a separate target.**
Comedy, Education, Film, Finance, Kids, Music, Tech and Travel remain unchanged.
Exclusions, determined using the **original true label only**, are Art 2, Auto 3,
Dance 54, Gaming 10, Parenting 57, Pets 2 and Sustainability 22: total 150.
These counts were computed from the immutable Development source and checked against
reference counts; they are not substituted for observed counts.

A retained row predicted as an excluded category is kept and marked
`__excluded_prediction__`. It remains wrong and contributes false negatives. The
sentinel is not a thirteenth macro-F1 target. Original predictions remain inspectable.
Reduced confusion matrices have 12 true rows and 13 prediction columns, including
the sentinel; counts must sum to 6,836. Original matrices are 23×23 and sum to 6,986.
No probabilities/margins are combined or used to choose another prediction.

**Reduced-taxonomy results are post-hoc sensitivity rescores of existing predictions.
Changes reflect broader labels and a narrower evaluation population, not newly
improved models.** No new model-selection winner is declared.

## Reproduce

From any working directory, use the script's absolute path or run from repository root:

```bash
conda activate brandbridge
python scripts/build_category_classification_comparison.py validate
python scripts/build_category_classification_comparison.py build --scenarios original_23 reduced_12
python scripts/build_category_classification_comparison.py build --scenarios reduced_12
```

The script resolves repository-relative paths against its own repository, not the
shell directory. `--register` and `--output` optionally select explicit paths.
Generated outputs with captions must remain outside Git or under ignored
`experiments/category_classification/outputs/`. Every build creates a unique directory
and never overwrites historical runs. No model/encoder is loaded; no database,
network/model API, reserved Test, inference, training or refitting is invoked.

Generated outputs include `report.html`, `comparison_manifest.json`,
`validation_summary.json`, `scenario_comparison.csv` and each scenario's
`overall_metrics.csv`, `per_category_metrics.csv`, `provenance_metrics.csv`,
`aligned_predictions.csv`, `confusion_matrices.json`, `population_summary.json` and
`excluded_prediction_breakdown.csv`. Model artifacts are referenced rather than copied.
CSV files contain raw private text; import them as data, not executable spreadsheet formulas.

The self-contained HTML has a scenario selector, fixed-role candidate inventory,
completeness/hashes, population/mapping, sortable comparisons, F1 heatmap,
provenance tables, side-by-side searchable errors, rectangular confusion matrices,
practical metadata/timing scopes and cross-scenario sensitivity view. It needs no
backend, CDN or network requests. Hindi/Hinglish, emoji and multiline captions are
preserved. Embedded JSON is escaped against script termination and table contents
are escaped; captions are inert data.

## Verification and interpretation

Stable post IDs align all participating candidates against the same frozen
Development frame. Duplicate IDs, incomplete populations, unexpected rows, mismatched
true labels/creators, incompatible dataset/split/taxonomy and invalid predictions
are explicitly excluded with reasons; corrupt source checksums fail clearly. Missing artifact sets remain explicit gaps and do not produce invented
metrics. All five designated candidates now have aligned saved predictions. Method 03 uses the completed balanced baseline and Method 04 uses the supplied completed tuned run. Missing Method 04 encoder-training artifacts remain explicit preservation/timing gaps, without blocking saved-prediction rescoring.
Authoritative rankings are not generated.

Original recomputed accuracy, fixed-23 macro-F1, weighted-F1 and creator-average
accuracy match historical saved metrics for all five available candidates within
absolute tolerance `1e-9`. Historical and recomputed values remain separate in the
validation summary; discrepancy flags do not overwrite original metrics.
All scenario confusion sums equal their retained populations.

Creator-average accuracy first averages retained-post correctness per creator, then
over creators with any retained posts. Provenance reports distinguish fixed 23/12
macro-F1 from true-supported-category macro-F1 and disclose category lists and
predictions outside those lists. Provenance describes records, not label review.

Error filters use scenario-mapped correctness/disagreement. Original-label disagreement
is a separate explicitly labelled filter. Participating exports are listed above the
inspector, including non-authoritative exports. Filters cover true/predicted target,
chosen candidate, provenance, any/all wrong, mixed correctness, disagreement,
excluded predictions and case-insensitive caption search. The inspector paginates
100 matching rows at a time.

Recorded timings/artifact sizes retain their scopes; classifier-only sizes do not
stand in for the full encoder footprint. Hardware, counts, precision, batch size,
loading boundaries and environment are available where historical records supply
them. Missing values remain unavailable, and unlike timing measurements are not ranked.
No new inference benchmark was run.

Known limitations: synthetic-heavy Development, only 469 public-observable original
posts/limited creator coverage, unknown label-review provenance, template overlap,
rare-category instability, repeated Development selection, unequal search budgets,
uncalibrated native scores, no independent Test and reduced product coverage.
Historical 16-category/other taxonomy analyses are separate; they are not mixed into
these two scenario definitions.

## Files and checks

- `backend/app/ml/evaluation/category_frozen_comparison.py`: register/data validation,
  stable joins, scenario mapping, shared fixed-label metrics and private exports.
- `backend/app/ml/evaluation/category_frozen_html.py`: inert JSON and offline browser UI.
- `scripts/build_category_classification_comparison.py`: thin validate/build CLI.
- `backend/tests/unit/test_category_frozen_comparison.py`: small synthetic correctness fixtures.

```bash
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest \
  --confcutdir=backend/tests/unit backend/tests/unit/test_category_frozen_comparison.py -q
ruff check backend/app/ml/evaluation/category_frozen_comparison.py \
  backend/app/ml/evaluation/category_frozen_html.py \
  scripts/build_category_classification_comparison.py \
  backend/tests/unit/test_category_frozen_comparison.py
```

The comparison manifest records raw-file hashes separately from any existing logical
fingerprints; it records register/scenario versions/hashes, source presence/hash
verification scope, included/excluded candidates, populations, metric conventions,
validation outcomes, generation time and code revision/dirty state. Source-file hashes
also identify the reporting implementation; a Git revision alone does not capture
uncommitted work.

## Generated report and inspected results

Historical original_23/reduced_11 five-candidate report (preserved):
[Open the historical report](../../experiments/category_classification/outputs/comparisons/2026-11-13_191142_frozen_comparison_604cafa6/report.html).
The directory uses a UTC timestamp; generation occurred on 14 November 2026 in India.
It is private and ignored by Git. All five original metric sets reconcile within
1e-9 and all ten scenario/candidate confusion matrices sum to the full scenario
population. The original preserved selection roles are unchanged.

The HTML was rendered in isolated headless Chrome. Both scenario selectors, matrix
column counts, participating candidates and excluded-prediction filters were checked;
no browser runtime exceptions were observed. Local screenshots were inspected. No
network-backed visualization dependencies were introduced.

## Taxonomy revision: active reduced_12, historical reduced_11

The active defaults are **original_23** and **reduced_12**, defined in the shared
[scenario catalogue](../../experiments/category_classification/taxonomies/scenario_catalog_v1.json).
reduced_12 v1.0.0 keeps Lifestyle separate and merges only Beauty/Fashion. All other
merges/exclusions are unchanged. The generator compares the complete ordered retained
post-ID lists for reduced_11 and reduced_12, records their shared identity hash and
fails if they differ. Both retain 6,836 posts; only mapping/target width differs.

The original [reduced_11 definition](../../experiments/category_classification/taxonomies/reduced_11_v1.json)
and all old generated outputs remain untouched. They are historical, not relabelled.
Reproduce the historical mapping explicitly:

```bash
python scripts/build_category_classification_comparison.py build --scenarios reduced_11
```

Register metadata is version 1.2.0; the previous 1.1.0 JSON is preserved as
`registries/frozen_candidates_v1_1_0.json`. Candidate identities, artifact references
and original selection roles are unchanged. Console menus use the catalogue's active
choices; historical scenario APIs remain compatible. Restart an existing console
process to load the revised definitions; no inference is required to change its menus.

### Current active report

[Open original_23 / reduced_12](../../experiments/category_classification/outputs/comparisons/2026-11-14_034811_frozen_comparison_dabc5de0/report.html).
Real input validation confirms 6,986 original posts, 150 exclusions and 6,836 retained
posts for every candidate. Ordered retained IDs match the historical reduced_11 set
exactly. All original_23 metrics remain unchanged within 1e-9; all five reduced_12
matrices are 12×13 and sum to 6,836. An explicit historical reduced_11 build reproduces
all five original historical metric rows within 1e-9.

Revision verification: 44 focused comparison/console fixture tests passed; Ruff and
JavaScript syntax checks passed. The active report was inspected in isolated Chrome:
scenario switching, 12-target population, 13 prediction columns (plus table row label),
F1 heatmap and saved-error filtering worked with zero runtime exceptions. No inference
was triggered during these checks. Original/reduced_11 definition byte hashes remain
unchanged. Prior generated outputs are preserved.

## Colab and Drive handoff context

This is a documentation-only plan, not an implemented notebook or runtime change.
The authoritative [execution/storage arrangement](category_classification_working_agreement.md#current-execution-and-storage-arrangement--14-november-2026)
records the user-supplied Drive link, sibling method folders, configurable-root intent
and failed read-only Drive access check. Do not use the obsolete Method01-under-Method04
layout. Current active scenarios are original_23/reduced_12; historical reduced_11
remains explicitly reproducible.

### Existing components to reuse

All paths below exist in this repository. They are reuse candidates, not proof that
an unchanged local launcher is already Colab/GPU-ready.

| Component | Existing responsibility and Colab relevance |
|---|---|
| `experiments/category_classification/registries/frozen_candidates_v1.json` | Exact five candidate/run identities, artifact references, saved class-order evidence and hashes; no new selection |
| `experiments/category_classification/taxonomies/scenario_catalog_v1.json` and its three definition JSONs | Active/historical scenario IDs, complete mappings, ordered labels, display names and definition versions |
| `backend/app/ml/inference/category_console/catalog.py` | Registry allowlisting, artifact/dependency checks and `map_prediction`; existing paths/residency logic is local-oriented |
| `backend/app/ml/inference/category_console/adapters.py` | Per-method inference wrappers, exact existing preprocessing, sklearn `predict` behaviour, native score types and actual devices |
| `backend/app/ml/inference/category_classification.py` | Method 01 trusted pipeline loading/prediction, LR probabilities and SVM margins |
| `backend/app/ml/training/category_classification/category_classification_method_02_FROZEN_EMBEDDINGS/{encoder,inference}.py` | Pinned E5, exact-once query prefix, masked pooling/L2 normalisation and classifier bundle validation |
| `backend/app/ml/training/category_classification/category_classification_method_03_TRANSFORMER_FINE_TUNING/{inference,data,runtime}.py` | Selected transformer checkpoint/tokenizer loading, saved cleaning/tokenisation, inference mode and device handling |
| `backend/app/ml/training/category_classification/category_classification_method_04_FINE_TUNED_EMBEDDINGS/{encoder,stages}.py` | Adapted E5 encoder plus selected LR bundle; missing adapted weights must never fall back to pretrained E5 |
| `backend/app/ml/inference/category_console/{service,worker,storage}.py` | Sequential isolated execution, cancellation, stable row IDs, CSV limits/escaping, exact JSON export and separate reviews |
| `backend/app/ml/evaluation/category_frozen_comparison.py` | Saved-prediction alignment, scenario mapping, fixed-label metrics, retained-population checks and scenario exports |
| `backend/app/ml/evaluation/category_frozen_html.py` | Offline consolidated HTML report and error inspector |
| `scripts/build_category_classification_comparison.py` | Thin validate/build entry point; currently local-root based, requiring verified path resolution before Colab reuse |
| `backend/app/ml/training/category_classification/{text,config,data_contract}.py` | Preserved cleaning, path/hash helpers and immutable dataset/Development alignment contract |

The local console's web/service/worker request choices currently target auto/cpu/mps;
a Colab CUDA path still needs an explicit future bridge. Do not claim the existing
browser console/worker already offers an explicit CUDA option. Reuse model adapters
and lower-level loaders, keeping notebook cells thin rather than duplicating model
logic. Method 02's strict archived bundle numerical-identity checks and every method's
saved class order/preprocessing must be reviewed when changing runtime/device.
The training notebooks are historical workflows, not a future prediction notebook to
Run all. No notebook or runtime adapter was implemented by this context update.

### What a future Colab code bundle needs

- Preserve the `backend/app/...` package tree and `__init__.py` files for the reusable
  inference, training helper and evaluation modules above. Existing imports reference
  `app.ml.bbdata` and shared dataset helpers; include required source modules, not
  just a copied UI script. Having those modules does not authorise reading databases
  or protected data.
- Include the thin comparison script for saved-prediction analysis, frozen register,
  shared scenario catalogue/definitions and any explicitly selected configuration
  needed by the loaders. Preserve evidence/run metadata; root resolution will be an
  entry-point concern, not edits to archived manifests.
- Include optional ML dependency specifications as references:
  `backend/requirements-category-classification.txt`,
  `backend/requirements-frozen-embeddings.txt`,
  `backend/requirements-transformer-classification.txt`, and
  `backend/requirements-fine-tuned-embeddings.txt`. Existing
  `notebooks/model_experiments/requirements-method03-colab.txt` and
  `requirements-method04-colab.txt` provide prior Colab packaging conventions.
  Verify compatible versions rather than installing these all blindly: some include
  general application requirements, and archived sklearn/joblib/Torch environments
  differ. Do not replace Colab's CUDA Torch with a Mac/CPU wheel by accident.
- For analysis, make the designated saved Development predictions, metrics and
  supporting metadata available; the current comparison builder also verifies the
  original prepared pool dataset/split artifacts. No model load or GPU is needed.
- For new predictions, make the designated pipeline/classifier and exact required
  encoder/tokenizer files available. Use user-supplied caption inputs. Dataset/split
  files, optimiser states and embedding caches are not prerequisites for predicting
  new captions. Optimiser `.pt` files are unnecessary for inference.
- Ordinary adapter/scenario tests are in `backend/tests/unit/test_category_console.py`
  and `test_category_frozen_comparison.py`; package them independently of the API's
  application conftest if running fixture checks in Colab, as earlier transfer tools
  already do. Existing package scripts show this pattern; no new transfer ZIP was built.

No production frontend, database container, credentials, `.env`, reserved Test exports
or test pair-label files should be included merely to make the notebook run.

### Verification still needed before the next implementation

1. Access from the intended Google account, Drive mounting and the actual configured
   root; the supplied link returned 404 for the connected account in this session.
2. An inventory of actual internal subpaths under each sibling method folder, including
   whether Method01/02 contain an additional archive/payload wrapper.
3. Registered run/checkpoint/classifier/tokenizer completeness and hash correspondence
   for the uploaded copies; local verification does not transfer automatically to Drive.
4. Read-only relocation rules for local register paths, archived encoder caches and
   historical absolute Colab bundle references, keeping exact candidate identities.
5. Colab runtime/Python/package versions, CPU/CUDA availability, RAM/storage budget and
   small load/inference checks only when separately authorised. Existing local readiness
   observations are not claims about Colab readiness.
6. Whether the next notebook should analyse saved predictions, predict new captions,
   or both; exact input path/columns/counts, chosen preserved candidates and desired
   scenario views. Active defaults remain original_23/reduced_12.
7. An explicit persistent output root and a code-transfer approach (repository snapshot
   or allowlisted private code bundle); where to put input files/new results is still
   a future choice. Keep all frozen run folders untouched.

This context update made no Drive file changes, notebook/runtime changes, training,
inference, database accesses or reserved Test evaluations. No commits or pushes.
