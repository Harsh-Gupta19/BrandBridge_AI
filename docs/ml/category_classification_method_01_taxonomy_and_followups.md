# Method 01: taxonomy sensitivity and controlled follow-up protocol

Method: `category_classification_method_01_TF_IDF`. Step 1 (audit) was completed first.
Step 2 was subsequently explicitly authorised and executed; see its
[results](category_classification_method_01_step02_results.md).
Step 3 was subsequently explicitly authorised and executed; see its
[results](category_classification_method_01_step03_results.md).
Step 4 was subsequently explicitly authorised and executed; results are recorded below.
Step 5 was subsequently explicitly authorised and completed; its results are below.
All five steps are now complete, with final Test still untouched.
Follow the [working agreement](category_classification_working_agreement.md),
[methodology](category_classification.md) and
[method guide](category_classification_method_01_TF_IDF.md).

## Preserved evidence

Verified original runs:

- Baseline: `2026-11-12_133758_category_classification_method_01_TF_IDF_89ebdbfe`,
  one Train-only Logistic Regression fit, C=1.0, balanced class weighting.
- Tuning: `2026-11-12_134140_category_classification_method_01_TF_IDF_128806e2`,
  two converged candidates (C=0.5 and 2.0), selecting C=0.5 by Development Macro-F1.

Both use the original 23-category task, same 6,986 Development captions and same
dataset/split/cleaning/TF-IDF feature specification. Original manifests' artifact
hashes and saved metrics reproduce from predictions. The baseline has accuracy
96.92%, Macro-F1 90.95%; the tuned selection has accuracy 96.45%, Macro-F1 91.97%.
The selected tuning model improves the selection metric, not every metric.

Dataset SHA-256:
`fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.

Split SHA-256:
`c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

Original dataset, split, configs, predictions, model artifacts and reports remain
unchanged. No trained-model comparison register is updated by sensitivity rescoring.

## Food/Nutrition taxonomy sensitivity

The original taxonomy is explicitly named `category_taxonomy_v1_23`. The opt-in
candidate is `category_taxonomy_v2_22_food_nutrition`. These names are retrospective
metadata: original run manifests did not already contain taxonomy IDs.

The complete, versioned [mapping](../../experiments/category_classification/configs/category_taxonomy_v2_22_food_nutrition.json)
maps food and nutrition to food_nutrition and all 21 other original labels to themselves.
Validation rejects missing, extra or unexpected labels and changes to other mappings.
This mapping is **not read by the training runner** and is not a new default.

The analysis maps both true and predicted labels on the same saved predictions. It
retains original and mapped labels and records `analysis_type: taxonomy_rescore`,
`retrained: false` in a separate result file.

| Development measurement | Original 23 categories | Candidate 22 categories |
|---|---:|---:|
| Posts | 6,986 | 6,986 |
| Correct | 6,738 | 6,792 |
| Incorrect | 248 | 194 |
| Accuracy | 96.45% | 97.22% |
| Macro-F1 | 91.97% | 93.24% |
| Weighted-F1 | 96.72% | 97.10% |

The comparison was reproduced from the actual tuned predictions. Exactly **54**
food/nutrition confusions become correct under a broader target definition. This is
**rescoring, not retraining**; the model and its predictions did not improve. Macro-F1
across different category sets has different classes/denominators and is not a directly
equivalent model comparison. Never mix those scores into one ranked leaderboard.

Taxonomy adoption is a product decision, not score optimisation. Future adoption needs:

1. An explicit product decision to adopt the candidate mapping.
2. The same eligible posts and creator assignments, with mapping consistently applied
   to Train, Development and, only when authorised later, final Test targets.
3. Retraining each approach under the adopted mapping; evaluating the same taxonomy,
   data and split versions for all four approaches.
4. Separate, preserved 23-category evidence and taxonomy-specific result registers.

No merged-taxonomy retraining or Test mapping/evaluation occurred now.

## Step 1 — completed data and evaluation audit

From the repository root:

```bash
conda activate brandbridge
python scripts/audit_category_classifier.py \
  --config experiments/category_classification/configs/step01_saved_evidence_audit.yaml
```

This command only reads local saved artifacts and performs frozen-model inference for
diagnostics. It never fits a model, reconnects to a database or regenerates splits.
Every invocation creates a new private analysis directory under ignored
`experiments/category_classification/outputs/analyses/`. It hashes all 39 original
dataset/baseline/tuned files before and after and verifies their byte preservation.

Outputs include `supplementary_audit.md`/`.json`, exact per-category split counts,
record and label provenance tables, nutrition error/diagnostic tables, zero-feature
counts, coefficient tables, blind review/companion CSVs, distinct taxonomy rescore
results, analysis configuration and source/output fingerprints. The audit is linked
to original run IDs and dataset/split hashes; it is not a training run.

