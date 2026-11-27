# Decision rules for tags and formats (validation, D141)

Stored validation scores, 2-fold creator cross-fitting (each half uses the rule fitted on the other half); macro-F1 over measurable labels with the Phase 3 metrics (format keeps its 2-label cap). Δ = rule − per-label thresholds, paired creator bootstrap (p from 1,000 resamples). Threshold stability: |threshold fitted on half 0 − fitted on half 1| per measurable label.

## subject_tags

| System | Rule | Macro-F1 [95% CI] | Micro-F1 | Δ vs per-label | Fitted | Threshold stability (median / p90 / share > 0.05; median threshold) |
|---|---|---|---|---|---|---|
| C2 | per_label | 0.720 [0.697, 0.734] | 0.722 | — | — | 0.112 / 0.577 / 62%; 0.881 |
| C2 | shrunk **winner** | 0.764 [0.737, 0.776] | 0.800 | +0.044 [+0.030, +0.052] * | kappa=30, thr_global=0.981 | 0.071 / 0.283 / 57%; 0.916 |
| C2 | platt | 0.665 [0.632, 0.680] | 0.742 | -0.056 [-0.081, -0.038] * | thr_global=0.769 | — |
| C2 | top_k | 0.742 [0.714, 0.750] | 0.771 | +0.021 [+0.004, +0.030] * | k=2, m=0.585 | — |
| A | per_label | 0.681 [0.658, 0.698] | 0.677 | — | — | 0.122 / 0.498 / 68%; 0.134 |
| A | shrunk | 0.713 [0.686, 0.728] | 0.748 | +0.031 [+0.016, +0.045] * | kappa=100, thr_global=0.0626 | 0.176 / 0.398 / 84%; 0.168 |
| A | platt | 0.655 [0.625, 0.674] | 0.717 | -0.026 [-0.050, -0.007] * | thr_global=0.677 | — |
| A | top_k **winner** | 0.719 [0.694, 0.731] | 0.746 | +0.038 [+0.021, +0.051] * | k=2, m=0.0626 | — |
| B | per_label | 0.652 [0.626, 0.668] | 0.645 | — | — | 0.098 / 0.333 / 71%; 0.721 |
| B | shrunk **winner** | 0.679 [0.649, 0.693] | 0.701 | +0.027 [+0.014, +0.034] * | kappa=30, thr_global=0.618 | 0.095 / 0.221 / 71%; 0.723 |
| B | platt | 0.595 [0.568, 0.610] | 0.658 | -0.057 [-0.076, -0.039] * | thr_global=0.584 | — |
| B | top_k | 0.671 [0.644, 0.684] | 0.698 | +0.019 [+0.004, +0.031] * | k=2, m=0.618 | — |

Thresholds applied and where the predictions come from (subject_tags):

| System | Rule | Per-label thresholds min / median / max (share < 0.3; > 0.95) | Predictions | From threshold < 0.3 (count, share, precision) | From threshold > 0.95 (count, share, precision) |
|---|---|---|---|---|---|
| C2 | per_label | 0.019 / 0.881 / 0.999 (9%; 27%) | 13,117 | 3,275, 25.0%, 0.37 | 2,366, 18.0%, 0.90 |
| C2 | shrunk | 0.190 / 0.916 / 0.995 (1%; 32%) | 10,394 | 92, 0.9%, 0.77 | 2,721, 26.2%, 0.90 |
| C2 | platt | 0.503 / 0.980 / 1.000 (0%; 84%) | 7,462 | 0, 0.0%, 0.00 | 5,877, 78.8%, 0.91 |
| C2 | top_k | per post (top-k) | 12,233 | 0, 0.0%, 0.00 | 3,090, 25.3%, 0.76 |
| A | per_label | 0.006 / 0.134 / 0.965 (76%; 2%) | 13,471 | 11,512, 85.5%, 0.56 | 164, 1.2%, 1.00 |
| A | shrunk | 0.046 / 0.168 / 0.909 (79%; 0%) | 10,687 | 8,780, 82.2%, 0.72 | 0, 0.0%, 0.00 |
| A | platt | 0.016 / 0.488 / 0.983 (18%; 2%) | 7,651 | 2,006, 26.2%, 0.77 | 56, 0.7%, 0.80 |
| A | top_k | per post (top-k) | 11,986 | 8,336, 69.5%, 0.68 | 226, 1.9%, 0.92 |
| B | per_label | 0.037 / 0.721 / 0.984 (9%; 3%) | 14,194 | 3,300, 23.2%, 0.30 | 167, 1.2%, 0.98 |
| B | shrunk | 0.248 / 0.723 / 0.975 (1%; 1%) | 11,926 | 192, 1.6%, 0.71 | 90, 0.8%, 0.96 |
| B | platt | 0.186 / 0.897 / 0.998 (1%; 17%) | 7,226 | 26, 0.4%, 0.88 | 412, 5.7%, 0.85 |
| B | top_k | per post (top-k) | 12,161 | 0, 0.0%, 0.00 | 816, 6.7%, 0.82 |

