# Category classifier comparison register

## Frozen comparison: original_23 and reduced_12

Experiments are frozen. The [candidate register](../../docs/ml/category_classification_frozen_register.md) and [offline comparison guide](../../docs/ml/category_classification_comparison_guide.md)
now reference the preserved Method 01 LR/SVM finalists, Method 02 selected run,
Method 03 balanced baseline and Method 04 tuned classifier. Older execution-stage
notes below are historical. No training, inference or Test evaluation is performed
by the comparison builder.

## Method 04 — implemented; full experiment not executed

`category_classification_method_04_FINE_TUNED_EMBEDDINGS` adapts E5 with supervised
Train-only triplets, then freezes it for LR. The initial sampling audit gives
26,702 valid triplets and six skipped Sustainability anchors. All original classifier
records are preserved. CUDA is unavailable locally; a disposable GPU smoke is handed
off to Colab. No adapted classifier result or comparison score exists yet. See the
[implementation, audit and commands](../../docs/ml/category_classification_method_04_FINE_TUNED_EMBEDDINGS.md).
Earlier entries below describe their original local execution stages.

## Method 03 — implemented, not trained

`category_classification_method_03_TRANSFORMER_FINE_TUNING` uses pinned XLM-R base.
Only fixture checks, input/token auditing and a disposable Train-only benchmark ran.
The real AdamW step failed with MPS insufficient memory. There is **no Method 03
Development score or leaderboard entry**. See the
[feasibility handoff](../../docs/ml/category_classification_method_03_feasibility.md).
Method 01/02 results and archives remain unchanged; no Test evaluation occurred.

## Method 02 completed

Frozen multilingual E5 + Logistic Regression was executed on the same immutable
23-category Train/Development dataset. Baseline and tuned winner are C=1, balanced;
Development macro-F1 0.917753, accuracy 0.975952, public-observable accuracy 0.650320.
Six unique classifier fits (one baseline reused within the six-candidate grid).
It did not beat archived Method 01 LR on the declared macro-F1 criterion.
See the [measured results and artifact links](../../docs/ml/category_classification_method_02_results.md)
for all candidates, both Method 01 comparisons, runtime scopes and limitations.
No Test evaluation, database changes or production integration occurred.

Method: `category_classification_method_01_TF_IDF` (A1).

## Archived selected candidates — original 23-category task

[Final archive summary](archives/method_01_v1_20261112T163454Z_7ee1102a/METHOD_01_SUMMARY.md)
and [machine-readable comparison](archives/method_01_v1_20261112T163454Z_7ee1102a/comparison.csv)
preserve both candidates without altering the run history below.

| Retained role | Original run / candidate | Archive-relative pipeline |
|---|---|---|
| Provisional winner by Development macro-F1 | `2026-11-12_160131_category_classification_method_01_TF_IDF_2d01a22f`, candidate 6 | `payload/models/logistic_regression/original_run/pipeline.joblib` |
| Strong alternative: public-observable accuracy and Nutrition F1 | `2026-11-12_161655_category_classification_method_01_TF_IDF_f57875e6`, candidate 0 | `payload/models/linear_svm/original_run/pipeline.joblib` |

Pipeline paths are relative to the linked archive directory, not to the original
run directories. SVM was not promoted by retrospectively changing the primary metric.
Neither candidate is production-approved, and taxonomy rescores remain separate.

## Verified saved-run evidence (Step 1 audit)

The baseline and tuning runs now exist and their saved metrics/artifact hashes were
verified. Both use the same original 23-category dataset/split. Results are provisional
Development scores because of template overlap, synthetic-data concentration and
unknown label quality. Detailed fingerprints and interpretation are in the
[taxonomy/audit/follow-up protocol](../../docs/ml/category_classification_method_01_taxonomy_and_followups.md).

| Original run | Selected C | Macro-F1 | Accuracy | Weighted-F1 |
|---|---:|---:|---:|---:|
| `2026-11-12_133758_category_classification_method_01_TF_IDF_89ebdbfe` (baseline) | 1.0 | 0.909526 | 0.969224 | 0.969904 |
| `2026-11-12_134140_category_classification_method_01_TF_IDF_128806e2` (tuning) | 0.5 | 0.919672 | 0.964500 | 0.967190 |
| `2026-11-12_150453_category_classification_method_01_TF_IDF_249d75b0` (Step 2 selected balanced) | 0.5 | 0.919672 | 0.964500 | 0.967190 |
| `2026-11-12_155504_category_classification_method_01_TF_IDF_4ae844f8` (Step 3 selected word + character) | 0.5 | 0.925400 | 0.976095 | 0.975563 |
| `2026-11-12_160131_category_classification_method_01_TF_IDF_2d01a22f` (Step 4 selected word unigrams + character) | 0.5 | 0.929529 | 0.977097 | 0.976616 |
| `2026-11-12_161655_category_classification_method_01_TF_IDF_f57875e6` (Step 5 selected Linear SVM) | 0.1 | 0.916155 | 0.979674 | 0.978279 |

Step 2 additionally fitted the controlled unweighted candidate (Macro-F1 0.851503;
accuracy 0.970226). Both outcomes and the Nutrition/provenance tradeoff are preserved
in the [Step 2 results](../../docs/ml/category_classification_method_01_step02_results.md).

Food/Nutrition rescoring is a **separate analysis type**, not a trained model, and is
excluded from this trained-model comparison. Original generated run/register files
were not modified. The audit task did not run follow-ups; Step 2 ran only after a
subsequent explicit request. Step 3 then ran after its own explicit request; see its
[results](../../docs/ml/category_classification_method_01_step03_results.md).
Step 4 then ran after explicit authorisation; see its
[results](../../docs/ml/category_classification_method_01_taxonomy_and_followups.md#step-4--completed-bounded-search).
Step 5 then ran after explicit authorisation; see the
[Linear SVM comparison](../../docs/ml/category_classification_method_01_taxonomy_and_followups.md#step-5--completed-linear-svm-comparison).
All five steps are complete. Logistic Regression remains selected by Macro-F1, while
SVM improves accuracy and Nutrition F1; tiny-class supports make this ranking fragile.
SVM stores uncalibrated decision scores, not probabilities. Final Test remains untouched.

## Historical implementation handoff

At the initial implementation handoff, no live Development scores were available. During implementation on 12 November
2026, the explicit frozen connection could not authenticate/connect with the available
private configuration. No live snapshot, baseline, tuning or Test evaluation was run.
The previously reported source counts remain unverified by this implementation task.
Small synthetic fixtures exercised preparation, tuning and reporting only; their scores
are not dataset performance estimates.

Successful future runs automatically append exclusive JSON records under
`<output_root>/comparison_register/<run-id>.json`. Each record identifies method/run,
dataset and split fingerprints, Development evaluation, metrics, timings and artifact
location. Do not overwrite those records. Add reviewed aggregate comparisons below
only when actual runs exist; never copy caption-bearing results into Git.

| Run ID | Method ID | Dataset hash | Split hash | Evaluation split | Macro-F1 | Accuracy | Weighted-F1 | Training / inference time | Artifact location |
|---|---|---|---|---|---|---|---|---|---|

Commands and configuration: [method guide](../../docs/ml/category_classification_method_01_TF_IDF.md).
