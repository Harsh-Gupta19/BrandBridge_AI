# Phase 5 — rules, calibration, abstain (validation)

Validation only; the test file is never read. Systems: best seed-13 Phase 3 trial of A, best B (probe / kNN / MLP) and B+ per dimension; model C plugs in later (M1 and M4). Rules were written on train and frozen before validation was read. Weighted by the 1/n prose weights; intervals are 95% creator bootstraps (1,000). Instagram is mostly synthetic, YouTube all public.

## 1. Rules (first match wins; kept if validation precision ≥ 0.90, D112)

**Commercial** — `commercial_rules_v1` (sha256 `391fbc7ebc8f…`), order `C1_disclosure` → `C2_affiliate` → `C3_self_selling`

| Rule | Label | Train precision (fired) | Validation fired | Validation precision [95% CI] | Kept | Lower bound < 0.90 |
|---|---|---|---|---|---|---|
| `C1_disclosure` | brand_sponsored | 0.981 (3616) | 702 | 0.981 [0.962, 0.996] | yes |  |
| `C2_affiliate` | affiliate_marketplace | 0.236 (3007) | 821 | 0.345 [0.170, 0.481] | no |  |
| `C3_self_selling` | self_promotion | 0.232 (625) | 242 | 0.153 [0.019, 0.320] | no |  |

**Language** — `language_rules_v1` (sha256 `d6bfa30dd659…`), order `L_no_letters` → `L_other_indic` → `L_devanagari` → `L_mixed`

| Rule | Label | Train precision (fired) | Validation fired | Validation precision [95% CI] | Kept | Lower bound < 0.90 |
|---|---|---|---|---|---|---|
| `L_no_letters` | unclear | 0.617 (336) | 45 | 0.800 [0.675, 0.900] | no |  |
| `L_other_indic` | other_indian_languages_and_dialects | 0.906 (857) | 202 | 0.975 [0.949, 1.000] | yes |  |
| `L_devanagari` | hindi | 0.807 (3431) | 693 | 0.845 [0.768, 0.908] | no |  |
| `L_mixed` | hinglish | 0.638 (9329) | 2237 | 0.633 [0.543, 0.717] | no |  |

Rule order (D113): on train, 181 posts match both the sponsorship (C1) and the affiliate (C2) patterns; annotators labelled them brand_sponsored 179, affiliate_marketplace 2 → C1 before C2 (frozen before validation was read).

## 2. Commercial intent: four modes (RQ3, D114)

Kept rules: `C1_disclosure`. M1 model only · M2 rules first, model trained on the posts no kept rule decides · M3 rule-match flags (C1–C3) as model features · M4 M1 overridden where a kept rule fires. Macro-F1 (measurable labels), pooled, 95% creator-bootstrap interval; Δ = mode − M1 (paired; \* = interval excludes 0).

| System | M1 | M2 | M3 | M4 | Δ M2 | Δ M3 | Δ M4 | Rule-decided posts |
|---|---|---|---|---|---|---|---|---|
| A tfidf-lr | 0.748 | 0.732 | 0.749 | 0.743 | -0.016 [-0.028, -0.005] * | +0.000 [-0.019, +0.021] | -0.006 [-0.013, -0.001] * | 702 |
| A tfidf-lr, M1 refitted locally | 0.741 | 0.732 | 0.749 | 0.735 | -0.009 [-0.020, -0.000] * | +0.008 [-0.016, +0.035] | -0.006 [-0.013, -0.001] * | 702 |
| B probe | 0.668 | 0.660 | 0.704 | 0.682 | -0.008 [-0.032, +0.014] | +0.036 [+0.014, +0.055] * | +0.013 [+0.006, +0.023] * | 702 |
| B+ probe | 0.714 | 0.703 | 0.718 | 0.712 | -0.011 [-0.020, -0.002] * | +0.004 [-0.008, +0.016] | -0.002 [-0.006, +0.000] | 702 |

