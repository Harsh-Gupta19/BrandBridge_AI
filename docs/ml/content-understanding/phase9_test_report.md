# Phase 9: one-time test results

Research only (see [PLAN.md](PLAN.md)). Aggregates only: no captions, ids or handles. Selection record v1 (SHA-256 `4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487`, D172) stands: **no re-selection after the test** (protocol §8). Every number below is a test result measured once.

## Run

- Colab test run at `747064b`: started 2026-11-27T23:06:13+00:00, finished 2026-11-28T01:05:46+00:00; one run, no resume, no rerun. Metrics file SHA-256 `626646decf0709973bcde6f4bd697406df039804066e9d9b9728c6b0e6c10cd2`.
- Checks before scoring: preprocess identical on 300 validation posts; hashtag prior max diff 0.0; test embeddings vs stored vectors min cosine 0.99996.
- Test: 7,060 posts, 234 creators, 258 real (public) Instagram posts. Paired creator bootstrap, 2,000 resamples; † = 95% CI excludes 0.
- Production today (Output01/02/03 unchanged) scored locally after the Colab run, locked to the same record (completed rows: Output01 7,059, Output02 7,059, Output03 7,013). Its first attempt stopped on a script bug before writing anything; fixed in `07932ae` (D173) and rerun.

## Headline

The chosen systems are **significantly better than production today on 6 of 7 dimensions**, even though production's models may have seen some test posts in training (possible overlap, which can only flatter production). The exception is category, where the chosen system (A) is significantly behind production.

| Dimension | Metric | Chosen | Validation | Test [95% CI] | Production today* | Chosen − production [95% CI] |
|---|---|---|---|---|---|---|
| category | macro_f1 | A | 0.887 | **0.815** [0.769, 0.838] | 0.840 | -0.026† [-0.048, -0.001] |
| subcategory | macro_f1 | C1 | 0.658 | **0.636** [0.601, 0.656] | 0.596 | +0.040† [+0.024, +0.069] |
| subject_tags | macro_f1 | C1 | 0.740 | **0.677** [0.644, 0.697] | 0.429 | +0.247† [+0.226, +0.271] |
| editorial_format | micro_f1 | C1 | 0.863 | **0.812** [0.786, 0.834] | 0.629 | +0.183† [+0.163, +0.204] |
| intent | macro_f1 | C1 | 0.791 | **0.746** [0.715, 0.772] | 0.703 | +0.043† [+0.023, +0.064] |
| commercial_intent | macro_f1 | A | 0.743 | **0.696** [0.645, 0.751] | 0.624 | +0.073† [+0.033, +0.125] |
| language | macro_f1 | A char n-gram (Phase 5) | 0.741 | **0.735** [0.688, 0.776] | 0.703 | +0.032† [+0.012, +0.052] |

\*Production today: possible overlap with its training data; a reference, never a candidate.

**Label-noise note (D147).** Single coder who saw a model's suggestion; about half of the sampled validation errors on the weak heads were coded as label problems. Test labels carry the same noise, so small differences should be read with care.

**Real-Instagram caveat.** Only 258 real Instagram test posts from 17 creators; their intervals are wide and category is 0.43–0.46 for every system, production included. Most Instagram test posts are synthetic.

## Per platform and real Instagram

| Dimension | Chosen: Instagram | YouTube | Platform mean | Real Instagram (posts / creators) | Production: Instagram | YouTube | Real Instagram |
|---|---|---|---|---|---|---|---|
| category | 0.852 | 0.778 | 0.815 | 0.425 [0.367, 0.654] (253 / 17) | 0.859 | 0.813 | 0.431 |
| subcategory | 0.751 | 0.547 | 0.649 | 0.448 [0.342, 0.558] (242 / 17) | 0.676 | 0.510 | 0.391 |
| subject_tags | 0.784 | 0.544 | 0.664 | 0.399 [0.332, 0.545] (111 / 16) | 0.433 | 0.404 | 0.331 |
| editorial_format | 0.929 | 0.730 | 0.829 | 0.790 [0.693, 0.863] (128 / 16) | 0.717 | 0.557 | 0.551 |
| intent | 0.863 | 0.665 | 0.764 | 0.701 [0.542, 0.767] (200 / 17) | 0.759 | 0.645 | 0.636 |
| commercial_intent | 0.802 | 0.612 | 0.707 | 0.669 [0.512, 0.793] (246 / 17) | 0.534 | 0.509 | 0.609 |
| language | 0.843 | 0.684 | 0.763 | 0.722 [0.330, 0.891] (258 / 17) | 0.670 | 0.699 | 0.703 |

