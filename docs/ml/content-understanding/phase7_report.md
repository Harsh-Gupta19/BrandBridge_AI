# Phase 7 — creator profiles (validation)

Validation creators with ≥ 10 labelled category posts (production `MIN_COMPLETED_POSTS`). Predicted profiles from stored validation predictions (calibrated, Phase 5 code) vs the **reference profile from the annotated labels of the same posts** — the reference carries the same label noise (D145–D147): agreement measures consistency with the annotation, not with the truth. Primary metric (protocol section 4): primary-niche top-1 agreement (top-2 with it); content-area Jaccard is the key secondary. Ties (paired creator-bootstrap CI includes 0) go to the simpler method, M1 < M2 < M3 < M4. 95% intervals: 1,000 creator resamples. **C is provisional (C2's single best) until the C1 / C2 choice (D143).**

Methods: M1 hard counts (production today); M2 calibrated probabilities; M3 M2 × within-creator 1/n × recency; M4 M3 without abstaining posts. Decisions: category fit = category in content areas (14 per creator); R4 = language group in the creator's languages (share ≥ 0.10, ≥ 3 posts); sponsored-heavy = sponsored share (brand_sponsored + affiliate) > 0.35 (production `reciprocal.authenticity` tolerance).

## Headline: public creators (D156)

Creators whose posts are mostly public. Synthetic-majority and AI-finalised-majority creators sit at a ceiling (top-1 = 1.0), so all-creator numbers flatter the profiles.

| System (chosen method) | Creators | Top-1 niche | In top-2 | Content-area Jaccard | R4 κ | Sponsored-heavy κ |
|---|---|---|---|---|---|---|
| A (M1) | 152 | 0.967 [0.934, 0.993] | 0.987 | 0.901 [0.866, 0.931] | 0.91 | 0.66 |
| B (M1) | 152 | 0.954 [0.914, 0.980] | 0.993 | 0.905 [0.872, 0.935] | 0.87 | 0.43 |
| B+ (M1) | 152 | 0.967 [0.934, 0.993] | 0.987 | 0.902 [0.868, 0.933] | 0.91 | 0.66 |
| C (M1) | 152 | 0.967 [0.934, 0.993] | 0.980 | 0.915 [0.882, 0.944] | 0.91 | 0.48 |

**Least reliable output: sponsored-heavy** (authenticity input; κ 0.43–0.66 over all creators, few positive creators) — treat it as a weak signal.

**Recommendation only (no production change):** the stability curve (top-1 ≈ 0.97 at 10 posts, ≈ 0.985 at 20; Jaccard 0.86 → 0.89) suggests a future content-policy-v2 could raise `sufficient_support` (`MIN_COMPLETED_POSTS`) from 10 toward 20 posts.

## All validation creators

## A — chosen **M1** (highest top-1: M2), half-life ∞

| Method | Top-1 niche | In top-2 | Content-area Jaccard | Category share MAE / JS | Language MAE / JS | Sponsored MAE | Category fit agr. / κ | R4 agr. / κ | Sponsored-heavy agr. / κ |
|---|---|---|---|---|---|---|---|---|---|
| M1 | 0.978 [0.956, 0.996] | 0.991 | 0.921 [0.897, 0.944] | 0.0083 / 0.0265 | 0.0302 / 0.0251 | 0.0129 | 0.986 / 0.92 | 0.962 / 0.92 | 0.991 / 0.66 |
| M2 | 0.983 [0.965, 0.996] | 0.991 | 0.914 [0.890, 0.937] | 0.0115 / 0.0378 | 0.0330 / 0.0279 | 0.0168 | 0.985 / 0.92 | 0.961 / 0.92 | 0.987 / 0.56 |
| M3 | 0.983 [0.965, 0.996] | 0.991 | 0.890 [0.862, 0.916] | 0.0129 / 0.0413 | 0.0431 / 0.0336 | 0.0224 | 0.981 / 0.89 | 0.951 / 0.90 | 0.991 / 0.75 |
| M4 | 0.983 [0.965, 0.996] | 0.991 | 0.896 [0.866, 0.925] | 0.0100 / 0.0280 | 0.0451 / 0.0336 | 0.0223 | 0.981 / 0.89 | 0.951 / 0.90 | 0.987 / 0.56 |

Recency half-life (M3), public-only and synthetic-only profiles (D150): top-1 by H; Δ vs H = ∞ (\* = significant).

| Posts | Creators | H = 90 | 180 | 365 | ∞ |
|---|---|---|---|---|---|
| public_observable | 192 | 0.938 (-0.005) | 0.948 (+0.005) | 0.948 (+0.005) | 0.943 |
| synthetic | 187 | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 |

Stability (147 creators with ≥ 50 labelled posts; profile from n posts vs the reference from all; random = mean of 20 draws):

| n | Top-1 random | Top-1 most recent | Jaccard random | Jaccard most recent | Share MAE random |
|---|---|---|---|---|---|
| 5 | 0.948 | 0.932 | 0.806 | 0.812 | 0.0182 |
| 10 | 0.969 | 0.939 | 0.861 | 0.859 | 0.0144 |
| 20 | 0.977 | 0.973 | 0.883 | 0.876 | 0.0113 |
| 50 | 0.993 | 0.973 | 0.898 | 0.874 | 0.0084 |

Slices (M1):

| Slice | Creators | Top-1 | Jaccard |
|---|---|---|---|
| platform: INSTAGRAM | 90 | 0.978 | 0.919 |
| platform: YOUTUBE | 139 | 0.978 | 0.923 |
| provenance: PUBLIC_OBSERVABLE | 152 | 0.967 | 0.901 |
| provenance: SYNTHETIC | 77 | 1.000 | 0.962 |
| label source: ai | 122 | 1.000 | 0.941 |
| label source: imported | 107 | 0.953 | 0.900 |
| size: 10-49 | 82 | 0.951 | 0.925 |
| size: 50+ | 147 | 0.993 | 0.920 |
| main language: english | 142 | 0.979 | 0.918 |
| main language: hindi | 21 | 0.905 | 0.893 |
| main language: hinglish | 59 | 1.000 | 0.931 |
| main language: other_indian_languages_and_dialects | 6 | 1.000 | 1.000 |
| main language: unclear | 1 | 1.000 | 1.000 |

## B — chosen **M1** (highest top-1: M4), half-life ∞

| Method | Top-1 niche | In top-2 | Content-area Jaccard | Category share MAE / JS | Language MAE / JS | Sponsored MAE | Category fit agr. / κ | R4 agr. / κ | Sponsored-heavy agr. / κ |
|---|---|---|---|---|---|---|---|---|---|
| M1 | 0.965 [0.939, 0.987] | 0.991 | 0.914 [0.890, 0.937] | 0.0097 / 0.0319 | 0.0366 / 0.0338 | 0.0267 | 0.984 / 0.91 | 0.952 / 0.90 | 0.978 / 0.43 |
| M2 | 0.961 [0.934, 0.983] | 0.991 | 0.903 [0.879, 0.929] | 0.0128 / 0.0427 | 0.0425 / 0.0374 | 0.0410 | 0.983 / 0.90 | 0.944 / 0.88 | 0.978 / 0.43 |
| M3 | 0.969 [0.943, 0.991] | 0.991 | 0.891 [0.864, 0.917] | 0.0136 / 0.0439 | 0.0487 / 0.0428 | 0.0442 | 0.980 / 0.89 | 0.941 / 0.88 | 0.978 / 0.43 |
| M4 | 0.974 [0.952, 0.991] | 0.987 | 0.873 [0.840, 0.903] | 0.0121 / 0.0369 | 0.0489 / 0.0414 | 0.0372 | 0.978 / 0.87 | 0.943 / 0.88 | 0.978 / 0.43 |

Recency half-life (M3), public-only and synthetic-only profiles (D150): top-1 by H; Δ vs H = ∞ (\* = significant).

| Posts | Creators | H = 90 | 180 | 365 | ∞ |
|---|---|---|---|---|---|
| public_observable | 192 | 0.922 (-0.021 *) | 0.932 (-0.010) | 0.938 (-0.005) | 0.943 |
| synthetic | 187 | 0.995 (+0.000) | 0.995 (+0.000) | 0.995 (+0.000) | 0.995 |

Stability (147 creators with ≥ 50 labelled posts; profile from n posts vs the reference from all; random = mean of 20 draws):

| n | Top-1 random | Top-1 most recent | Jaccard random | Jaccard most recent | Share MAE random |
|---|---|---|---|---|---|
| 5 | 0.949 | 0.932 | 0.813 | 0.819 | 0.0177 |
| 10 | 0.967 | 0.946 | 0.867 | 0.850 | 0.0136 |
| 20 | 0.972 | 0.966 | 0.893 | 0.874 | 0.0110 |
| 50 | 0.982 | 0.966 | 0.917 | 0.874 | 0.0082 |

Slices (M1):

| Slice | Creators | Top-1 | Jaccard |
|---|---|---|---|
| platform: INSTAGRAM | 90 | 0.967 | 0.908 |
| platform: YOUTUBE | 139 | 0.964 | 0.918 |
| provenance: PUBLIC_OBSERVABLE | 152 | 0.954 | 0.905 |
| provenance: SYNTHETIC | 77 | 0.987 | 0.933 |
| label source: ai | 122 | 0.992 | 0.932 |
| label source: imported | 107 | 0.935 | 0.895 |
| size: 10-49 | 82 | 0.927 | 0.884 |
| size: 50+ | 147 | 0.986 | 0.931 |
| main language: english | 142 | 0.965 | 0.886 |
| main language: hindi | 21 | 0.952 | 0.952 |
| main language: hinglish | 59 | 0.966 | 0.960 |
| main language: other_indian_languages_and_dialects | 6 | 1.000 | 1.000 |
| main language: unclear | 1 | 1.000 | 1.000 |

## B+ — chosen **M1** (highest top-1: M1), half-life ∞

| Method | Top-1 niche | In top-2 | Content-area Jaccard | Category share MAE / JS | Language MAE / JS | Sponsored MAE | Category fit agr. / κ | R4 agr. / κ | Sponsored-heavy agr. / κ |
|---|---|---|---|---|---|---|---|---|---|
| M1 | 0.974 [0.948, 0.991] | 0.991 | 0.909 [0.885, 0.933] | 0.0089 / 0.0293 | 0.0339 / 0.0328 | 0.0192 | 0.984 / 0.91 | 0.957 / 0.91 | 0.987 / 0.66 |
| M2 | 0.974 [0.952, 0.991] | 0.991 | 0.910 [0.884, 0.933] | 0.0128 / 0.0422 | 0.0392 / 0.0342 | 0.0282 | 0.984 / 0.91 | 0.948 / 0.89 | 0.991 / 0.75 |
| M3 | 0.969 [0.943, 0.991] | 0.991 | 0.885 [0.856, 0.911] | 0.0138 / 0.0440 | 0.0476 / 0.0402 | 0.0341 | 0.979 / 0.89 | 0.942 / 0.88 | 0.983 / 0.59 |
| M4 | 0.961 [0.934, 0.983] | 0.987 | 0.888 [0.855, 0.917] | 0.0114 / 0.0337 | 0.0474 / 0.0392 | 0.0290 | 0.979 / 0.88 | 0.944 / 0.88 | 0.991 / 0.75 |

Recency half-life (M3), public-only and synthetic-only profiles (D150): top-1 by H; Δ vs H = ∞ (\* = significant).

| Posts | Creators | H = 90 | 180 | 365 | ∞ |
|---|---|---|---|---|---|
| public_observable | 192 | 0.922 (-0.016) | 0.927 (-0.010) | 0.932 (-0.005) | 0.938 |
| synthetic | 187 | 0.995 (+0.000) | 0.995 (+0.000) | 0.995 (+0.000) | 0.995 |

Stability (147 creators with ≥ 50 labelled posts; profile from n posts vs the reference from all; random = mean of 20 draws):

| n | Top-1 random | Top-1 most recent | Jaccard random | Jaccard most recent | Share MAE random |
|---|---|---|---|---|---|
| 5 | 0.942 | 0.939 | 0.805 | 0.815 | 0.0180 |
| 10 | 0.968 | 0.939 | 0.869 | 0.844 | 0.0139 |
| 20 | 0.972 | 0.966 | 0.887 | 0.873 | 0.0110 |
| 50 | 0.990 | 0.959 | 0.902 | 0.877 | 0.0080 |

Slices (M1):

| Slice | Creators | Top-1 | Jaccard |
|---|---|---|---|
| platform: INSTAGRAM | 90 | 0.967 | 0.894 |
| platform: YOUTUBE | 139 | 0.978 | 0.919 |
| provenance: PUBLIC_OBSERVABLE | 152 | 0.967 | 0.902 |
| provenance: SYNTHETIC | 77 | 0.987 | 0.923 |
| label source: ai | 122 | 0.992 | 0.921 |
| label source: imported | 107 | 0.953 | 0.895 |
| size: 10-49 | 82 | 0.939 | 0.893 |
| size: 50+ | 147 | 0.993 | 0.918 |
| main language: english | 142 | 0.979 | 0.901 |
| main language: hindi | 21 | 0.905 | 0.861 |
| main language: hinglish | 59 | 0.983 | 0.934 |
| main language: other_indian_languages_and_dialects | 6 | 1.000 | 1.000 |
| main language: unclear | 1 | 1.000 | 1.000 |

## C — chosen **M1** (highest top-1: M1), half-life ∞

| Method | Top-1 niche | In top-2 | Content-area Jaccard | Category share MAE / JS | Language MAE / JS | Sponsored MAE | Category fit agr. / κ | R4 agr. / κ | Sponsored-heavy agr. / κ |
|---|---|---|---|---|---|---|---|---|---|
| M1 | 0.978 [0.961, 0.996] | 0.987 | 0.933 [0.908, 0.953] | 0.0076 / 0.0259 | 0.0274 / 0.0241 | 0.0247 | 0.987 / 0.93 | 0.962 / 0.92 | 0.969 / 0.45 |
| M2 | 0.978 [0.961, 0.996] | 0.991 | 0.933 [0.910, 0.953] | 0.0098 / 0.0327 | 0.0311 / 0.0275 | 0.0423 | 0.987 / 0.93 | 0.956 / 0.91 | 0.952 / 0.34 |
| M3 | 0.978 [0.961, 0.996] | 0.991 | 0.915 [0.889, 0.939] | 0.0113 / 0.0357 | 0.0423 / 0.0346 | 0.0490 | 0.984 / 0.91 | 0.951 / 0.90 | 0.952 / 0.34 |
| M4 | 0.974 [0.952, 0.991] | 0.987 | 0.907 [0.876, 0.934] | 0.0105 / 0.0334 | 0.0435 / 0.0335 | 0.0394 | 0.983 / 0.90 | 0.953 / 0.90 | 0.969 / 0.45 |

Recency half-life (M3), public-only and synthetic-only profiles (D150): top-1 by H; Δ vs H = ∞ (\* = significant).

| Posts | Creators | H = 90 | 180 | 365 | ∞ |
|---|---|---|---|---|---|
| public_observable | 192 | 0.922 (-0.016) | 0.932 (-0.005) | 0.938 (+0.000) | 0.938 |
| synthetic | 187 | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 (+0.000) | 1.000 |

Stability (147 creators with ≥ 50 labelled posts; profile from n posts vs the reference from all; random = mean of 20 draws):

| n | Top-1 random | Top-1 most recent | Jaccard random | Jaccard most recent | Share MAE random |
|---|---|---|---|---|---|
| 5 | 0.957 | 0.932 | 0.812 | 0.816 | 0.0175 |
| 10 | 0.974 | 0.946 | 0.862 | 0.857 | 0.0136 |
| 20 | 0.985 | 0.966 | 0.892 | 0.875 | 0.0105 |
| 50 | 0.993 | 0.973 | 0.917 | 0.877 | 0.0074 |

Slices (M1):

| Slice | Creators | Top-1 | Jaccard |
|---|---|---|---|
| platform: INSTAGRAM | 90 | 0.978 | 0.941 |
| platform: YOUTUBE | 139 | 0.978 | 0.928 |
| provenance: PUBLIC_OBSERVABLE | 152 | 0.967 | 0.915 |
| provenance: SYNTHETIC | 77 | 1.000 | 0.969 |
| label source: ai | 122 | 1.000 | 0.949 |
| label source: imported | 107 | 0.953 | 0.914 |
| size: 10-49 | 82 | 0.951 | 0.913 |
| size: 50+ | 147 | 0.993 | 0.944 |
| main language: english | 142 | 0.972 | 0.920 |
| main language: hindi | 21 | 0.952 | 0.917 |
| main language: hinglish | 59 | 1.000 | 0.962 |
| main language: other_indian_languages_and_dialects | 6 | 1.000 | 1.000 |
| main language: unclear | 1 | 1.000 | 1.000 |
