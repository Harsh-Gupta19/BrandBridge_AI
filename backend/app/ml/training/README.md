# Training

Future training code will compare Logistic Regression, Random Forest, and XGBoost baselines using versioned datasets and reproducible evaluation outputs.

Do not place notebook-only experiments directly into production APIs.

Caption training data: use `prose_groups.load_caption_training_rows` for duplicate
group IDs, split-specific weights and overlap flags (default split: the creator
profile split, `creator_profiles.ml_split`). See
[`docs/ml/prose-group-training.md`](../../../../docs/ml/prose-group-training.md).