A: its Phase 3 run was fitted on Colab (Linux x86); refitted here (macOS ARM) with the same code and settings it agrees on 99.4% of posts (largest probability difference 0.66; macro-F1 local − Colab -0.007 [-0.016, +0.001]). Its M2 / M3 were trained here, so the locally refitted M1 is the fair baseline for its modes (D119).

## 3. Language (RQ3, D118)

Romanised-Hindi word list: 1081 words (train only, ≥ 10 creators; kept local and on the private Drive; SHA-256 in `config/romanised_hindi_v1.sha256`, rebuilt from train by `python -m app.ml.training.content_understanding.experiments.phase5.language`). Models are trained on all language-labelled posts; kept script rules decide first. Headline: **Hinglish F1**.

| System | Hinglish F1 [95% CI] | Macro-F1 [95% CI] | Δ macro-F1 vs char_lr (model only) |
|---|---|---|---|
| char_lr (model only) | 0.852 [0.827, 0.872] | 0.747 [0.709, 0.784] | +0.000 [+0.000, +0.000] |
| char_lr + script rules | 0.852 [0.827, 0.872] | 0.747 [0.709, 0.784] | +0.000 [+0.000, +0.001] |
| Phase 3 A tfidf-lr | 0.838 [0.811, 0.860] | 0.738 [0.699, 0.775] | -0.009 [-0.022, +0.004] |
| e5_probe (model only) | 0.833 [0.810, 0.853] | 0.720 [0.673, 0.759] | -0.027 [-0.058, -0.002] * |
| e5_probe + script rules | 0.833 [0.810, 0.853] | 0.720 [0.673, 0.759] | -0.027 [-0.058, -0.002] * |
| Phase 3 B+ mlp | 0.819 [0.795, 0.843] | 0.707 [0.657, 0.750] | -0.040 [-0.073, -0.013] * |
| Phase 3 B mlp | 0.810 [0.787, 0.831] | 0.697 [0.648, 0.739] | -0.050 [-0.083, -0.024] * |
| Phase 3 REF production_today | 0.741 [0.711, 0.769] | 0.730 [0.687, 0.771] | -0.017 [-0.038, +0.004] |

## 4. Calibration (temperature per head, 2-fold creator cross-fitting; target ECE ≤ 0.05)

| Dimension | System | Scores | T (fold 0 / 1) | ECE before | ECE after | ≤ 0.05 |
|---|---|---|---|---|---|---|
| category | A tfidf-lr | stored | 0.99 / 1.01 | 0.015 | 0.015 | yes |
| category | B mlp | stored | 1.04 / 1.08 | 0.009 | 0.006 | yes |
| category | B+ mlp | stored | 1.05 / 1.16 | 0.014 | 0.011 | yes |
| subcategory | A tfidf-lr | stored | 1.63 / 1.79 | 0.118 | 0.030 | yes |
| subcategory | B probe | stored | 0.68 / 0.74 | 0.041 | 0.048 | yes |
| subcategory | B+ probe | stored | 1.03 / 1.21 | 0.060 | 0.033 | yes |
| intent | A tfidf-lr | refit (not reproduced) | 1.12 / 1.18 | 0.031 | 0.015 | yes |
| intent | B mlp | stored | 1.02 / 0.96 | 0.011 | 0.010 | yes |
| intent | B+ mlp | stored | 1.01 / 0.97 | 0.008 | 0.009 | yes |
| commercial_intent | A tfidf-lr | stored | 1.41 / 1.58 | 0.030 | 0.003 | yes |
| commercial_intent | B probe | stored | 0.55 / 0.58 | 0.112 | 0.007 | yes |
| commercial_intent | B+ probe | stored | 0.76 / 0.81 | 0.040 | 0.007 | yes |
| language | A tfidf-lr | stored | 0.92 / 1.01 | 0.014 | 0.014 | yes |
| language | B mlp | stored | 1.00 / 1.08 | 0.007 | 0.012 | yes |
| language | B+ mlp | stored | 1.03 / 1.16 | 0.012 | 0.010 | yes |