Latest verified analysis for this task:
[supplementary audit](../../experiments/category_classification/outputs/analyses/2026-11-12_144933_step01_audit_64dbec00/supplementary_audit.md),
[blind review CSV](../../experiments/category_classification/outputs/analyses/2026-11-12_144933_step01_audit_64dbec00/label_review_sample.csv),
and [separate model companion](../../experiments/category_classification/outputs/analyses/2026-11-12_144933_step01_audit_64dbec00/label_review_model_predictions.csv).
These are local ignored artifacts, not files distributed through Git. An earlier
analysis from this same task is retained; no existing analysis directory was overwritten.
Six new audit/mapping fixture tests passed, as did focused Ruff and artifact/link checks.
An additional local check also found zero exact-caption overlap after lowercasing.

Confirmed findings:

- Train: 26,708 eligible posts / 937 creators / 636 connected groups; Development:
  6,986 / 234 / 234. Zero cross-split post/creator/user-ID/group/exact-caption overlap.
- 1,576 template signatures cross the final split, involving 3,408 Development posts
  (48.78%). Exact grouping does not establish semantic independence. The 300-creator
  connected component is entirely in Train. Scores are provisional because of this
  template-leakage risk and unknown label quality.
- Eligible records are 30,981 synthetic and 2,713 public-observable; label provenance
  is unknown. In Development, all 6,517 synthetic captions are correct, while just
  221/469 public-observable captions are correct (47.12%). All 248 errors are public-
  observable. Headline aggregate accuracy obscures this major source gap.
- Nutrition: 141 actual positives, 310 predicted positives, TP=140, FP=170, FN=1;
  precision 45.16%, recall 99.29%, F1 62.08%. Every FP/FN is public-observable.
- No Development caption has zero TF-IDF features. False-positive mean recognised
  unigram-token coverage is 86.95% (occurrence-based). Out-of-vocabulary language alone
  is not established as the cause. All probability columns/order/values reproduce
  from the selected model; additive contribution sums reproduce class logits.
- The earlier fingerprint-matched local source review already verified 35,102 pool
  category-labelled records, all also topic-labelled. Category-only records do not
  explain the historical 34,807. This audit reuses that evidence without DB access;
  the historical cause remains unresolved.

Leading positive Nutrition coefficients include protein, nutrition, healthy, diet,
to, health and #az. Caption-specific reports include top three named probabilities
and logits, intercepts, and feature contributions to Nutrition/predicted/true-category
scores. These are model contributions, not causal explanations or human label review.
Generic terms/hashtags can indicate learned artefacts, but their coefficients alone
do not prove why labels are incorrect.

The 76-row review sample contains correct/error strata, common/rare categories and
available provenance groups. It retains source labels and blank reviewer fields.
Keep model predictions in the separate companion until review is complete. It is
model-blind, not source-label-blind, and is not a representative accuracy sample.
No label was automatically rewritten or claimed human-reviewed.

If requested later, a template-disjoint sensitivity dataset or human-reviewed holdout
must be a separately versioned experiment. Do not silently fix the current split.
Class weighting, semantic ambiguity and synthetic-template effects remain hypotheses
until tested. Hindi/Hinglish/emoji gains cannot be claimed from aggregate scores.

## Step 2 — completed class-weight comparison

The two-candidate comparison has now run; balanced remains selected by overall
Development Macro-F1. See the [verified results](category_classification_method_01_step02_results.md)
for the Nutrition/provenance tradeoff and rare-category losses without class weights.
The original plan and reproducible commands follow; do not automatically rerun them.

Use **original 23 labels**, exact saved dataset/split, word TF-IDF and selected C=0.5.
Compare `balanced` versus `None` while keeping every other feature, preprocessing,
seed, thread and Logistic Regression setting fixed. A ready-to-review
[configuration](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF_step02_class_weight.yaml)
defines exactly two candidates. The current runner already supports this comparison.

After explicit authorisation, the command is:

```bash
conda activate brandbridge
python scripts/train_category_classifier.py inspect \
  --config experiments/category_classification/configs/category_classification_method_01_TF_IDF_step02_class_weight.yaml
python scripts/train_category_classifier.py tune \
  --config experiments/category_classification/configs/category_classification_method_01_TF_IDF_step02_class_weight.yaml
```

These were not executed as part of Step 1; they ran only after the subsequent Step 2 request.
Verify printed saved hashes against the evidence
above before a future run. Compare overall Development Macro-F1/accuracy, Nutrition
precision/recall/F1/false positives, rare-category changes and provenance-stratified
behavior. Existing per-category metrics and confusion matrices support FP calculation;
repeat the saved-model audit for richer diagnostics. Keep both candidate outcomes,
including failures and convergence warnings. Do not assume balancing is the cause.

