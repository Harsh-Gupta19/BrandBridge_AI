# Machine Learning Roadmap

## Frozen comparison: original_23 and reduced_12

Experiments are frozen. The [candidate register](category_classification_frozen_register.md) and [offline comparison guide](category_classification_comparison_guide.md)
now reference the preserved Method 01 LR/SVM finalists, Method 02 selected run,
Method 03 balanced baseline and Method 04 tuned classifier. Older execution-stage
notes below are historical. No training, inference or Test evaluation is performed
by the comparison builder.

## Caption category classification

The separate caption-classification work is documented in the
[working agreement](category_classification_working_agreement.md),
[methodology](category_classification.md) and
[experiment guide](../../experiments/category_classification/README.md).
These define the planned A1–A4 comparison; they do not implement training.

The first offline implementation is documented in
[category_classification_method_01_TF_IDF](category_classification_method_01_TF_IDF.md),
including preparation, fixed splits, baseline/tuning and local reports.

Method 02's offline frozen E5 workflow is documented in
[its implementation guide](category_classification_method_02_FROZEN_EMBEDDINGS.md).
Its [measured Development results](category_classification_method_02_results.md)
include comparisons with both archived Method 01 finalists.

Method 03's [implementation guide](category_classification_method_03_TRANSFORMER_FINE_TUNING.md)
and [hardware feasibility handoff](category_classification_method_03_feasibility.md)
cover full XLM-R fine-tuning. The real MPS optimiser benchmark ran out of memory;
no full baseline, tuning or Test evaluation was launched.

Method 04 now has a separate [triplet-adapted E5 implementation and feasibility handoff](category_classification_method_04_FINE_TUNED_EMBEDDINGS.md).
Immutable inputs and Train-only sampling are audited; full training/extraction/classifier
fitting remain gated. Use the Colab notebook for the disposable CUDA smoke.

## Recommendation roadmap


The future recommendation system will compare:

- Logistic Regression
- Random Forest
- XGBoost

Potential features:

- `category_similarity`
- `audience_match`
- `country_match`
- `platform_match`
- `budget_match`
- `engagement_rate`
- `follower_score`
- `semantic_similarity`
- `creator_reliability`

Phase 1 does not train a model, select final weights, or expose recommendations as production behavior.

## Local prediction inspection

The [Category Prediction and Inspection Console](category_classification_inspection_console.md)
provides standalone local inference, scenario views, CSV exports and separate reviews.
It uses the frozen register and isolated sequential workers; no database or training
is involved. Check its readiness table before attempting a large encoder on the Mac.

## Colab inference readiness

The [Step 3 readiness guide](category_classification_colab_readiness.md) covers the
code-only transfer bundle, configured Drive bindings and sequential two-caption
checks for all five frozen candidates. Local fixture validation does not establish
live Colab readiness; run the notebook to verify uploaded artifacts and inference.

## Colab batch prediction and inspection

The [Step 4 batch guide](category_classification_colab_batch.md) describes the new
CSV notebook, explicit successful-readiness references, durable prediction chunks,
strict resume and self-contained side-by-side reports. It uses frozen models and
exploratory inputs only; no formal metrics, training, database or Test access.

## Human review of exploratory predictions

The [Step 5 review guide](category_classification_human_review.md) covers CPU-only
blind annotation, separate model-assisted findings, validation and an offline
comparison report from saved Step 4 chunks. It never reruns models or evaluates Test.

## Reviewed held-out evaluation and selection

[Steps 6–7](category_classification_final_evaluation.md) add read-only source/overlap
preparation, independent adjudication, explicit protocol approval/freeze and gated
Colab VALIDATE/PREDICT/REPORT/DECISION. Selection evaluation is distinguished from
untouched confirmation. No real formal inference or candidate selection has run.