Reliability after calibration (dashed = perfect):

![category](phase5/reliability_category.svg)
![subcategory](phase5/reliability_subcategory.svg)
![intent](phase5/reliability_intent.svg)
![commercial_intent](phase5/reliability_commercial_intent.svg)
![language](phase5/reliability_language.svg)

## 5. Abstain (calibrated top probability < τ; τ cross-fitted for ~90% coverage)

| Dimension | System | τ (fold 0 / 1) | Coverage | Error, all posts | Error, covered | AURC |
|---|---|---|---|---|---|---|
| category | A tfidf-lr | 0.705 / 0.706 | 0.900 | 0.070 | 0.031 | 0.009 |
| category | B mlp | 0.719 / 0.709 | 0.901 | 0.078 | 0.039 | 0.013 |
| category | B+ mlp | 0.685 / 0.696 | 0.899 | 0.073 | 0.039 | 0.012 |
| subcategory | A tfidf-lr | 0.459 / 0.467 | 0.899 | 0.238 | 0.195 | 0.084 |
| subcategory | B probe | 0.516 / 0.514 | 0.900 | 0.228 | 0.186 | 0.085 |
| subcategory | B+ probe | 0.465 / 0.486 | 0.898 | 0.253 | 0.210 | 0.115 |
| intent | A tfidf-lr | 0.494 / 0.535 | 0.894 | 0.185 | 0.145 | 0.058 |
| intent | B mlp | 0.524 / 0.529 | 0.900 | 0.186 | 0.147 | 0.064 |
| intent | B+ mlp | 0.523 / 0.529 | 0.900 | 0.192 | 0.152 | 0.066 |
| commercial_intent | A tfidf-lr | 0.808 / 0.828 | 0.898 | 0.059 | 0.029 | 0.010 |
| commercial_intent | B probe | 0.696 / 0.688 | 0.901 | 0.088 | 0.053 | 0.019 |
| commercial_intent | B+ probe | 0.703 / 0.711 | 0.899 | 0.082 | 0.050 | 0.019 |
| language | A tfidf-lr | 0.604 / 0.631 | 0.896 | 0.132 | 0.088 | 0.030 |
| language | B mlp | 0.510 / 0.521 | 0.899 | 0.166 | 0.122 | 0.039 |
| language | B+ mlp | 0.528 / 0.547 | 0.896 | 0.150 | 0.111 | 0.037 |

Risk-coverage:

![category](phase5/risk_coverage_category.svg)
![subcategory](phase5/risk_coverage_subcategory.svg)
![intent](phase5/risk_coverage_intent.svg)
![commercial_intent](phase5/risk_coverage_commercial_intent.svg)
![language](phase5/risk_coverage_language.svg)

Hierarchy — when the subcategory abstains, a confident category is kept:

| System | Posts | Subcategory abstains | Category kept |
|---|---|---|---|
| A | 16082 | 1459 | 1052 |
| B | 16082 | 1468 | 1219 |
| B+ | 16082 | 1496 | 1302 |

Intent `unclear` (not a trained class; refit scores, D116): abstain rate on `unclear` posts vs false-abstain rate on the other intent posts.

| System | `unclear` posts | Abstain on `unclear` | False abstain on others |
|---|---|---|---|
| A | 422 | 0.327 | 0.106 |
| B | 422 | 0.309 | 0.100 |
| B+ | 422 | 0.279 | 0.100 |

Intent refit reproduction check (D116): the refit scores the stored Phase 3 posts again.

| System | Max abs. difference | Argmax agreement | Reproduced |
|---|---|---|---|
| A tfidf-lr | 6.12e-01 | 0.9759 | no |
| B mlp | 0.00e+00 | 1.0000 | yes |
| B+ mlp | 0.00e+00 | 1.0000 | yes |
