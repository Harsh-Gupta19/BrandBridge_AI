# Retrieval runs

Appended by `scripts/run_experiment.py` and `scripts/compare_encoders.py`; one row per run. Labels: rubric `weak-v1` (structured requirements only). Candidates: the 1,475 pool creators. `skipped` = campaigns with no relevant creator under the rubric.

| when (UTC) | split  variant | queries | P@5 | R@5 | NDCG@5 | hit@5 | MAP@75 | R@75 |
|---|---:|---:|---:|---:|---:|---:|---:| skipped | model |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2026-11-15 20:48 | train | semantic | 143 | 0.800 | 0.016 | 0.612 | 0.979 | 0.196 | 0.229  | 0 | multilingual-e5-small/camp-r1 |
| 2026-11-15 20:48 | train | category | 143 | 0.989 | 0.020 | 0.992 | 1.000 | 0.300 | 0.303  | 0 |  |
| 2026-11-15 20:48 | train | random | 143 | 0.210 | 0.003 | 0.123 | 0.636 | 0.013 | 0.051  | 0 |  |
| 2026-11-15 20:48 | validation | semantic | 27 | 0.719 | 0.011 | 0.472 | 0.963 | 0.135 | 0.174  | 0 | multilingual-e5-small/camp-r1 |
| 2026-11-15 20:48 | validation | category | 27 | 1.000 | 0.018 | 1.000 | 1.000 | 0.267 | 0.268  | 0 |  |
| 2026-11-15 20:48 | validation | random | 27 | 0.207 | 0.003 | 0.136 | 0.630 | 0.015 | 0.051  | 0 |  |
| 2026-11-15 21:19 | validation | semantic/multilingual-e5-small | 27 | 0.719 | 0.011 | 0.472 | 0.963 | 0.135 | 0.174  | 0 | multilingual-e5-small/cmp |
| 2026-11-15 23:01 | validation | semantic/multilingual-e5-base | 27 | 0.822 | 0.013 | 0.557 | 1.000 | 0.145 | 0.181  | 0 | multilingual-e5-base/cmp |
| 2026-11-16 10:40 | test | semantic | 46 | 0.739 | 0.016 | 0.576 | 0.957 | 0.160 | 0.207  | 0 | multilingual-e5-small/camp-r1 |
| 2026-11-16 10:40 | test | category | 46 | 0.991 | 0.023 | 0.995 | 1.000 | 0.341 | 0.345  | 0 |  |
| 2026-11-16 10:40 | test | random | 46 | 0.183 | 0.003 | 0.113 | 0.630 | 0.011 | 0.049  | 0 |  |
| 2026-11-16 20:36 | validation | semantic/multilingual-e5-small | 27 | 0.719 | 0.011 | 0.472 | 0.963 | 0.135 | 0.174  | 0 | e5-small/cmp |
| 2026-11-16 21:28 | validation | semantic/e5-small-ft-v1 | 27 | 0.956 | 0.017 | 0.872 | 1.000 | 0.235 | 0.249  | 0 | e5-small-ft-v1/cmp |
