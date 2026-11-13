# Model Experiment Notebooks

Use this directory for model comparison experiments.

## Method 03 on Colab

Use [BrandBridge_Method03_Colab.ipynb](BrandBridge_Method03_Colab.ipynb) with the
[transfer and GPU setup guide](../../docs/ml/category_classification_method_03_colab.md).
The notebook reuses the existing workflow and frozen pool data, checks CUDA feasibility,
and requires manual opt-in before a full baseline. Generated private ZIPs stay in ignored
experiment outputs; never upload `.env`, Test data or the entire Docker/ML archive.