## editorial_format

| System | Rule | Macro-F1 [95% CI] | Micro-F1 | Δ vs per-label | Fitted | Threshold stability (median / p90 / share > 0.05; median threshold) |
|---|---|---|---|---|---|---|
| C2 | per_label | 0.785 [0.755, 0.807] | 0.858 | — | — | 0.069 / 0.493 / 60%; 0.896 |
| C2 | shrunk | 0.793 [0.763, 0.814] | 0.860 | +0.009 [-0.001, +0.017] | kappa=30, thr_global=0.885 | 0.062 / 0.281 / 60%; 0.896 |
| C2 | platt | 0.794 [0.763, 0.814] | 0.864 | +0.010 [-0.007, +0.021] | thr_global=0.363 | — |
| C2 | top_k **winner** | 0.800 [0.770, 0.821] | 0.865 | +0.015 [+0.003, +0.026] * | k=2, m=0.885 | — |
| A | per_label | 0.755 [0.717, 0.780] | 0.832 | — | — | 0.145 / 0.301 / 80%; 0.410 |
| A | shrunk | 0.767 [0.724, 0.793] | 0.836 | +0.012 [+0.001, +0.019] * | kappa=30, thr_global=0.401 | 0.118 / 0.241 / 73%; 0.408 |
| A | platt | 0.768 [0.722, 0.796] | 0.836 | +0.013 [-0.002, +0.023] | thr_global=0.295 | — |
| A | top_k **winner** | 0.775 [0.728, 0.801] | 0.838 | +0.020 [+0.004, +0.028] * | k=2, m=0.401 | — |
| B | per_label | 0.762 [0.727, 0.782] | 0.829 | — | — | 0.110 / 0.282 / 60%; 0.571 |
| B | shrunk **winner** | 0.771 [0.735, 0.791] | 0.832 | +0.009 [+0.001, +0.013] * | kappa=30, thr_global=0.613 | 0.067 / 0.202 / 53%; 0.577 |
| B | platt | 0.754 [0.716, 0.777] | 0.830 | -0.008 [-0.025, +0.003] | thr_global=0.378 | — |
| B | top_k | 0.766 [0.733, 0.785] | 0.823 | +0.004 [-0.009, +0.019] | k=2, m=0.469 | — |

Thresholds applied and where the predictions come from (editorial_format):

| System | Rule | Per-label thresholds min / median / max (share < 0.3; > 0.95) | Predictions | From threshold < 0.3 (count, share, precision) | From threshold > 0.95 (count, share, precision) |
|---|---|---|---|---|---|
| C2 | per_label | 0.127 / 0.896 / 0.997 (7%; 23%) | 10,685 | 239, 2.2%, 0.65 | 881, 8.2%, 0.89 |
| C2 | shrunk | 0.337 / 0.896 / 0.969 (0%; 13%) | 10,682 | 0, 0.0%, 0.00 | 409, 3.8%, 0.91 |
| C2 | platt | 0.628 / 0.916 / 0.983 (0%; 23%) | 10,678 | 0, 0.0%, 0.00 | 791, 7.4%, 0.90 |
| C2 | top_k | per post (top-k) | 10,695 | 0, 0.0%, 0.00 | 868, 8.1%, 0.82 |
| A | per_label | 0.045 / 0.410 / 0.907 (30%; 0%) | 10,458 | 1,124, 10.7%, 0.63 | 0, 0.0%, 0.00 |
| A | shrunk | 0.158 / 0.408 / 0.791 (23%; 0%) | 10,336 | 864, 8.4%, 0.70 | 0, 0.0%, 0.00 |
| A | platt | 0.174 / 0.392 / 0.579 (13%; 0%) | 10,733 | 464, 4.3%, 0.64 | 0, 0.0%, 0.00 |
| A | top_k | per post (top-k) | 10,706 | 0, 0.0%, 0.00 | 654, 6.1%, 0.96 |
| B | per_label | 0.067 / 0.571 / 0.921 (13%; 0%) | 10,575 | 561, 5.3%, 0.74 | 0, 0.0%, 0.00 |
| B | shrunk | 0.219 / 0.577 / 0.894 (7%; 0%) | 10,514 | 201, 1.9%, 0.92 | 0, 0.0%, 0.00 |
| B | platt | 0.400 / 0.633 / 0.965 (0%; 3%) | 10,627 | 0, 0.0%, 0.00 | 12, 0.1%, 0.92 |
| B | top_k | per post (top-k) | 11,243 | 0, 0.0%, 0.00 | 552, 4.9%, 0.95 |
