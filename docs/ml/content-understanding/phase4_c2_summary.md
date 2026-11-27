# Phase 4 — model C2 vs A (validation)

9 finished C2 trials (T4, D107; C2 up to 10 epochs, D127). Comparison and selection use C2's **single best configuration** — one multi-task model, the trial with the best validation mean primary over heads (D129): **C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep** (mean primary 0.7682). It is compared with the best Phase 3 A trial per dimension on the same posts, each with its own stored (cross-fitted) thresholds; Δ = C − A, paired creator bootstrap (1,000; \* = interval excludes 0). The last column is the best trial for that head alone: an upper bound only (a different model per head; picked among the trials on validation).

| Dimension | Metric | C (single best config) | A | Δ pooled | Δ Instagram | Δ YouTube | Per-head max (upper bound) |
|---|---|---|---|---|---|---|---|
| category | macro_f1 | 0.888 [0.854, 0.911] | 0.887 [0.853, 0.906] | +0.001 [-0.014, +0.018] | -0.004 [-0.031, +0.018] | -0.000 [-0.020, +0.027] | 0.888 (C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep) |
| subcategory | macro_f1 | 0.668 [0.638, 0.685] | 0.627 [0.598, 0.645] | +0.041 [+0.019, +0.058] * | +0.007 [-0.014, +0.030] | +0.052 [+0.026, +0.075] * | 0.670 (C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce 10 ep) |
| subject_tags | macro_f1 | 0.691 [0.666, 0.706] | 0.681 [0.658, 0.698] | +0.010 [-0.008, +0.022] | +0.017 [-0.020, +0.045] | +0.021 [-0.004, +0.038] | 0.691 (C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep) |
| editorial_format | micro_f1 | 0.857 [0.840, 0.873] | 0.832 [0.813, 0.852] | +0.025 [+0.013, +0.038] * | +0.009 [+0.004, +0.014] * | +0.045 [+0.022, +0.070] * | 0.857 (C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep) |
| intent | macro_f1 | 0.776 [0.756, 0.793] | 0.757 [0.735, 0.778] | +0.018 [+0.002, +0.036] * | +0.021 [+0.006, +0.035] * | +0.045 [+0.019, +0.071] * | 0.787 (C2 enc lr 4e-05 head lr 0.0005 wn 0.1 bce 10 ep) |
| commercial_intent | macro_f1 | 0.729 [0.677, 0.779] | 0.748 [0.683, 0.805] | -0.019 [-0.052, +0.014] | +0.013 [-0.071, +0.085] | -0.068 [-0.136, -0.015] * | 0.732 (C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce 10 ep) |

## C2 vs C1 (single best configurations)

C2: C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep (0.7682) − C1: r16 lr 0.0004 wn 0.1 bce uncertainty (0.7495); paired creator bootstrap on the same posts.

| Dimension | Δ pooled | Δ Instagram | Δ YouTube |
|---|---|---|---|
| category | +0.008 [-0.000, +0.018] | +0.000 [-0.013, +0.024] | +0.009 [+0.001, +0.019] * |
| subcategory | +0.018 [+0.003, +0.028] * | +0.014 [-0.008, +0.027] | +0.016 [+0.001, +0.028] * |
| subject_tags | +0.082 [+0.070, +0.095] * | +0.109 [+0.089, +0.142] * | +0.083 [+0.064, +0.100] * |
| editorial_format | -0.003 [-0.009, +0.003] | +0.001 [-0.003, +0.006] | -0.005 [-0.017, +0.005] |
| intent | -0.010 [-0.018, -0.002] * | +0.005 [-0.004, +0.013] | -0.018 [-0.030, -0.006] * |
| commercial_intent | +0.017 [-0.004, +0.037] | -0.013 [-0.067, +0.038] | +0.006 [-0.035, +0.039] |

## Holdout curves (10% creator holdout of train, mean primary over heads)

| Config | Epoch 1 | 2 | 3 | 4 | 5 | Best epoch | s / epoch | Validation mean |
|---|---|---|---|---|---|---|---|---|
| C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep | 0.668 | 0.703 | 0.721 | 0.732 | 0.738 | 7 | 166.8 | 0.7682 |
| C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce 10 ep | 0.672 | 0.700 | 0.716 | 0.728 | 0.732 | 7 | 166.0 | 0.7589 |
| C2 enc lr 2e-05 head lr 0.001 wn 0.1 bce 10 ep | 0.661 | 0.693 | 0.706 | 0.718 | 0.724 | 10 | 183.9 | 0.7545 |
| C2 enc lr 4e-05 head lr 0.0005 wn 0.1 bce 10 ep | 0.649 | 0.688 | 0.705 | 0.716 | 0.723 | 10 | 176.7 | 0.7514 |
| C2 enc lr 1e-05 head lr 0.001 wn 0.1 bce 10 ep | 0.649 | 0.682 | 0.701 | 0.712 | 0.719 | 10 | 187.5 | 0.7480 |
| C2 enc lr 2e-05 head lr 0.0005 wn 0.1 bce 10 ep | 0.631 | 0.679 | 0.692 | 0.703 | 0.712 | 10 | 182.1 | 0.7441 |
| C2 enc lr 1e-05 head lr 0.0005 wn 0.1 bce 10 ep | 0.612 | 0.665 | 0.683 | 0.696 | 0.704 | 9 | 223.4 | 0.7331 |
| C2 enc lr 1e-05 head lr 0.0005 wn 0.1 bce | 0.626 | 0.665 | 0.678 | 0.685 | 0.688 | 5 | 172.8 | 0.7067 |
| C2 enc lr 1e-05 head lr 0.0005 wn 0.3 bce | 0.615 | 0.661 | 0.676 | 0.684 | 0.686 | 5 | 232.9 | 0.7057 |
