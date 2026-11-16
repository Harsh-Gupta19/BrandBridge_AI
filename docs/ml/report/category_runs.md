# Category classifier runs

Appended by `scripts/compare_category_models.py`. All methods score the same current creator vectors against the declared categories (20 classes, multi-label). kNN and centroid are leave-one-out; the logistic regressions are grouped 5-fold. The stored text contains the category words, so these numbers are a ceiling; the caption-only probe measurement (72.5 % P@1) is the number for new text.

| when (UTC) | method | creators | P@1 | Recall@3 |
|---|---|---:|---:|---:|
| 2026-11-15 22:34 | majority | 1648 | 0.260 |  |
| 2026-11-15 22:34 | knn | 1648 | 0.977 | 0.914 |
| 2026-11-15 22:34 | centroid | 1648 | 0.976 | 0.917 |
| 2026-11-15 22:34 | logreg_vectors | 1648 | 0.988 | 0.943 |
| 2026-11-15 22:34 | tfidf_logreg | 1648 | 0.981 | 0.956 |
