# Final evaluation against the human pair labels (test campaigns, freeze v2)

Appended by `scripts/human_eval.py`. Each row ranks every labelled creator of a test campaign by one scorer and compares the order with the people's labels. `human` = adjudicated positives and team ratings; `human+rubric` adds the 507 unreviewed rubric negatives as hard negatives. Learners were trained on `train`, never on these labels.
The first run of 16 Nov is not shown: 34 of the 50 labelled campaigns had no stored vector then (they are not published), so text similarity was zero for 411 of 596 pairs. The campaign vectors were built and the run repeated; these are the rows.

| when (UTC) | labels | scorer | campaigns | pairs | P@5 | R@5 | NDCG@5 | hit@5 | MAP | AUC | model |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2026-11-16 11:29 | human | random | 33 | 596 | 0.327 | 0.461 | 0.433 | 0.818 | 0.474 |  |  |
| 2026-11-16 11:29 | human | category-overlap | 33 | 596 | 0.418 | 0.602 | 0.561 | 0.909 | 0.582 | 0.703 |  |
| 2026-11-16 11:29 | human | semantic-only | 33 | 596 | 0.364 | 0.497 | 0.452 | 0.848 | 0.494 | 0.654 |  |
| 2026-11-16 11:29 | human | E1-rules | 33 | 596 | 0.424 | 0.576 | 0.582 | 0.879 | 0.615 | 0.762 | rules-v1 |
| 2026-11-16 11:29 | human | E2-logistic-rubric_blind | 33 | 596 | 0.376 | 0.510 | 0.464 | 0.909 | 0.497 | 0.679 | logistic-rubric-20261116 |
| 2026-11-16 11:29 | human | E2-logistic-full | 33 | 596 | 0.412 | 0.568 | 0.534 | 0.879 | 0.564 | 0.708 | logistic-full-20261116 |
| 2026-11-16 11:29 | human | E4-xgboost-rubric_blind | 33 | 596 | 0.370 | 0.492 | 0.466 | 0.848 | 0.510 | 0.637 | xgboost-rubric-20261116 |
| 2026-11-16 11:29 | human | E4-xgboost-full | 33 | 596 | 0.418 | 0.558 | 0.535 | 0.909 | 0.558 | 0.694 | xgboost-full-20261116 |
| 2026-11-16 11:29 | human | E5-reciprocal(E4 blind) | 33 | 596 | 0.394 | 0.515 | 0.498 | 0.818 | 0.540 |  |  |
| 2026-11-16 11:29 | human | E6-rerank(E4 blind) | 33 | 596 | 0.309 | 0.432 | 0.410 | 0.818 | 0.465 |  |  |
| 2026-11-16 11:34 | human+rubric | random | 33 | 596 | 0.327 | 0.461 | 0.433 | 0.818 | 0.474 |  |  |
| 2026-11-16 11:34 | human+rubric | category-overlap | 33 | 596 | 0.418 | 0.602 | 0.561 | 0.909 | 0.582 | 0.703 |  |
| 2026-11-16 11:34 | human+rubric | semantic-only | 33 | 596 | 0.364 | 0.497 | 0.452 | 0.848 | 0.494 | 0.654 |  |
| 2026-11-16 11:34 | human+rubric | E1-rules | 33 | 596 | 0.424 | 0.576 | 0.582 | 0.879 | 0.615 | 0.762 | rules-v1 |
| 2026-11-16 11:34 | human+rubric | E2-logistic-rubric_blind | 33 | 596 | 0.376 | 0.510 | 0.464 | 0.909 | 0.497 | 0.679 | logistic-rubric-20261116 |
| 2026-11-16 11:34 | human+rubric | E2-logistic-full | 33 | 596 | 0.412 | 0.568 | 0.534 | 0.879 | 0.564 | 0.708 | logistic-full-20261116 |
| 2026-11-16 11:34 | human+rubric | E4-xgboost-rubric_blind | 33 | 596 | 0.358 | 0.480 | 0.459 | 0.848 | 0.507 | 0.636 | xgboost-rubric-20261116 |
| 2026-11-16 11:34 | human+rubric | E4-xgboost-full | 33 | 596 | 0.418 | 0.558 | 0.535 | 0.909 | 0.558 | 0.694 | xgboost-full-20261116 |
| 2026-11-16 11:34 | human+rubric | E5-reciprocal(E2 blind) | 33 | 596 | 0.400 | 0.521 | 0.499 | 0.818 | 0.535 |  |  |
| 2026-11-16 11:34 | human+rubric | E6-rerank(E2 blind) | 33 | 596 | 0.303 | 0.426 | 0.402 | 0.818 | 0.457 |  |  |