## Step 3 — completed feature representation comparison

The two-candidate comparison has now run; word-plus-character is selected by
Development Macro-F1 (92.54% versus 91.97%), retaining balanced weighting and C=0.5.
See the [verified results and timing tradeoff](category_classification_method_01_step03_results.md).
The original protocol follows; do not automatically rerun it.

Use the configuration chosen after Step 2. Compare word-only versus
word-plus-character TF-IDF with the shared cleaner unchanged. Save the exact word/char
feature counts, timings, resource settings and performance. The existing runner supports
both modes, but create the specific comparison configuration only after Step 2 review.
Current coefficient/token-coverage diagnostics are explicitly word-model-specific;
extend them with fixture tests before interpreting a FeatureUnion model. Claimed
Hindi/Hinglish/emoji benefits require reliable reviewed subgroup measurements.

## Step 4 — completed bounded search

Run: `2026-11-12_160131_category_classification_method_01_TF_IDF_2d01a22f`.
All eight explicitly ordered candidates converged without warnings. The search repeated
the Step 3 reference, then varied C (0.25, 1, 2), min_df (1, 5), word unigrams or
sublinear_tf=False one setting at a time. Balanced weighting, character 3–5grams,
original 23 labels and saved dataset/split remained fixed. No Cartesian grid was run.

Selected candidate 6 uses word unigrams plus character features, C=0.5, min_df=2,
sublinear_tf=True and balanced weighting. It has 12,352 word and 50,000 character
features. The default baseline configuration was not changed.

| Development metric | Step 3 reference | Step 4 selected |
|---|---:|---:|
| Macro-F1 | 92.54% | **92.95%** |
| Accuracy | 97.61% | **97.71%** |
| Errors | 167 | **160** |
| Nutrition F1 | 76.37% | **77.87%** |
| Nutrition false positives | 84 | **77** |
| Public-observable accuracy | 64.39% | **65.88%** |

The sublinear_tf=False candidate scored Macro-F1 92.9479% versus the winner's
92.9529%: approximately 0.005 percentage points apart, not evidence of a robust
superiority claim. C=2 had higher accuracy (97.91%), Nutrition F1 (86.08%) and public-
observable accuracy (68.87%), but lower Macro-F1 (92.85%). Selection follows the
predeclared primary metric, not a claim of uniform improvement.

- [Full comparison HTML](../../experiments/category_classification/outputs/analyses/2026-11-12_161221_step04_bounded_search/comparison.html)
- [All eight candidates CSV](../../experiments/category_classification/outputs/analyses/2026-11-12_161221_step04_bounded_search/leaderboard.csv)
- [Selected category changes](../../experiments/category_classification/outputs/analyses/2026-11-12_161221_step04_bounded_search/selected_category_changes.csv)
- [Bounded configuration](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF_step04_bounded_search.yaml)
- [Selected-model report](../../experiments/category_classification/outputs/2026-11-12_160131_category_classification_method_01_TF_IDF_2d01a22f/report.html)

The runner now accepts ordered `candidate_list` overrides with `search: {}`. It rejects
ambiguous grid/list configurations, empty lists, unknown parameters and excess budgets.
Fifteen focused classification tests and focused Ruff passed. All 89 previous dataset/
run files were hash-checked unchanged, and the reference predictions reproduce Step 3.
This adds eight real fits, for a cumulative 15. All outcomes, warnings, models and
predictions remain saved. No database access, Test evaluation, split regeneration,
taxonomy change, Train+Development refit or Step 5 execution occurred. Template/source
limitations remain and this is sequential Development-driven exploration.

The original bounded-search protocol follows for reference:

Tune C, min_df, word n-grams and sublinear_tf with a small explicit budget. Prefer an
explicit candidate list (requires a small, tested runner extension) or a carefully
bounded current ParameterGrid; avoid a large Cartesian grid. Display the candidate
count before execution and preserve all attempted fits. Train on Train; select using
Development Macro-F1; retain converged candidates only with deterministic first-grid-
candidate tie-breaking. No Train+Development refit, automatic launch or Test access.

## Step 5 — completed Linear SVM comparison

Run: `2026-11-12_161655_category_classification_method_01_TF_IDF_f57875e6`.
Three predeclared LinearSVC candidates, C=0.1, 0.5, 2.0, all converged without warnings.
The best SVM C is 0.1 by Development Macro-F1. The existing selected Step 4 Logistic
Regression model was reused, not retrained. Both fitted vocabularies and IDF arrays
were checked exactly equal (12,352 word + 50,000 character features).

