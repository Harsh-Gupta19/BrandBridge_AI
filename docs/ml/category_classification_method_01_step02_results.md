# Step 2 results: class weighting

Executed on 12 November 2026 after explicit authorisation. Original 23 categories,
saved Train/Development split, word TF-IDF and C=0.5; only class weighting changes.
Both candidates converged without warnings, with one worker and one thread.

| Development metric | balanced | None |
|---|---:|---:|
| Macro-F1 (selection metric) | **91.97%** | 85.15% |
| Accuracy | 96.45% | **97.02%** |
| Weighted-F1 | 96.72% | 96.73% |
| Nutrition precision | 45.16% | **93.81%** |
| Nutrition recall | **99.29%** | 75.18% |
| Nutrition F1 | 62.08% | **83.46%** |
| Nutrition false positives | 170 | **7** |
| Nutrition false negatives | **1** | 35 |
| Public-observable accuracy | 47.12% | **57.78%** |
| Synthetic accuracy | **100%** | 99.85% |

**Selected: balanced**, following the predeclared Development Macro-F1 rule.
Removing class weights improves Nutrition precision/F1 and overall accuracy but
reduces rare-category F1: pets 100% -> 0% (two posts), finance 100% -> 46.15%
(ten posts), parenting 64.15% -> 51.95%, sustainability 8.70% -> 0% (22 posts).
The global selection is not uniformly best for every category or provenance group.

Run: `2026-11-12_150453_category_classification_method_01_TF_IDF_249d75b0`.
The run retains both candidates' fitted pipelines, predictions/probabilities,
per-category metrics, confusion counts and provenance scores as `candidate_000_*`
(balanced) and `candidate_001_*` (None). The selected-model report alone shows balanced;
the companion comparison displays both.

- [Comparison report (HTML)](../../experiments/category_classification/outputs/analyses/2026-11-12_150616_step02_class_weight_comparison/comparison.html)
- [Detailed comparison (Markdown)](../../experiments/category_classification/outputs/analyses/2026-11-12_150616_step02_class_weight_comparison/comparison.md)
- [Per-category comparison CSV](../../experiments/category_classification/outputs/analyses/2026-11-12_150616_step02_class_weight_comparison/category_comparison.csv)
- [Selected-model report](../../experiments/category_classification/outputs/2026-11-12_150453_category_classification_method_01_TF_IDF_249d75b0/report.html)
- [Configuration](../../experiments/category_classification/configs/category_classification_method_01_TF_IDF_step02_class_weight.yaml)

Generated reports are local ignored files, not distributed in Git.

Dataset SHA-256:
`fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.

Split SHA-256:
`c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

All 39 original dataset/baseline/tuning artifacts were checked unchanged. No database
access, Test evaluation, taxonomy merging or Train+Development refitting occurred.
This adds two real fits: cumulative method-01 real fits are now five. It remains
sequential Development-driven exploration. Template overlap, unknown label provenance,
predominantly synthetic data and tiny rare-class supports keep scores provisional.

The runner now retains detailed outputs for every fitted candidate, with fixture
tests verifying candidate persistence and exact Development membership. Fourteen
focused classification tests and focused Ruff passed. Steps 3–5 remain unrun.
