# Phase 4 — model C1 vs A (validation)

16 finished C1 trials (T4, D107). Comparison and selection use C1's **single best configuration** — one multi-task model, the trial with the best validation mean primary over heads (D129): **r16 lr 0.0004 wn 0.1 bce uncertainty** (mean primary 0.7495). It is compared with the best Phase 3 A trial per dimension on the same posts, each with its own stored (cross-fitted) thresholds; Δ = C − A, paired creator bootstrap (1,000; \* = interval excludes 0). The last column is the best trial for that head alone: an upper bound only (a different model per head; picked among the trials on validation).

| Dimension | Metric | C (single best config) | A | Δ pooled | Δ Instagram | Δ YouTube | Per-head max (upper bound) |
|---|---|---|---|---|---|---|---|
| category | macro_f1 | 0.880 [0.846, 0.903] | 0.887 [0.853, 0.906] | -0.007 [-0.022, +0.010] | -0.004 [-0.039, +0.018] | -0.009 [-0.028, +0.015] | 0.881 (r16 lr 0.0004 wn 1 bce) |
| subcategory | macro_f1 | 0.650 [0.622, 0.666] | 0.627 [0.598, 0.645] | +0.023 [+0.001, +0.045] * | -0.007 [-0.022, +0.019] | +0.035 [+0.008, +0.063] * | 0.657 (r16 lr 0.0004 wn 0.3 bce) |
| subject_tags | macro_f1 | 0.609 [0.582, 0.625] | 0.681 [0.658, 0.698] | -0.072 [-0.093, -0.058] * | -0.092 [-0.130, -0.072] * | -0.061 [-0.088, -0.043] * | 0.609 (r16 lr 0.0004 wn 0.1 bce uncertainty) |
| editorial_format | micro_f1 | 0.860 [0.843, 0.875] | 0.832 [0.813, 0.852] | +0.028 [+0.016, +0.041] * | +0.008 [+0.002, +0.014] * | +0.051 [+0.029, +0.075] * | 0.860 (r16 lr 0.0004 wn 0.1 bce uncertainty) |
| intent | macro_f1 | 0.786 [0.766, 0.803] | 0.757 [0.735, 0.778] | +0.029 [+0.012, +0.046] * | +0.016 [+0.001, +0.032] * | +0.063 [+0.036, +0.089] * | 0.790 (r16 lr 0.0004 wn 0.1 asymmetric) |
| commercial_intent | macro_f1 | 0.712 [0.663, 0.763] | 0.748 [0.683, 0.805] | -0.036 [-0.079, +0.005] | +0.027 [-0.054, +0.096] | -0.074 [-0.149, -0.010] * | 0.734 (r8 lr 0.0004 wn 0.1 bce) |

## Holdout curves (10% creator holdout of train, mean primary over heads)

| Config | Epoch 1 | 2 | 3 | 4 | 5 | Best epoch | s / epoch | Validation mean |
|---|---|---|---|---|---|---|---|---|
| r16 lr 0.0004 wn 0.1 bce uncertainty | 0.681 | 0.710 | 0.730 | 0.736 | 0.739 | 5 | 264.0 | 0.7495 |
| r16 lr 0.0004 wn 0.1 asymmetric | 0.686 | 0.710 | 0.724 | 0.731 | 0.733 | 5 | 265.4 | 0.7447 |
| r16 lr 0.0004 wn 0.1 focal | 0.683 | 0.708 | 0.723 | 0.727 | 0.730 | 5 | 285.8 | 0.7401 |
| r16 lr 0.0004 wn 0.1 bce | 0.677 | 0.703 | 0.718 | 0.727 | 0.729 | 5 | 286.1 | 0.7386 |
| r8 lr 0.0004 wn 0.1 bce | 0.666 | 0.696 | 0.712 | 0.718 | 0.719 | 5 | 288.2 | 0.7364 |
| r16 lr 0.0004 wn 0.3 bce | 0.675 | 0.703 | 0.714 | 0.724 | 0.728 | 5 | 285.8 | 0.7362 |
| r8 lr 0.0004 wn 0.3 bce | 0.659 | 0.694 | 0.707 | 0.715 | 0.717 | 5 | 287.3 | 0.7348 |
| r16 lr 0.0002 wn 0.1 bce | 0.665 | 0.696 | 0.709 | 0.718 | 0.721 | 5 | 288.6 | 0.7316 |
| r16 lr 0.0002 wn 0.3 bce | 0.659 | 0.694 | 0.708 | 0.715 | 0.719 | 5 | 288.2 | 0.7313 |
| r16 lr 0.0004 wn 1 bce | 0.660 | 0.695 | 0.711 | 0.718 | 0.720 | 5 | 262.8 | 0.7294 |
| r8 lr 0.0002 wn 0.3 bce | 0.649 | 0.682 | 0.698 | 0.706 | 0.709 | 5 | 289.1 | 0.7276 |
| r8 lr 0.0002 wn 0.1 bce | 0.655 | 0.685 | 0.701 | 0.710 | 0.711 | 5 | 289.6 | 0.7275 |
| r16 lr 0.0001 wn 0.1 bce | 0.653 | 0.683 | 0.696 | 0.707 | 0.711 | 5 | 288.1 | 0.7225 |
| r16 lr 0.0001 wn 0.3 bce | 0.648 | 0.681 | 0.695 | 0.706 | 0.709 | 5 | 287.3 | 0.7222 |
| r8 lr 0.0001 wn 0.3 bce | 0.639 | 0.673 | 0.686 | 0.694 | 0.697 | 5 | 291.3 | 0.7152 |
| r8 lr 0.0001 wn 0.1 bce | 0.644 | 0.676 | 0.688 | 0.696 | 0.699 | 5 | 290.7 | 0.7149 |
