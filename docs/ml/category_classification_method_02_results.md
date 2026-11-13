# Method 02: measured Development results

Completed 12 November 2026. Exact method:
`category_classification_method_02_FROZEN_EMBEDDINGS`.
See the [implementation/command guide](category_classification_method_02_FROZEN_EMBEDDINGS.md)
for code responsibilities, configuration, cache resume and new-caption inference.

## Conclusion and selected model

Frozen multilingual E5 did **not** beat archived TF-IDF Logistic Regression on the
predeclared Development macro-F1 criterion. Retain Method 01's provisional selection;
no production selection or Test conclusion follows from this experiment.

All six declared candidates converged. C=1, balanced weights remained best; its
strictly matching completed baseline was reused at candidate 3. There were one
baseline fit and five new search fits, six unique classifier fits overall. No encoder
parameters were updated, no fitted transform was added, and no Train+Development
refit occurred. Declared ties retain the first candidate.

| Model | Macro-F1 | Accuracy | Weighted-F1 | Creator-average accuracy | Public-observable accuracy | Synthetic accuracy | Nutrition F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Archived Method 01 TF-IDF + LR | 0.929529 | 0.977097 | 0.976616 | 0.977172 | 0.658849 | 1.000000 | 0.778711 |
| Archived Method 01 TF-IDF + Linear SVM | 0.916155 | 0.979674 | 0.978279 | 0.979736 | 0.697228 | 1.000000 | 0.850649 |
| Method 02 baseline = tuned winner | 0.917753 | 0.975952 | 0.975836 | 0.976068 | 0.650320 | 0.999386 | 0.797688 |

Method 02 Nutrition: precision 0.673171, recall 0.978723, support 141,
67 false positives and three false negatives. It made 168 Development errors:
164 public-observable and four synthetic. Majority-class reference predicts fashion:
accuracy 0.064128 and macro-F1 0.005240.

| Candidate | C | Class weight | Macro-F1 | Accuracy | Action |
|---|---:|---|---:|---:|---|
| 0 | 0.1 | null | 0.530916 | 0.915689 | New fit |
| 1 | 0.1 | balanced | 0.909139 | 0.974234 | New fit |
| 2 | 1.0 | null | 0.740374 | 0.971801 | New fit |
| 3 | 1.0 | balanced | **0.917753** | 0.975952 | Verified baseline reuse; selected |
| 4 | 10.0 | null | 0.886045 | 0.978099 | New fit |
| 5 | 10.0 | balanced | 0.907992 | 0.977097 | New fit |

The fixed 23 sorted categories remain in every macro-F1 denominator. Undefined
scores/zero-support rows are zero and flagged, including provenance subsets with
incomplete category coverage. For example, synthetic data has no sustainability
support; its fixed-23 macro-F1 should not be interpreted as 23 supported categories.

## Verified inputs and encoder

Raw-byte SHA256 checks matched the requested immutable files:

* Dataset: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.
* Split assignments: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

Train: 26,708 posts, 937 creators, 636 independent groups; Development: 6,986
posts, 234 creators/groups. IDs, pool-only roles, exact assignments, original labels,
cleaned captions, and creator/group/identity/exact-caption isolation were verified.
Independent groups can combine multiple linked/duplicate-connected creators.
No source database access or dataset/split regeneration was necessary.

