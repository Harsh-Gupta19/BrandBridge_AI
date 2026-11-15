# Model Experiment Notebooks

Use this directory for model comparison experiments.

## Method 03 on Colab

Use [BrandBridge_Method03_Colab.ipynb](BrandBridge_Method03_Colab.ipynb) with the
[transfer and GPU setup guide](../../docs/ml/category_classification_method_03_colab.md).
The notebook reuses the existing workflow and frozen pool data, checks CUDA feasibility,
and requires manual opt-in before a full baseline. Generated private ZIPs stay in ignored
experiment outputs; never upload `.env`, Test data or the entire Docker/ML archive.

## Method 04 on Colab

Use [BrandBridge_Method04_Colab.ipynb](BrandBridge_Method04_Colab.ipynb) and the
[Method 04 handoff](../../docs/ml/category_classification_method_04_FINE_TUNED_EMBEDDINGS.md).
Run through the disposable triplet GPU smoke only. Later stages are disabled and
require separate opt-in. The notebook calls shared Python code rather than duplicating training.

## Frozen-candidate readiness on Colab

Use [BrandBridge_Category_Readiness_Colab.ipynb](BrandBridge_Category_Readiness_Colab.ipynb)
with the [Step 3 usage guide](../../docs/ml/category_classification_colab_readiness.md).
This code-only transfer workflow audits and checks two captions per candidate;
it does not train or evaluate datasets. Run A–K after editing the central configuration.

## Frozen-candidate batch prediction and inspection

Use [BrandBridge_Category_Batch_Prediction_Inspection.ipynb](BrandBridge_Category_Batch_Prediction_Inspection.ipynb)
and the [Step 4 guide](../../docs/ml/category_classification_colab_batch.md) for an
initial 100-row exploratory CSV run, durable chunks, explicit resume, scenario views
and offline HTML inspection. Use the separate readiness notebook for diagnostics.

## Reviewed frozen evaluation and selection

[BrandBridge_Final_Evaluation_and_Selection.ipynb](BrandBridge_Final_Evaluation_and_Selection.ipynb)
uses explicit VALIDATE (default), PREDICT, REPORT and DECISION modes. Prepare and
approve the frozen package using the [Steps 6–7 guide](../../docs/ml/category_classification_final_evaluation.md)
first. It never automatically consumes caption Test assignments or chooses a model.
