# Ranker ladder runs

Appended by `scripts/train_ladder.py`. Trained on train, evaluated on validation; candidates are discovery's top-75 per campaign restricted to pool creators; labels weak-v1 (> 0). `rubric_blind` drops the five features the rubric is built from.

| when (UTC) | split | feature set | rung | queries | P@5 | R@5 | NDCG@5 | hit@5 | MAP@75 | R@75 | AUC | model |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2026-11-15 22:12 | validation | full | E1-rules | 27 | 0.948 | 0.290 | 0.931 | 1.000 | 0.896 | 1.000 | 0.845 | rules-v1 |
| 2026-11-15 22:12 | validation | full | semantic-only | 27 | 0.785 | 0.222 | 0.710 | 0.963 | 0.751 | 1.000 | 0.766 |  |
| 2026-11-15 22:12 | validation | full | E2-logistic | 27 | 0.978 | 0.307 | 0.990 | 1.000 | 1.000 | 1.000 | 1.000 | logistic-full-20261115 |
| 2026-11-15 22:12 | validation | full | E3-forest | 27 | 0.978 | 0.307 | 0.874 | 1.000 | 1.000 | 1.000 | 1.000 | forest-full-20261115 |
| 2026-11-15 22:12 | validation | full | E4-xgboost | 27 | 0.978 | 0.307 | 0.865 | 1.000 | 1.000 | 1.000 | 1.000 | xgboost-full-20261115 |
| 2026-11-15 22:12 | validation | full | E5-reciprocal(E2) | 27 | 0.978 | 0.307 | 0.854 | 1.000 | 0.989 | 1.000 |  |  |
| 2026-11-15 22:13 | validation | full | E6-rerank(E2) | 27 | 0.926 | 0.267 | 0.795 | 1.000 | 0.945 | 1.000 |  |  |
| 2026-11-15 22:24 | validation | rubric_blind | E1-rules | 27 | 0.948 | 0.290 | 0.931 | 1.000 | 0.896 | 1.000 | 0.845 | rules-v1 |
| 2026-11-15 22:24 | validation | rubric_blind | semantic-only | 27 | 0.785 | 0.222 | 0.710 | 0.963 | 0.751 | 1.000 | 0.766 |  |
| 2026-11-15 22:24 | validation | rubric_blind | E2-logistic | 27 | 0.889 | 0.267 | 0.812 | 1.000 | 0.806 | 1.000 | 0.796 | logistic-rubric-20261115 |
| 2026-11-15 22:24 | validation | rubric_blind | E3-forest | 27 | 0.874 | 0.263 | 0.800 | 1.000 | 0.811 | 1.000 | 0.796 | forest-rubric-20261115 |
| 2026-11-15 22:24 | validation | rubric_blind | E4-xgboost | 27 | 0.867 | 0.255 | 0.805 | 1.000 | 0.828 | 1.000 | 0.815 | xgboost-rubric-20261115 |
| 2026-11-15 22:24 | validation | rubric_blind | E5-reciprocal(E2) | 27 | 0.778 | 0.230 | 0.676 | 1.000 | 0.742 | 1.000 |  |  |
| 2026-11-15 22:25 | validation | rubric_blind | E6-rerank(E2) | 27 | 0.689 | 0.194 | 0.615 | 1.000 | 0.697 | 1.000 |  |  |
| 2026-11-16 11:01 | test | rubric_blind | E1-rules | 46 | 0.870 | 0.323 | 0.899 | 1.000 | 0.813 | 1.000 | 0.878 | rules-v1 |
| 2026-11-16 11:01 | test | rubric_blind | semantic-only | 46 | 0.670 | 0.219 | 0.611 | 0.913 | 0.615 | 1.000 | 0.784 |  |
| 2026-11-16 11:01 | test | rubric_blind | E2-logistic | 46 | 0.735 | 0.250 | 0.682 | 0.957 | 0.669 | 1.000 | 0.802 | logistic-rubric-20261116 |
| 2026-11-16 11:01 | test | rubric_blind | E3-forest | 46 | 0.726 | 0.249 | 0.677 | 0.935 | 0.661 | 1.000 | 0.807 | forest-rubric-20261116 |
| 2026-11-16 11:01 | test | rubric_blind | E4-xgboost | 46 | 0.774 | 0.256 | 0.717 | 0.935 | 0.695 | 1.000 | 0.817 | xgboost-rubric-20261116 |
| 2026-11-16 11:01 | test | rubric_blind | E5-reciprocal(E4) | 46 | 0.674 | 0.218 | 0.644 | 0.913 | 0.589 | 1.000 |  |  |
| 2026-11-16 11:02 | test | rubric_blind | E6-rerank(E4) | 46 | 0.522 | 0.177 | 0.510 | 0.957 | 0.545 | 1.000 |  |  |
| 2026-11-16 11:11 | test | full | E1-rules | 46 | 0.870 | 0.323 | 0.899 | 1.000 | 0.813 | 1.000 | 0.878 | rules-v1 |
| 2026-11-16 11:11 | test | full | semantic-only | 46 | 0.670 | 0.219 | 0.611 | 0.913 | 0.615 | 1.000 | 0.784 |  |
| 2026-11-16 11:11 | test | full | E2-logistic | 46 | 0.952 | 0.386 | 0.999 | 1.000 | 1.000 | 1.000 | 1.000 | logistic-full-20261116 |
| 2026-11-16 11:11 | test | full | E3-forest | 46 | 0.952 | 0.386 | 0.906 | 1.000 | 1.000 | 1.000 | 1.000 | forest-full-20261116 |
| 2026-11-16 11:11 | test | full | E4-xgboost | 46 | 0.952 | 0.386 | 0.898 | 1.000 | 1.000 | 1.000 | 1.000 | xgboost-full-20261116 |
| 2026-11-16 11:11 | test | full | E5-reciprocal(E2) | 46 | 0.943 | 0.377 | 0.915 | 1.000 | 0.976 | 1.000 |  |  |
| 2026-11-16 11:11 | test | full | E6-rerank(E2) | 46 | 0.900 | 0.348 | 0.866 | 1.000 | 0.940 | 1.000 |  |  |