Encoder: `intfloat/multilingual-e5-base` at
`d128750597153bb5987e10b1c3493a34e5a4502a`, matching tokenizer revision,
verified attention-mask mean pooling, L2 normalisation, 768 dimensions, float32,
evaluation/inference mode, all parameters frozen. Exact-once `query: ` prefix,
shared minimal cleaning and original case were used. See the
[official guidance](https://huggingface.co/intfloat/multilingual-e5-base).

Actual device was Apple MPS, batch 8, Torch CPU threads 2; classifier threads 1,
prediction batch 128. No runtime fallback occurred. Platform macOS 26.7 arm64;
Torch 2.15.0, Sentence Transformers 3.4.1, Transformers 4.57.6, tokenizers 0.22.2,
NumPy 2.5.4, scikit-learn 1.9.1. The private handoff retains a package inventory and
source snapshot; no commit/push was made and the working tree remains dirty.

## Token audit and truncation

Counts include query prefix and special tokens, measured by the actual tokenizer
without truncation during the audit. Encoding then truncates to 512; no rows are dropped.

| Split / record provenance | Posts | Median | p90 | p95 | Maximum | Over 512 |
|---|---:|---:|---:|---:|---:|---:|
| Train public-observable | 2,244 | 80.5 | 311.7 | 416.0 | 689 | 33 (1.47%) |
| Train synthetic | 24,464 | 64.0 | 94.0 | 101.0 | 152 | 0 |
| Development public-observable | 469 | 129.0 | 480.0 | 586.8 | 648 | 36 (7.68%) |
| Development synthetic | 6,517 | 74.0 | 100.0 | 107.0 | 160 | 0 |

Overall truncation: 69/33,694 (0.205%); Train 0.124%, Development 0.515%.
Truncated Development accuracy: 15/36 = 41.67%, versus 97.88% on 6,950 untruncated
captions. These are different creator/category/provenance populations, so this
comparison does not establish that truncation caused the difference.

## Runtime boundaries and size

* Initial pinned-model file fetch: approximately 3m49s from the progress log; an exact
  first-download CLI wall timer was not retained. Future download actions print their
  snapshot-resolution/missing-file-download timer separately.
* First smoke encoder loading: 19.17 seconds; later baseline/tune loading: 7.67 seconds.
* Deterministic 24-caption smoke: 5.45 seconds, including long/script/emoji extremes.
  Its full-run estimate was 7,650 seconds, explicitly an estimate rather than a promise.
* Actual encoding calls: 810.61 seconds (13.51 minutes) over 132 cache chunks. This sum
  includes tokenization/forward/pooling/normalisation, excludes loading, token audit,
  cache I/O, and process/approval overhead; it is not total elapsed task time.
* Baseline classifier fit: 0.868 seconds. Five new search fits: 8.692 seconds; total
  six unique fits: 9.560 seconds. Selected candidate's new tune-fit time is zero
  **because the baseline was reused**, not because fitting was costless.
* Cached-vector predict plus probabilities on 6,986 Development vectors: baseline
  0.026 seconds, selected repeated evaluation 0.055 seconds. Neither is raw-caption speed.
* Warm raw-caption inference: baseline 24-caption coverage subset 1.799 seconds;
  repeated tuned benchmark on the same subset 3.046 seconds. Includes shared cleaning,
  tokenization, frozen encoding, normalisation, prediction/probabilities; excludes loading,
  warmup and output. MPS batch 8; one raw-caption warmup. Small timing samples vary and
  should not be extrapolated as stable full-corpus throughput without qualification.
* Archived Method 01 raw predict-plus-native-score times: LR 5.374 seconds, SVM 5.396
  seconds on **all 6,986** Development captions, CPU batch 128, one thread, warm pipelines.
  LR probabilities and SVM margins differ. These scopes/devices are not directly comparable
  with Method 02's 24-caption MPS benchmark; Method 01 was not rerun.
* Pinned encoder weights: 1,112,201,288 bytes; classifier: 71,955 bytes, plus tokenizer,
  configs, label map and manifest. Encoder weights are required for inference. Archived
  Method 01 pipelines are approximately 13.7 MB each. Local compute cost recorded as $0
  paid external compute, excluding electricity and existing hardware.

## Artifacts and exact references

All generated caption-bearing reports/predictions/models remain private in ignored outputs.

* Baseline: `2026-11-12_175102_category_classification_method_02_FROZEN_EMBEDDINGS_60073698`.
* Tune: `2026-11-12_175142_category_classification_method_02_FROZEN_EMBEDDINGS_c36eba63`.
* [Selected run report](../../experiments/category_classification/outputs/2026-11-12_175142_category_classification_method_02_FROZEN_EMBEDDINGS_c36eba63/report.html).
* [Supplementary comparison with runtime/reuse notes](../../experiments/category_classification/outputs/2026-11-12_method02_handoff_3ee9ab91/report.html).
* [Predictions](../../experiments/category_classification/outputs/2026-11-12_175142_category_classification_method_02_FROZEN_EMBEDDINGS_c36eba63/predictions.parquet).
* [Inference bundle](../../experiments/category_classification/outputs/2026-11-12_175142_category_classification_method_02_FROZEN_EMBEDDINGS_c36eba63/inference_bundle_manifest.json).
* [Source/package/integrity handoff](../../experiments/category_classification/outputs/2026-11-12_method02_handoff_3ee9ab91/execution_verification.json).
* Token audit: `2026-11-12_172802_category_classification_method_02_FROZEN_EMBEDDINGS_token_audit_e7819f93`.
* Cache: `experiments/category_classification/outputs/method02_embedding_cache/cbb47bfa6c9ced281a4261123158470d0c6a0c5c83b0f81337cfd783a490ef56`.
* Model cache: `experiments/category_classification/outputs/method02_models`.

The supplementary table uses the original baseline's actual fit and benchmark times
for the identical selected classifier; immutable tune outputs separately record its reuse
and repeated timings. It fills selected-run references and required encoder size without
rewriting either completed run. One earlier handoff source-copy attempt failed on a
nonexistent proposed `splits.py` path; that partial handoff is marked failed and the
linked replacement is complete. No training/data outputs were affected.

Both Method 01 finalists come from verified archive
`method_01_v1_20261112T163454Z_7ee1102a`: LR source run
`2026-11-12_160131_category_classification_method_01_TF_IDF_2d01a22f`, candidate 6;
SVM source run `2026-11-12_161655_category_classification_method_01_TF_IDF_f57875e6`,
candidate 0. Dataset/split/taxonomy and archived evidence checksums match.

## Verification and limitations

Focused offline fixture tests: 29 passed, one optional real-encoder test skipped by
default. Real CLI token audit/smoke, full encoding, baseline, search, report generation
and saved-bundle new Hindi-caption inference all ran successfully. That inference
check is functional validation, not a reviewed language-subgroup accuracy result.
Changed-code Ruff passes. The broader backend unit suite had 255 passed, seven
skipped and 34 failures in untouched social-integration tests (missing local saved
payload fixtures and existing YouTube/environment expectation mismatches); it is not
reported as a clean overall backend suite.

All 284 archived Method 01 file checksums and both Method 02 runs' artifact checksums
passed after execution. Baseline and tuned selected classifier bytes are identical;
current source/environment/cache fitting identity still matches the baseline. Original
dataset/split files, Method 01 runs/archive, Test and production code/databases were
unchanged. Method 02 did not access Test captions, campaigns or pair-label files;
prior separately authorised creator inspection was not used by this method.

Development is 93.28% synthetic. Record provenance is not verified label provenance.
The existing 1,576 cross-split heuristic template signatures affect 3,408 Development
captions (48.78%). Macro-F1 is fragile for rare supports: sports 1, art/pets 2 each,
auto 3; sustainability F1 is only 0.2222 on 22 Development posts. Sequential tuning
on the same Development data is not independent validation. No reliable Hindi/Hinglish
subgroup claim, calibration, Other class, rejection threshold or production approval
is provided. Methods 03/04 and encoder fine-tuning were not started.
