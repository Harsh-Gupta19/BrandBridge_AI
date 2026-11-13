# Step 3 results: word versus word-plus-character TF-IDF

Executed on 12 November 2026 after explicit authorisation. Same original 23 categories,
dataset, creator split, shared cleaner, balanced weighting and C=0.5 selected in Step 2.
Only feature mode changes. Both candidates converged without warnings.

| Development measurement | Word only | Word + character |
|---|---:|---:|
| Macro-F1 (selection metric) | 91.97% | **92.54%** |
| Accuracy | 96.45% | **97.61%** |
| Weighted-F1 | 96.72% | **97.56%** |
| Errors | 248 | **167** |
| Nutrition precision | 45.16% | **62.33%** |
| Nutrition recall | **99.29%** | 98.58% |
| Nutrition F1 | 62.08% | **76.37%** |
| Nutrition false positives | 170 | **84** |
| Nutrition false negatives | **1** | 2 |
| Public-observable accuracy | 47.12% | **64.39%** |
| Synthetic accuracy | 100% | 100% |
| Word / character features | 50,000 / 0 | 50,000 / 50,000 |
| Training time | 7.68 seconds | 26.68 seconds |
| End-to-end inference (6,986 captions) | 1.26 seconds | 5.79 seconds |
| Inference throughput | 5,537 captions/second | 1,206 captions/second |

**Selected: word_plus_character**, using the predeclared Development Macro-F1 rule.
The model improves aggregate and public-observable scores in this Development
comparison, at approximately 3.5x training and 4.6x inference time on this machine.
It uses twice as many features. Neither class weights nor taxonomy were changed.

Run: `2026-11-12_155504_category_classification_method_01_TF_IDF_4ae844f8`.
`candidate_000_*` retains the word model; `candidate_001_*` retains the combined model.
Both include fitted pipelines, predictions/probabilities, per-category metrics,
confusion counts and provenance scores. The root report shows the selected candidate.

- [Both-candidate comparison (HTML)](../../experiments/category_classification/outputs/analyses/2026-11-12_155612_step03_feature_comparison/comparison.html)
- [Detailed comparison and limitations](../../experiments/category_classification/outputs/analyses/2026-11-12_155612_step03_feature_comparison/comparison.md)
- [Per-category comparison CSV](../../experiments/category_classification/outputs/analyses/2026-11-12_155612_step03_feature_comparison/category_comparison.csv)
- [Feature counts, quality and timing CSV](../../experiments/category_classification/outputs/analyses/2026-11-12_155612_step03_feature_comparison/overall_features_and_runtime.csv)
- [Selected-model report](../../experiments/category_classification/outputs/2026-11-12_155504_category_classification_method_01_TF_IDF_4ae844f8/report.html)
- [Step 3 configuration](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF_step03_features.yaml)

Generated files are local ignored artifacts, not distributed through Git. The
comparison directory also retains its generation script and prior-artifact inventory.

## Timing, representation and evaluation limits

Word n-grams are 1–2; character n-grams are 3–5 with the standard `char` analyser.
Each branch has its own 50,000-feature cap and L2 normalisation. FeatureUnion uses
equal branch weights and no final joint normalisation. This changes dimensionality
and feature-vector scale, so it is not an equal-parameter-count experiment. C remains
fixed by the controlled Step 3 protocol.

Inference benchmarks use the same 6,986 raw Development captions, batches of 128,
one CPU thread and first-batch warmup. Timing includes cleaning, feature extraction,
prediction and probabilities; it excludes disk output, plots and model loading.
Loading time and actual joblib file sizes are separately recorded. These are local
measurements, not guaranteed deployment throughput or runtime RAM measurements.

No reliable human-reviewed language subgroup was evaluated, so Hindi/Hinglish/emoji
benefits remain hypotheses. Word-specific coefficient/token diagnostics were not
applied to FeatureUnion. The known template overlap, unknown label quality, mostly
synthetic data and tiny rare-category supports remain; scores are provisional.

Dataset SHA-256:
`fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.

Split SHA-256:
`c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

Verified saved data/split hashes before fitting; both candidates' hashes, saved
prediction/probability consistency and identical non-feature settings after fitting.
All 64 files from the dataset and three prior runs remain byte-for-byte unchanged.
Only configuration, experiment outputs and documentation were added; no production
code change was needed for Step 3. This adds two real fits (cumulative total seven).
No database access, Test evaluation, split regeneration, merged taxonomy or
Train+Development refit occurred. Steps 4–5 have not run.