## Every system on test

B0 and Z are references fixed before the test (`phase9_test_references_v1.json`).

**category** (chosen: A, 6,898 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.815 [0.769, 0.838] | 0.852 | 0.778 | — |
| B | 0.813 [0.776, 0.833] | 0.807 | 0.790 | +0.001 [-0.030, +0.028] |
| B+ | 0.814 [0.774, 0.837] | 0.863 | 0.781 | +0.000 [-0.018, +0.015] |
| C1 | 0.839 [0.797, 0.860] | 0.877 | 0.809 | -0.024† [-0.045, -0.006] |
| B0 (prior) | 0.068 [0.060, 0.073] | 0.070 | 0.064 | reference |
| Z (name_definition_cues) | 0.659 [0.611, 0.686] | 0.662 | 0.634 | reference |

**subcategory** (chosen: C1, 6,800 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.589 [0.543, 0.605] | 0.718 | 0.469 | +0.047† [+0.030, +0.078] |
| B | 0.589 [0.553, 0.608] | 0.680 | 0.496 | +0.047† [+0.031, +0.069] |
| B+ | 0.573 [0.532, 0.596] | 0.706 | 0.458 | +0.063† [+0.043, +0.088] |
| C1 | 0.636 [0.601, 0.656] | 0.751 | 0.547 | — |
| B0 (prior) | 0.014 [0.012, 0.017] | 0.012 | 0.015 | reference |
| Z (name_definition_cues) | 0.311 [0.288, 0.326] | 0.283 | 0.307 | reference |

**subject_tags** (chosen: C1, 3,969 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.674 [0.639, 0.693] | 0.754 | 0.560 | +0.003 [-0.015, +0.024] |
| B | 0.658 [0.627, 0.677] | 0.731 | 0.542 | +0.018† [+0.001, +0.037] |
| B+ | 0.637 [0.603, 0.660] | 0.750 | 0.493 | +0.040† [+0.020, +0.060] |
| C1 | 0.677 [0.644, 0.697] | 0.784 | 0.544 | — |
| B0 (most_frequent) | 0.002 [0.001, 0.004] | 0.001 | 0.003 | reference |
| Z (name_definition_cues) | 0.334 [0.300, 0.353] | 0.343 | 0.293 | reference |

**editorial_format** (chosen: C1, 4,188 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.780 [0.751, 0.806] | 0.904 | 0.689 | +0.032† [+0.020, +0.044] |
| B | 0.786 [0.761, 0.809] | 0.901 | 0.702 | +0.026† [+0.015, +0.037] |
| B+ | 0.774 [0.747, 0.798] | 0.906 | 0.679 | +0.038† [+0.026, +0.051] |
| C1 | 0.812 [0.786, 0.834] | 0.929 | 0.730 | — |
| B0 (most_frequent) | 0.217 [0.167, 0.272] | 0.114 | 0.289 | reference |
| Z (name_definition_cues) | 0.396 [0.367, 0.423] | 0.387 | 0.402 | reference |

**intent** (chosen: C1, 6,163 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.721 [0.686, 0.751] | 0.822 | 0.625 | +0.025† [+0.002, +0.050] |
| B | 0.725 [0.691, 0.754] | 0.848 | 0.626 | +0.021† [+0.004, +0.037] |
| B+ | 0.728 [0.693, 0.756] | 0.854 | 0.616 | +0.017 [-0.001, +0.038] |
| C1 | 0.746 [0.715, 0.772] | 0.863 | 0.665 | — |
| B0 (prior) | 0.170 [0.160, 0.178] | 0.153 | 0.174 | reference |
| Z (name_definition) | 0.261 [0.227, 0.293] | 0.226 | 0.266 | reference |

**commercial_intent** (chosen: A, 6,972 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.696 [0.645, 0.751] | 0.802 | 0.612 | — |
| B | 0.669 [0.620, 0.711] | 0.696 | 0.536 | +0.028 [-0.004, +0.076] |
| B+ | 0.710 [0.662, 0.761] | 0.724 | 0.665 | -0.014 [-0.042, +0.015] |
| C1 | 0.742 [0.688, 0.793] | 0.807 | 0.597 | -0.046† [-0.080, -0.014] |
| B0 (prior) | 0.253 [0.242, 0.263] | 0.240 | 0.251 | reference |
| Z (name_definition) | 0.257 [0.231, 0.280] | 0.270 | 0.233 | reference |

**language** (chosen: A char n-gram (Phase 5), 7,060 posts)

| System | Test pooled [95% CI] | Instagram | YouTube | Chosen − system [95% CI] |
|---|---|---|---|---|
| A | 0.723 [0.676, 0.765] | 0.843 | 0.668 | +0.012† [+0.003, +0.020] |
| B | 0.669 [0.615, 0.715] | 0.847 | 0.609 | +0.066† [+0.043, +0.090] |
| B+ | 0.696 [0.643, 0.742] | 0.902 | 0.640 | +0.039† [+0.014, +0.065] |
| A char n-gram (Phase 5) | 0.735 [0.688, 0.776] | 0.843 | 0.684 | — |
| B0 (prior) | 0.196 [0.186, 0.205] | 0.233 | 0.192 | reference |
| Z (name) | 0.174 [0.152, 0.198] | 0.133 | 0.198 | reference |

## C1 seeds

Seed 13 is the deployed bundle; seeds 14 and 15 use their own validation-fitted tag / format rules.

| Dimension | Seed 13 (deployed) | Seed 14 | Seed 15 | Mean ± SD |
|---|---|---|---|---|
| category | 0.839 | 0.833 | 0.830 | 0.834 ± 0.004 |
| subcategory | 0.636 | 0.625 | 0.621 | 0.627 ± 0.007 |
| subject_tags | 0.677 | 0.654 | 0.683 | 0.671 ± 0.015 |
| editorial_format | 0.812 | 0.811 | 0.811 | 0.811 ± 0.000 |
| intent | 0.746 | 0.750 | 0.743 | 0.746 ± 0.004 |
| commercial_intent | 0.742 | 0.742 | 0.744 | 0.742 ± 0.001 |

## Abstain

| Dimension | τ (validation) | Coverage (target 0.90) | Error, all posts | Error, kept posts |
|---|---|---|---|---|
| category | 0.706 | 0.862 | 0.111 | 0.053 |
| subcategory | 0.467 | 0.866 | 0.259 | 0.195 |
| intent | 0.611 | 0.857 | 0.210 | 0.157 |
| commercial_intent | 0.816 | 0.919 | 0.081 | 0.046 |
| language | 0.620 | 0.857 | 0.153 | 0.095 |

Intent `unclear` (220 test posts, not a class): the chosen system abstains on 45.4% of them, and wrongly abstains on 14.3% of posts with another intent.

Category `unclear` (162 test posts, not a class): the chosen system (A, τ = 0.706) abstains on **108 of 162 (66.7%)** (Instagram 9 / 15, YouTube 99 / 147), against (unweighted post counts) 12.8% of all labelled test posts and 20.2% of the labelled posts from the same 26 Nov batch. Scored by refitting A exactly as in the test run (stored test scores reproduced, max diff 3.0e-08).

## Category `unclear` gate

The rule gate (no letters after cleanup) fired on 1 of 7,060 test posts: precision 1.000, recall 0.006 (1 of 162; 147 of the 162 are YouTube). The label exists only in the 26 Nov test batch (train 0, validation 0), so the gate could not be tuned; as a rule it catches almost nothing.

## Creator level (test creators)

234 test creators, method M1, no recency decay (D150): profiles from the chosen systems' predictions vs the same profiles from the labels.

| Measure | Value [95% CI] |
|---|---|
| Top-1 category matches the label-based profile | 0.923 [0.889, 0.957] |
| Top-1 within the label-based top-2 | 0.957 [0.932, 0.983] |
| Top-3 category Jaccard | 0.864 [0.827, 0.899] |
| Category-share MAE | 0.018 [0.015, 0.021] |
| Category-share Jensen–Shannon | 0.080 [0.063, 0.099] |
| Language-share MAE | 0.051 [0.043, 0.061] |
| Sponsored-share MAE | 0.036 [0.024, 0.051] |
| Category-fit decision | agreement 0.977, κ 0.854 (3,276 decisions) |
| Language-fit decision (R4) | agreement 0.933, κ 0.849 (1,170 decisions) |
| Sponsored-heavy flag | agreement 0.953, κ 0.499 (233 decisions) |

## Diagnostics: category and commercial intent, A vs C1 (no selection change, D174)

Same decisions as the test run (M4 rules for commercial; temperature). Test label batch: `ai_26nov` = the 2,500 test posts saved on 26 Nov (batches T001–T005), `ai_earlier` = earlier AI labels, `imported` = imported labels. Validation has no 26 Nov batch.

**Category**

| Split | Slice | Posts | Creators | A | C1 | C1 − A [95% CI] |
|---|---|---|---|---|---|---|
| validation | all: all | 16,310 | 240 | 0.887 | 0.882 | -0.004 [-0.019, +0.012] |
| validation | platform: instagram | 5,962 | 201 | 0.929 | 0.930 | +0.002 [-0.033, +0.021] |
| validation | platform: youtube | 10,348 | 219 | 0.859 | 0.850 | -0.009 [-0.028, +0.017] |
| validation | platform × provenance: instagram public | 371 | 13 | 0.475 | 0.528 | +0.053† [+0.006, +0.104] |
| validation | platform × provenance: instagram synthetic | 5,591 | 190 | 0.981 | 0.992 | +0.011† [+0.004, +0.019] |
| validation | platform × provenance: youtube public | 10,348 | 219 | 0.859 | 0.850 | -0.009 [-0.028, +0.017] |
| validation | label source: ai | 8,201 | 231 | 0.908 | 0.910 | +0.002 [-0.012, +0.018] |
| validation | label source: imported | 8,109 | 228 | 0.862 | 0.851 | -0.010 [-0.028, +0.017] |
| test | all: all | 6,898 | 234 | 0.815 | 0.839 | +0.024† [+0.006, +0.045] |
| test | platform: instagram | 2,388 | 190 | 0.852 | 0.877 | +0.026 [-0.003, +0.078] |
| test | platform: youtube | 4,510 | 213 | 0.778 | 0.809 | +0.031† [+0.005, +0.068] |
| test | platform × provenance: instagram public | 253 | 17 | 0.425 | 0.463 | +0.038 [-0.031, +0.157] |
| test | platform × provenance: instagram synthetic | 2,135 | 175 | 0.889 | 0.922 | +0.034† [+0.003, +0.046] |
| test | platform × provenance: youtube public | 4,510 | 213 | 0.778 | 0.809 | +0.031† [+0.005, +0.068] |
| test | label source: ai | 4,737 | 234 | 0.799 | 0.836 | +0.037† [+0.018, +0.060] |
| test | label source: imported | 2,161 | 67 | 0.862 | 0.838 | -0.024 [-0.091, +0.023] |
| test | test label batch: ai_26nov | 2,338 | 211 | 0.739 | 0.795 | +0.056† [+0.029, +0.096] |
| test | test label batch: ai_earlier | 2,399 | 69 | 0.861 | 0.874 | +0.013 [-0.040, +0.046] |
| test | test label batch: imported | 2,161 | 67 | 0.862 | 0.838 | -0.024 [-0.091, +0.023] |

The category drop sits in the 26 Nov batch: A scores 0.739 there against 0.861 (earlier AI labels) and 0.862 (imported), close to validation by label source (0.908 AI, 0.862 imported). C1 is significantly ahead only in that batch (+0.056); on the earlier labels the two are tied, as on validation.

**Commercial intent**

| Split | Slice | Posts | Creators | A | C1 | C1 − A [95% CI] |
|---|---|---|---|---|---|---|
| validation | all: all | 16,215 | 240 | 0.743 | 0.717 | -0.026 [-0.074, +0.021] |
| validation | platform: instagram | 5,950 | 201 | 0.859 | 0.886 | +0.027 [-0.046, +0.092] |
| validation | platform: youtube | 10,265 | 218 | 0.697 | 0.653 | -0.043 [-0.105, +0.012] |
| validation | platform × provenance: instagram public | 362 | 13 | 0.744 | 0.724 | -0.020 [-0.106, +0.076] |
| validation | platform × provenance: instagram synthetic | 5,588 | 190 | 0.870 | 0.961 | +0.091† [+0.000, +0.133] |
| validation | platform × provenance: youtube public | 10,265 | 218 | 0.697 | 0.653 | -0.043 [-0.105, +0.012] |
| validation | label source: ai | 8,106 | 231 | 0.760 | 0.797 | +0.037 [-0.026, +0.096] |
| validation | label source: imported | 8,109 | 228 | 0.691 | 0.561 | -0.130† [-0.166, -0.075] |
| test | all: all | 6,972 | 233 | 0.696 | 0.742 | +0.046† [+0.014, +0.080] |
| test | platform: instagram | 2,386 | 190 | 0.802 | 0.807 | +0.005 [-0.129, +0.114] |
| test | platform: youtube | 4,586 | 214 | 0.612 | 0.597 | -0.015 [-0.068, +0.085] |
| test | platform × provenance: instagram public | 246 | 17 | 0.669 | 0.648 | -0.022 [-0.129, +0.149] |
| test | platform × provenance: instagram synthetic | 2,140 | 175 | 0.842 | 0.843 | +0.001 [-0.231, +0.174] |
| test | platform × provenance: youtube public | 4,586 | 214 | 0.612 | 0.597 | -0.015 [-0.068, +0.085] |
| test | label source: ai | 4,811 | 233 | 0.715 | 0.797 | +0.082† [+0.033, +0.124] |
| test | label source: imported | 2,161 | 67 | 0.475 | 0.380 | -0.095 [-0.207, +0.087] |
| test | test label batch: ai_26nov | 2,437 | 211 | 0.704 | 0.754 | +0.050† [+0.004, +0.102] |
| test | test label batch: ai_earlier | 2,374 | 69 | 0.720 | 0.851 | +0.132† [+0.060, +0.181] |
| test | test label batch: imported | 2,161 | 67 | 0.475 | 0.380 | -0.095 [-0.207, +0.087] |

The pooled reversal (A ahead on validation, C1 ahead on test) follows the label mix: C1 is weaker on imported labels and stronger on AI labels in both splits, and imported labels are about half of validation but 31% of test. Within each platform the test difference is not significant.

## Passed to the follow-up experiment (D175)

- **A vs C1 for category and commercial intent is not settled on this test set.** It is passed to the follow-up experiment and will be settled on a fresh labelled test set (the 15,896 not-yet-annotated test posts), not on this one.
- **The category `unclear` gate becomes abstain-based** in the follow-up (D176).

## Notes

- Python 3.12 parity check of the chosen systems (the refit ran on 3.13) is an integration step (D172, PLAN Phase 10).
- Production today is a reference: possible overlap with its training data.