| Development metric | Selected Logistic Regression | Selected Linear SVM |
|---|---:|---:|
| Macro-F1 (selection metric) | **92.95%** | 91.62% |
| Accuracy | 97.71% | **97.97%** |
| Weighted-F1 | 97.66% | **97.83%** |
| Errors | 160 | **142** |
| Nutrition precision | 64.35% | **78.44%** |
| Nutrition recall | **98.58%** | 92.91% |
| Nutrition F1 | 77.87% | **85.06%** |
| Nutrition false positives | 77 | **36** |
| Public-observable accuracy | 65.88% | **69.72%** |
| Synthetic accuracy | 100% | 100% |
| Recorded training time | 24.69 s | 19.56 s |
| Prediction-only time, 6,986 captions | 2.80 s | 2.73 s |

**Logistic Regression remains selected under the predeclared Macro-F1 rule**, but is
not uniformly better. The Macro-F1 tradeoff is especially sensitive to tiny classes:
sports F1 drops 1.0 -> 0.6667 with only one actual Development sports post, while
gaming F1 drops 1.0 -> 0.9524 with ten posts. This ranking is not robust independent
proof that LR generalises better, especially given source/template limitations.

- [Comparison report](../../experiments/category_classification/outputs/analyses/2026-11-12_161849_step05_linear_svm_comparison/comparison.html)
- [All SVM candidates](../../experiments/category_classification/outputs/analyses/2026-11-12_161849_step05_linear_svm_comparison/svm_candidates.csv)
- [Per-category comparison](../../experiments/category_classification/outputs/analyses/2026-11-12_161849_step05_linear_svm_comparison/category_comparison.csv)
- [Quality/timing CSV](../../experiments/category_classification/outputs/analyses/2026-11-12_161849_step05_linear_svm_comparison/model_comparison.csv)
- [SVM configuration](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF_step05_linear_svm.yaml)
- [Selected SVM report](../../experiments/category_classification/outputs/2026-11-12_161655_category_classification_method_01_TF_IDF_f57875e6/report.html)

The builder, runner and trusted-local loader support opt-in `model_type: linear_svm`,
defaulting to Logistic Regression for old configurations. LinearSVC uses L2/squared-
hinge, one-vs-rest multiclass, dual=auto, max_iter=5000, balanced weighting and seed42.
Numerical C is not equivalent across LR/SVM objectives. Learned feature transformations
are identical, although the classifiers and their tuning budgets differ.

SVM files store `decision_score__<category>` in `model.classes_` order. Inference returns
`decision_scores`: uncalibrated margins, not probabilities; they need not sum to one
and cannot be compared with LR probability magnitudes. Binary SVM exposes [-margin,
margin] in class order. No softmax or calibration was applied. Probability-specific
diagnostics reject uncalibrated SVMs. Legacy LR models retain probability outputs.

Prediction-only timing uses identical raw-caption batches (128), one CPU thread and
warmup; excludes disk/model loading. Separate native-output timing is recorded, but
probabilities and margins are different outputs. Training times include feature/model
fitting from different runs, not paired simultaneous measurements. Joblib file sizes
are about 13.7 MB each; they are not runtime RAM measurements.

Twenty-four focused tests and focused Ruff passed, covering binary/multiclass SVM
score ordering, model reloads, persisted score columns and legacy LR behavior.
All 144 previous dataset/run files remain unchanged. Three new SVM fits bring the
cumulative real-fit count to 18. No database access, Test evaluation, calibration,
taxonomy/split change, Train+Development refit or production integration occurred.
The original plan follows for context; no additional search was launched.

Use the same selected TF-IDF feature specification as Logistic Regression and a modest
predeclared C budget. The model builder initially supported Logistic Regression only. Step 5 added: a model-type option using LinearSVC, artifact/schema handling and tests
for named **decision scores**, convergence and model loading; reporting must not call
decision scores probabilities. Extend probability-specific diagnostics explicitly or
mark unavailable. Do not add calibration unless separately requested. Compare quality,
category errors, training time and end-to-end inference cost on identical data/taxonomy.

## Sequential exploration and reporting discipline

Steps 2–5 are a **sequential Development-driven exploration**: later choices depend
on earlier Development outcomes. They are not independent confirmations. Preserve every
run and count cumulative tuning effort (existing baseline: one fit; existing tuning:
two fits; Step 1: zero fits). Predeclare each new budget and track failures too.
Current complete candidate results should remain visible, rather than reporting only
stage winners. Step 2 subsequently added two fits (cumulative total five); Steps 3–5
were not run as part of Step 2. Step 3 subsequently added two fits (cumulative total
seven). Step 4 subsequently added eight fits (cumulative total 15); Step 5 added three
SVM fits (cumulative total 18).
Final Test remains untouched until a separate explicit request.
