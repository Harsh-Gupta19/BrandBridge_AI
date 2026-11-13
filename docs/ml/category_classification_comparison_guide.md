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
| reduced_11 | 11 | 6,836 | 150 | 234 | 410 | 6,426 |

Definitions are versioned at
[original_23_v1.json](../../experiments/category_classification/taxonomies/original_23_v1.json)
and [reduced_11_v1.json](../../experiments/category_classification/taxonomies/reduced_11_v1.json).
Every original label has an explicit mapping. Source labels, prepared dataset,
splits and trained models remain unchanged.

Reduced targets merge Beauty/Fashion/Lifestyle; Fitness/Sports/Yoga; Food/Nutrition.
Comedy, Education, Film, Finance, Kids, Music, Tech and Travel remain unchanged.
Exclusions, determined using the **original true label only**, are Art 2, Auto 3,
Dance 54, Gaming 10, Parenting 57, Pets 2 and Sustainability 22: total 150.
These counts were computed from the immutable Development source and checked against
reference counts; they are not substituted for observed counts.

A retained row predicted as an excluded category is kept and marked
`__excluded_prediction__`. It remains wrong and contributes false negatives. The
sentinel is not a twelfth macro-F1 target. Original predictions remain inspectable.
Reduced confusion matrices have 11 true rows and 12 prediction columns, including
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
python scripts/build_category_classification_comparison.py build --scenarios original_23 reduced_11
python scripts/build_category_classification_comparison.py build --scenarios reduced_11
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
over creators with any retained posts. Provenance reports distinguish fixed 23/11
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

Current five-candidate report:
[Open the offline report](../../experiments/category_classification/outputs/comparisons/2026-11-13_191142_frozen_comparison_604cafa6/report.html).
The directory uses a UTC timestamp; generation occurred on 14 November 2026 in India.
It is private and ignored by Git. All five original metric sets reconcile within
1e-9 and all ten scenario/candidate confusion matrices sum to the full scenario
population. The original preserved selection roles are unchanged.

The HTML was rendered in isolated headless Chrome. Both scenario selectors, matrix
column counts, participating candidates and excluded-prediction filters were checked;
no browser runtime exceptions were observed. Local screenshots were inspected. No
network-backed visualization dependencies were introduced.
