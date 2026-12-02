# Matching v3: final report

Content-first matching, spec v1.1 (`MATCHING_V3_PLAN_SPEC.md`), decisions R01–R10 (`DECISIONS_matching_v3.md`).
Every result is measured against **two AI judges** (Judge A = Claude `claude-opus-5-5`, Judge B = ChatGPT "chatgpt sol
6.2 astra"), not against people or real outcomes. Every number below is an aggregate; per-pair files stay in the
private run folders.

## Headline

- **Confirmatory result: CF2 replicated.** CF2 is the content-first arm with the budget only as a filter, selected on
  validation (R06). On the 60 test campaigns it beats today's scorer B0 under the pre-registered verdict (rules 1 and
  2, Judge A), and Judge B agrees. content_fit NDCG@10 +0.177 [+0.107, +0.243] (Judge A) and +0.140 [+0.081, +0.203]
  (Judge B); brand_overall +0.123 (A) / +0.037 (B).
- **But CF2 does not pass every rule on test.** Gold campaigns' creator_accept drops significantly with both judges,
  so rule 3 fails (−0.100 [−0.186, −0.011] Judge A). creator_accept moved from neutral on validation (+0.001) to
  slightly negative on test (−0.054 [−0.112, +0.008]).
- **HY passes all five rules on validation and on test with both judges**, and it is the only arm that raises
  creator_accept (test +0.092 / +0.071, CIs above 0). HY = 0.65 × B0's brand side + 0.35 × content alignment, with
  B0's creator side. On test it is descriptive, not confirmatory.
- **Creators with no posts should not get a neutral CA of 0.5.** Treating them as the campaign pool's lowest CA
  (CF2−NP) adds about +0.027 content_fit and +0.025 brand_overall on test, and removes all 26 such creators from
  CF2's test top 10s.
- **Recommendation:** deploy **HY + the no-posts fix** behind a flag, shadow it next to B0, and switch AWARENESS
  campaigns first. SALES is unproven: there were 15 test campaigns, and CF2's content_fit gain there has a CI that
  includes 0.

## 1. Question

When a campaign's content requirements are known in all seven taxonomy dimensions, does ranking creators by their
**posts** beat B0? B0 is production's scoring-v2: learned brand weights per objective, hand creator weights,
harmonic combination, creator gate 0.5. All arm weights were hand-set and frozen before any label (P0); nothing was
learned from labels.

## 2. What changed from v2

| | Matching v2 | Matching v3 |
|---|---|---|
| Content signal | Cluster and post similarity added to B0's brand side (V1, V2a, V2b, C) | **Content alignment (CA)**: six components from the posts' predicted taxonomy values and post vectors, matched against the campaign's derived requirements |
| Campaign requirements | Subcategories only; tags, formats and intent too ambiguous (Gate 1, v2 RQ1) | All seven dimensions derived under guide v2.1 for all 529 campaigns; empty fields switch their component off |
| Budget | budget_fit in Sb (B0) | A **hard filter** (creator's floor above the offer), plus at most a small tie-breaker (CF1); creator side: **deal attractiveness** DA |
| Labels | Brand and creator side, 0–3 | Three questions, 1–5: **content_fit** (content cards only), brand_overall, creator_accept |
| Judges | Claude, plus a second model on the public rubric | Both judges on the same prompt and examples; content_fit in its own pass on reduced cards |
| Cold profile | — | Every arm also run with the creator's declared categories blanked (RQ4) |
| Outcome | B0 kept; V2a did not replicate | **CF2 replicated** (rules 1–2); HY is the deployment candidate |

## 3. Data

- **Campaigns:** 529 synthetic campaigns. Sample of **100** (seed 20261202): all 50 gold campaigns minus 3 that
  failed the spec's rules, so 47 gold, and the rest stratified by category. 13 replacements were logged (R01).
  **Split:** validation 40 (gold 20 / non-gold 20), test 60 (27 / 33), stratified by gold flag and category, frozen
  in P0. Objectives: validation AWARENESS 26 / SALES 14, test 45 / 15.
- **Creators:** 1,648 synthetic creator profiles with 155,607 posts. Per-post predictions come from the A+C1 NEW
  bundle v1.1 (run `new_bundles_20261129T150021Z_2b1b3364`): C1 for subcategory, tags, format and intent, with
  category taken subcategory-first; A for commercial intent and language. Post vectors are v1's base-e5 query
  vectors.
- **Eligibility:** production's 13 rules (with the R4 language mapping fix), then the budget filter. A creator is
  dropped when their floor rate is above the offer; a missing floor passes. Eligible pool per sampled campaign: min
  32, median 427, max 1,066.
- **Requirements:** derived by an LLM (Claude Code, guide v2.1) from each brief. Gold marks exist for 47 campaigns.
  Empty fields across the 100: subject tags 54, formats wanted 18, intents 18; formats not wanted were never
  derived.

## 4. Labels

- **Pools:** each campaign's union of the top 10 of B0, CF1, CF2 and HY in both conditions, filled at random to 20
  and capped at 25. That gives 912 validation pairs and 1,374 test pairs (R04).
- **Cards:** the full card is v2's card plus a "Brand's requirements" box. The reduced card for content_fit drops
  budget, rates, follower floor, places, deal and tier. A unit test checks that no model output, CA, score, rank or
  arm reaches either card.
- **Judges:**
  - Both judges use prompt `JUDGE_PROMPT_v3.md` (`4502a43f…`) and the private examples (`2416ad4d…`).
  - Judge A ran in fresh Claude Code sessions of at most 27 cards, with 5 % of pairs repeated in another batch.
  - Judge B is ChatGPT, given the same prompt and examples, with batches imported all or nothing.
- **Drift** (Judge A repeats; quadratic kappa):

  | Split | content_fit | brand_overall | creator_accept |
  |---|---|---|---|
  | Validation (n = 46) | 0.964 | 0.906 | 0.889 |
  | Test (n = 69) | 0.909 | 0.887 | 0.912 |

- **Rating distributions on test (1→5):**

  | Question | Judge A | Judge B |
  |---|---|---|
  | content_fit | 202 / 328 / 314 / 403 / 127 | 142 / 280 / 328 / 430 / 194 |
  | brand_overall | 214 / 372 / 414 / 339 / 35 | 105 / 427 / 538 / 256 / 48 |
  | creator_accept | 222 / 411 / 294 / 306 / 141 | 168 / 444 / 340 / 265 / 157 |

- **Budget-blindness check:** the content card shows no budget, but the raw brief can state amounts. Changing every
  rupee amount ×10 or ×0.1 moved Judge A's content_fit by 0.10 on average (threshold 0.2; passed, R05).
- **Human mini set:** not given, so there is no human comparison in v3 (see §17).

## 5. Arms

All arms are scored on the same eligible pool and ranked in the harness order: creators passing the creator gate
first, then Sr high first. Sr is the harmonic mean of Sb (brand side) and Sc (creator side).

| Arm | Brand side Sb | Creator side Sc |
|---|---|---|
| B0 | production scoring-v2, per objective (AWARENESS: category_fit 0.290, budget_fit 0.574, engagement 0.085, content_fit 0.050; SALES: budget_fit 0.649, category_fit 0.174, content_fit 0.145, engagement 0.033) | category_pref 0.30, pay_fit 0.30, deal_model_fit 0.15, workload_fit 0.10, rules / values / brand_pref 0.05 each |
| CF1 | 0.65 CA + 0.15 category_fit + 0.10 RQ + 0.10 budget_fit | 0.45 DA + 0.35 AFF + 0.20 OTHER |
| **CF2** | **0.75 CA + 0.15 category_fit + 0.10 RQ** | as CF1 |
| HY | 0.65 × B0's Sb (its weights rescaled to sum 1) + 0.35 CA | B0's |
| CF1−FI | CF1 with format and intent removed from CA (RQ2) | as CF1 |
| CF1−NC | CF1 with commercial removed from CA (descriptive, R03) | as CF1 |
| CF2−NP | CF2 with a no-posts creator's CA set to the pool's lowest CA among creators with posts (descriptive, R07) | as CF2 |

**Content alignment (CA):** the weighted mean of the components present, renormalised; 0.5 when none is present.

| Component | Weight | What it measures |
|---|---|---|
| sub | 0.30 | share of the creator's posts whose subcategory is one the campaign wants |
| best_post | 0.25 | mean of the creator's 3 highest cosines between post vectors and the requirement-text vector, as a within-pool percentile |
| format | 0.15 | share of posts in a wanted format minus the share in an unwanted one |
| intent | 0.10 | share of posts whose intent is wanted |
| commercial | 0.10 | share of posts whose commercial intent is wanted |
| tags | 0.10 | share of posts with a wanted subject tag |

- **Shrinkage:** every share is shrunk toward 0.5 with e(n) = min(1, n / 10).
- **Other terms:**
  - RQ = mean(reach_fit, engagement).
  - AFF = category_pref.
  - OTHER = mean(deal_model_fit, rules_fit, workload_fit).
  - DA = min(1, offered / ask), with offered = the rate cap, else the campaign budget; ask = production's
    price_check; missing → 0.5.

## 6. Gates

| Gate | Rule | Result |
|---|---|---|
| Gate 1 (P0) | campaign has ≥ 1 declared category and ≥ 1 derived subcategory | all 100 sampled pass (29 of 529 fail overall) |
| Gate 2 (P2) | sub and best_post coverage ≥ 80 % of pool pairs | **passed**: 97.9 % each (format and intent 80.7 %, tags 46.1 %, none present 2.1 %) |
| Gate 3 (P3-B, RQ8) | content_fit kappa Judge A vs B ≥ 0.6 on the check set | **passed**: 0.861 [0.804, 0.904] |

## 7. Validation results (P4 + P5, R06)

**Validation (40 campaigns): NDCG@10, B0 value and gain vs B0 [95 % CI], Judge A / Judge B**

| Arm | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| B0 | normal | 0.550 / 0.553 | 0.562 / 0.586 | 0.583 / 0.555 |
| B0 | cold | 0.493 / 0.513 | 0.512 / 0.551 | 0.621 / 0.607 |
| CF1 | normal | +0.204 [+0.143, +0.267] / +0.200 [+0.149, +0.255] | +0.119 [+0.065, +0.175] / +0.097 [+0.033, +0.161] | +0.006 [-0.060, +0.075] / +0.005 [-0.070, +0.086] |
| CF1 | cold | +0.241 [+0.172, +0.311] / +0.220 [+0.158, +0.285] | +0.151 [+0.096, +0.204] / +0.119 [+0.063, +0.177] | -0.044 [-0.115, +0.032] / -0.053 [-0.136, +0.033] |
| CF2 | normal | +0.214 [+0.150, +0.276] / +0.211 [+0.161, +0.267] | +0.120 [+0.064, +0.176] / +0.093 [+0.027, +0.156] | +0.001 [-0.070, +0.074] / -0.002 [-0.078, +0.082] |
| CF2 | cold | +0.241 [+0.168, +0.316] / +0.217 [+0.151, +0.287] | +0.131 [+0.071, +0.193] / +0.105 [+0.043, +0.171] | -0.063 [-0.140, +0.018] / -0.070 [-0.157, +0.019] |
| HY | normal | +0.175 [+0.120, +0.235] / +0.173 [+0.129, +0.222] | +0.102 [+0.054, +0.149] / +0.106 [+0.051, +0.160] | +0.100 [+0.050, +0.154] / +0.090 [+0.028, +0.156] |
| HY | cold | +0.215 [+0.155, +0.275] / +0.201 [+0.145, +0.256] | +0.136 [+0.088, +0.183] / +0.127 [+0.076, +0.181] | +0.061 [-0.005, +0.126] / +0.046 [-0.033, +0.126] |
| CF1-FI | normal | +0.224 [+0.160, +0.288] / +0.213 [+0.157, +0.271] | +0.134 [+0.077, +0.192] / +0.117 [+0.059, +0.172] | +0.023 [-0.039, +0.083] / +0.022 [-0.046, +0.095] |
| CF1-FI | cold | +0.269 [+0.197, +0.343] / +0.237 [+0.176, +0.304] | +0.170 [+0.110, +0.230] / +0.142 [+0.087, +0.196] | -0.024 [-0.091, +0.047] / -0.037 [-0.117, +0.043] |
| CF1-NC | normal | +0.215 [+0.155, +0.277] / +0.205 [+0.157, +0.261] | +0.124 [+0.072, +0.177] / +0.104 [+0.040, +0.166] | +0.016 [-0.050, +0.085] / +0.022 [-0.055, +0.105] |
| CF1-NC | cold | +0.246 [+0.178, +0.313] / +0.223 [+0.164, +0.284] | +0.150 [+0.096, +0.203] / +0.122 [+0.068, +0.178] | -0.028 [-0.098, +0.046] / -0.038 [-0.123, +0.049] |
**Secondary metrics, CF2 vs B0, normal condition, validation (B0 → arm, Judge A / Judge B)**

| Metric | content_fit | brand_overall | creator_accept |
|---|---|---|---|
| P@5 (share rated ≥ 4) | 0.34 → 0.62 / 0.39 → 0.65 | 0.28 → 0.36 / 0.28 → 0.36 | 0.39 → 0.41 / 0.32 → 0.35 |
| mean rating of top 3 | 3.05 → 3.61 / 3.23 → 3.80 | 2.87 → 3.14 / 2.94 → 3.22 | 3.11 → 3.16 / 3.02 → 3.10 |
| rank of best-rated creator | 6.78 → 3.38 / 6.50 → 2.45 | 6.60 → 4.75 / 5.75 → 5.10 | 6.00 → 5.22 / 4.83 → 5.72 |
**CF2 vs B0 by campaign group, validation: NDCG@10 gain, Judge A / Judge B**

| Group | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| gold | normal | +0.283 [+0.195, +0.368] / +0.257 [+0.188, +0.326] | +0.170 [+0.093, +0.256] / +0.134 [+0.057, +0.208] | -0.016 [-0.115, +0.081] / -0.007 [-0.108, +0.093] |
| gold | cold | +0.262 [+0.159, +0.364] / +0.229 [+0.134, +0.322] | +0.134 [+0.038, +0.223] / +0.110 [+0.023, +0.193] | -0.088 [-0.186, +0.017] / -0.103 [-0.206, +0.010] |
| non-gold | normal | +0.144 [+0.056, +0.235] / +0.166 [+0.081, +0.251] | +0.070 [-0.001, +0.139] / +0.051 [-0.050, +0.151] | +0.019 [-0.084, +0.124] / +0.003 [-0.117, +0.132] |
| non-gold | cold | +0.221 [+0.122, +0.328] / +0.205 [+0.107, +0.301] | +0.129 [+0.055, +0.208] / +0.101 [+0.007, +0.185] | -0.038 [-0.151, +0.085] / -0.036 [-0.166, +0.095] |
| AWARENESS | normal | +0.271 [+0.198, +0.341] / +0.235 [+0.170, +0.301] | +0.156 [+0.091, +0.223] / +0.109 [+0.029, +0.189] | +0.007 [-0.067, +0.080] / +0.018 [-0.082, +0.123] |
| AWARENESS | cold | +0.315 [+0.237, +0.391] / +0.257 [+0.173, +0.336] | +0.178 [+0.111, +0.242] / +0.128 [+0.051, +0.206] | -0.075 [-0.160, +0.011] / -0.064 [-0.172, +0.049] |
| SALES | normal | +0.107 [-0.002, +0.216] / +0.167 [+0.074, +0.257] | +0.052 [-0.043, +0.138] / +0.063 [-0.052, +0.173] | -0.010 [-0.165, +0.143] / -0.039 [-0.162, +0.100] |
| SALES | cold | +0.105 [+0.001, +0.235] / +0.143 [+0.047, +0.245] | +0.045 [-0.054, +0.152] / +0.065 [-0.043, +0.161] | -0.039 [-0.186, +0.128] / -0.080 [-0.215, +0.064] |
**HY vs B0 by campaign group, validation: NDCG@10 gain, Judge A / Judge B**

| Group | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| gold | normal | +0.250 [+0.169, +0.330] / +0.218 [+0.153, +0.284] | +0.147 [+0.078, +0.221] / +0.143 [+0.076, +0.210] | +0.105 [+0.036, +0.176] / +0.106 [+0.019, +0.193] |
| gold | cold | +0.247 [+0.157, +0.338] / +0.207 [+0.120, +0.290] | +0.137 [+0.055, +0.218] / +0.125 [+0.044, +0.206] | +0.042 [-0.054, +0.140] / +0.025 [-0.084, +0.136] |
| non-gold | normal | +0.100 [+0.037, +0.178] / +0.129 [+0.070, +0.200] | +0.057 [+0.003, +0.114] / +0.069 [-0.013, +0.147] | +0.095 [+0.018, +0.175] / +0.075 [-0.015, +0.182] |
| non-gold | cold | +0.182 [+0.108, +0.263] / +0.194 [+0.125, +0.266] | +0.134 [+0.082, +0.187] / +0.129 [+0.064, +0.199] | +0.079 [-0.004, +0.177] / +0.067 [-0.034, +0.183] |
| AWARENESS | normal | +0.213 [+0.146, +0.282] / +0.192 [+0.136, +0.250] | +0.124 [+0.066, +0.185] / +0.118 [+0.049, +0.190] | +0.100 [+0.047, +0.155] / +0.100 [+0.021, +0.181] |
| AWARENESS | cold | +0.283 [+0.212, +0.351] / +0.246 [+0.177, +0.314] | +0.179 [+0.124, +0.233] / +0.148 [+0.075, +0.223] | +0.060 [-0.019, +0.137] / +0.053 [-0.046, +0.152] |
| SALES | normal | +0.105 [+0.010, +0.209] / +0.138 [+0.068, +0.216] | +0.061 [-0.014, +0.136] / +0.083 [+0.002, +0.163] | +0.100 [-0.006, +0.205] / +0.073 [-0.022, +0.186] |
| SALES | cold | +0.088 [+0.019, +0.168] / +0.116 [+0.051, +0.190] | +0.055 [-0.024, +0.129] / +0.088 [+0.020, +0.150] | +0.062 [-0.053, +0.193] / +0.034 [-0.074, +0.167] |

**Selection.** CF1, CF2 and HY each pass rules 1–5 with both judges. CF2 has the largest Judge A content_fit gain
(+0.2136 vs CF1 +0.2039, outside the 0.005 tie band), so **CF2 is selected**. Selection record
`config/matching_v3_selection_record.json`, SHA-256 `293159b9…a1fc`.

## 8. Test results (P7, R09): the one-time run

There was one run (`p7b_20261202T132450Z`), with nothing changed after it. The code first reproduced every P4 + P5
number on validation.

**Test (60 campaigns): NDCG@10, B0 value and gain vs B0 [95 % CI], Judge A / Judge B**

| Arm | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| B0 | normal | 0.571 / 0.575 | 0.571 / 0.629 | 0.611 / 0.608 |
| B0 | cold | 0.478 / 0.495 | 0.504 / 0.572 | 0.606 / 0.608 |
| CF2 | normal | +0.177 [+0.107, +0.243] / +0.140 [+0.081, +0.203] | +0.123 [+0.062, +0.185] / +0.037 [-0.017, +0.095] | -0.054 [-0.112, +0.008] / -0.058 [-0.120, +0.012] |
| CF2 | cold | +0.252 [+0.187, +0.311] / +0.203 [+0.143, +0.260] | +0.165 [+0.106, +0.221] / +0.077 [+0.022, +0.135] | -0.048 [-0.110, +0.019] / -0.052 [-0.120, +0.021] |
| HY | normal | +0.158 [+0.107, +0.209] / +0.123 [+0.080, +0.169] | +0.090 [+0.045, +0.136] / +0.072 [+0.030, +0.115] | +0.092 [+0.047, +0.140] / +0.071 [+0.023, +0.123] |
| HY | cold | +0.220 [+0.169, +0.269] / +0.183 [+0.134, +0.233] | +0.145 [+0.098, +0.190] / +0.108 [+0.066, +0.152] | +0.093 [+0.040, +0.146] / +0.080 [+0.028, +0.134] |
| CF1 | normal | +0.171 [+0.101, +0.237] / +0.134 [+0.075, +0.198] | +0.115 [+0.057, +0.175] / +0.038 [-0.016, +0.093] | -0.042 [-0.100, +0.018] / -0.046 [-0.106, +0.020] |
| CF1 | cold | +0.238 [+0.173, +0.297] / +0.195 [+0.135, +0.252] | +0.159 [+0.100, +0.214] / +0.080 [+0.025, +0.138] | -0.030 [-0.090, +0.035] / -0.040 [-0.107, +0.029] |
| CF2-NP | normal | +0.204 [+0.144, +0.265] / +0.166 [+0.112, +0.226] | +0.148 [+0.096, +0.203] / +0.052 [-0.000, +0.107] | -0.069 [-0.125, -0.007] / -0.060 [-0.119, +0.005] |
| CF2-NP | cold | +0.276 [+0.216, +0.333] / +0.227 [+0.168, +0.283] | +0.194 [+0.140, +0.245] / +0.092 [+0.039, +0.147] | -0.058 [-0.119, +0.005] / -0.054 [-0.118, +0.015] |
**Secondary metrics, CF2 vs B0, normal condition, test (B0 → arm, Judge A / Judge B)**

| Metric | content_fit | brand_overall | creator_accept |
|---|---|---|---|
| P@5 (share rated ≥ 4) | 0.40 → 0.61 / 0.49 → 0.66 | 0.30 → 0.41 / 0.27 → 0.31 | 0.37 → 0.36 / 0.36 → 0.35 |
| mean rating of top 3 | 3.17 → 3.72 / 3.44 → 3.91 | 2.91 → 3.26 / 3.02 → 3.24 | 3.03 → 2.96 / 3.10 → 3.01 |
| rank of best-rated creator | 5.52 → 3.13 / 5.38 → 3.32 | 6.33 → 4.28 / 5.72 → 5.88 | 4.42 → 5.65 / 5.02 → 5.57 |
**CF2 vs B0 by campaign group, test: NDCG@10 gain, Judge A / Judge B**

| Group | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| gold | normal | +0.243 [+0.172, +0.314] / +0.186 [+0.116, +0.260] | +0.148 [+0.066, +0.236] / +0.030 [-0.040, +0.102] | -0.100 [-0.186, -0.011] / -0.102 [-0.190, -0.007] |
| gold | cold | +0.309 [+0.216, +0.401] / +0.245 [+0.155, +0.338] | +0.173 [+0.093, +0.256] / +0.030 [-0.048, +0.103] | -0.099 [-0.189, -0.009] / -0.095 [-0.200, +0.014] |
| non-gold | normal | +0.123 [+0.013, +0.226] / +0.102 [+0.008, +0.187] | +0.103 [+0.013, +0.182] / +0.043 [-0.038, +0.124] | -0.017 [-0.090, +0.059] / -0.021 [-0.101, +0.065] |
| non-gold | cold | +0.204 [+0.122, +0.284] / +0.168 [+0.088, +0.244] | +0.159 [+0.069, +0.240] / +0.115 [+0.033, +0.197] | -0.006 [-0.093, +0.085] / -0.018 [-0.104, +0.068] |
| AWARENESS | normal | +0.217 [+0.144, +0.286] / +0.168 [+0.099, +0.238] | +0.163 [+0.105, +0.227] / +0.064 [+0.007, +0.122] | -0.063 [-0.124, +0.003] / -0.043 [-0.110, +0.025] |
| AWARENESS | cold | +0.310 [+0.244, +0.374] / +0.256 [+0.188, +0.320] | +0.227 [+0.169, +0.280] / +0.121 [+0.062, +0.178] | -0.035 [-0.099, +0.035] / -0.018 [-0.089, +0.055] |
| SALES | normal | +0.057 [-0.109, +0.200] / +0.056 [-0.064, +0.166] | +0.003 [-0.129, +0.134] / -0.043 [-0.153, +0.080] | -0.026 [-0.172, +0.102] / -0.103 [-0.235, +0.050] |
| SALES | cold | +0.076 [-0.045, +0.190] / +0.045 [-0.071, +0.156] | -0.020 [-0.140, +0.105] / -0.057 [-0.176, +0.069] | -0.087 [-0.235, +0.077] / -0.155 [-0.312, +0.016] |
**HY vs B0 by campaign group, test: NDCG@10 gain, Judge A / Judge B**

| Group | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| gold | normal | +0.198 [+0.146, +0.251] / +0.163 [+0.109, +0.216] | +0.114 [+0.050, +0.182] / +0.072 [+0.029, +0.118] | +0.082 [+0.029, +0.133] / +0.054 [-0.018, +0.123] |
| gold | cold | +0.266 [+0.192, +0.341] / +0.226 [+0.155, +0.304] | +0.159 [+0.101, +0.219] / +0.090 [+0.041, +0.141] | +0.104 [+0.038, +0.170] / +0.081 [+0.001, +0.159] |
| non-gold | normal | +0.126 [+0.048, +0.206] / +0.090 [+0.026, +0.153] | +0.070 [+0.012, +0.129] / +0.072 [+0.006, +0.138] | +0.101 [+0.033, +0.171] / +0.085 [+0.024, +0.151] |
| non-gold | cold | +0.182 [+0.112, +0.251] / +0.147 [+0.077, +0.212] | +0.133 [+0.064, +0.205] / +0.123 [+0.057, +0.193] | +0.085 [+0.009, +0.163] / +0.080 [+0.009, +0.151] |
| AWARENESS | normal | +0.170 [+0.120, +0.226] / +0.126 [+0.077, +0.178] | +0.104 [+0.058, +0.154] / +0.081 [+0.036, +0.124] | +0.075 [+0.033, +0.126] / +0.077 [+0.029, +0.130] |
| AWARENESS | cold | +0.249 [+0.194, +0.309] / +0.205 [+0.148, +0.266] | +0.176 [+0.127, +0.226] / +0.130 [+0.081, +0.175] | +0.102 [+0.054, +0.157] / +0.100 [+0.048, +0.155] |
| SALES | normal | +0.122 [+0.007, +0.235] / +0.113 [+0.032, +0.199] | +0.048 [-0.050, +0.148] / +0.044 [-0.038, +0.145] | +0.143 [+0.033, +0.248] / +0.054 [-0.064, +0.181] |
| SALES | cold | +0.133 [+0.051, +0.219] / +0.116 [+0.025, +0.203] | +0.049 [-0.030, +0.147] / +0.045 [-0.040, +0.142] | +0.067 [-0.075, +0.193] / +0.019 [-0.120, +0.156] |
**CF2-NP vs B0 by campaign group, test: NDCG@10 gain, Judge A / Judge B**

| Group | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| gold | normal | +0.274 [+0.206, +0.338] / +0.212 [+0.145, +0.284] | +0.174 [+0.099, +0.251] / +0.048 [-0.019, +0.117] | -0.100 [-0.186, -0.010] / -0.097 [-0.187, -0.001] |
| gold | cold | +0.343 [+0.250, +0.434] / +0.275 [+0.183, +0.367] | +0.209 [+0.131, +0.283] / +0.052 [-0.022, +0.124] | -0.086 [-0.167, +0.001] / -0.085 [-0.185, +0.019] |
| non-gold | normal | +0.146 [+0.053, +0.234] / +0.128 [+0.039, +0.211] | +0.127 [+0.057, +0.196] / +0.055 [-0.023, +0.132] | -0.043 [-0.115, +0.030] / -0.030 [-0.104, +0.048] |
| non-gold | cold | +0.221 [+0.145, +0.294] / +0.187 [+0.107, +0.262] | +0.181 [+0.099, +0.254] / +0.125 [+0.045, +0.204] | -0.035 [-0.117, +0.055] / -0.029 [-0.111, +0.056] |
| AWARENESS | normal | +0.229 [+0.159, +0.296] / +0.180 [+0.113, +0.250] | +0.170 [+0.112, +0.232] / +0.068 [+0.011, +0.126] | -0.078 [-0.135, -0.009] / -0.054 [-0.118, +0.011] |
| AWARENESS | cold | +0.326 [+0.258, +0.392] / +0.271 [+0.204, +0.336] | +0.242 [+0.186, +0.295] / +0.128 [+0.069, +0.182] | -0.044 [-0.107, +0.029] / -0.028 [-0.094, +0.044] |
| SALES | normal | +0.129 [+0.008, +0.250] / +0.122 [+0.024, +0.220] | +0.082 [-0.008, +0.175] / +0.004 [-0.106, +0.120] | -0.041 [-0.181, +0.082] / -0.079 [-0.218, +0.075] |
| SALES | cold | +0.125 [+0.018, +0.225] / +0.092 [-0.029, +0.206] | +0.048 [-0.067, +0.155] / -0.016 [-0.138, +0.108] | -0.099 [-0.224, +0.036] / -0.133 [-0.286, +0.035] |
**CF2−NP vs CF2, test, NDCG@10 difference, Judge A / Judge B**

| Group | Condition | content_fit | brand_overall | creator_accept |
|---|---|---|---|---|
| all | normal | +0.027 [+0.007, +0.054] / +0.026 [+0.006, +0.054] | +0.025 [+0.004, +0.056] / +0.014 [+0.002, +0.031] | -0.015 [-0.039, +0.002] / -0.002 [-0.022, +0.010] |
| all | cold | +0.024 [+0.009, +0.047] / +0.024 [+0.009, +0.046] | +0.028 [+0.009, +0.056] / +0.015 [+0.003, +0.032] | -0.010 [-0.039, +0.011] / -0.002 [-0.026, +0.014] |
| gold | normal | +0.031 [+0.006, +0.064] / +0.025 [+0.004, +0.052] | +0.026 [+0.004, +0.060] / +0.018 [+0.001, +0.042] | -0.001 [-0.014, +0.012] / +0.006 [-0.002, +0.016] |
| gold | cold | +0.034 [+0.012, +0.059] / +0.029 [+0.010, +0.050] | +0.036 [+0.012, +0.064] / +0.022 [+0.001, +0.046] | +0.013 [-0.003, +0.031] / +0.010 [-0.003, +0.026] |
| non-gold | normal | +0.024 [+0.000, +0.067] / +0.027 [+0.000, +0.073] | +0.024 [+0.000, +0.069] / +0.012 [+0.000, +0.033] | -0.026 [-0.065, +0.000] / -0.009 [-0.041, +0.013] |
| non-gold | cold | +0.017 [+0.000, +0.047] / +0.019 [+0.000, +0.053] | +0.022 [+0.000, +0.062] / +0.010 [-0.001, +0.031] | -0.029 [-0.076, +0.003] / -0.011 [-0.050, +0.016] |
| AWARENESS | normal | +0.012 [+0.002, +0.028] / +0.013 [+0.001, +0.029] | +0.007 [+0.001, +0.014] / +0.004 [-0.001, +0.009] | -0.015 [-0.036, -0.001] / -0.011 [-0.032, +0.000] |
| AWARENESS | cold | +0.016 [+0.004, +0.031] / +0.016 [+0.005, +0.029] | +0.015 [+0.005, +0.029] / +0.007 [-0.002, +0.019] | -0.009 [-0.039, +0.011] / -0.010 [-0.036, +0.008] |
| SALES | normal | +0.072 [+0.006, +0.165] / +0.066 [+0.005, +0.159] | +0.080 [+0.004, +0.190] / +0.047 [+0.003, +0.106] | -0.015 [-0.075, +0.024] / +0.024 [+0.002, +0.052] |
| SALES | cold | +0.050 [+0.000, +0.120] / +0.047 [+0.000, +0.121] | +0.068 [+0.000, +0.160] / +0.041 [+0.000, +0.090] | -0.012 [-0.075, +0.033] / +0.022 [+0.000, +0.052] |
**Rules on test (descriptive for every arm but CF2; rule 4 = rules 1-3 for both judges)**

| Arm | Judge | Rule 1 | Rule 2 | Rule 3 | Rule 5 | Significant source drops |
|---|---|---|---|---|---|---|
| CF2 | A | pass | pass | **fail** | pass | gold:creator_accept |
| CF2 | B | pass | pass | **fail** | pass | gold:creator_accept |
| HY | A | pass | pass | pass | pass | none |
| HY | B | pass | pass | pass | pass | none |
| CF1 | A | pass | pass | pass | pass | none |
| CF1 | B | pass | pass | pass | pass | none |
| CF2-NP | A | pass | **fail** | **fail** | pass | gold:creator_accept |
| CF2-NP | B | pass | pass | **fail** | pass | gold:creator_accept |

**Verdict (spec section 10).** Rules 1 and 2 hold on test for Judge A, so **CF2 replicated**. The creator_accept
part of rule 2 holds narrowly: its CI upper bound is +0.008. Judge B's rules 1 and 2 also hold. Rule 3 is not part
of the verdict, but it fails for CF2 with both judges on the gold campaigns' creator_accept.

## 9. Research questions

| RQ | Answer |
|---|---|
| **RQ1**: does content-first (CF1) beat B0 on content fit without losing overall? | **Yes on content fit, no loss on brand_overall, flat to slightly negative on creator_accept.** Validation content_fit +0.204 / +0.200, brand_overall +0.119 / +0.097, creator_accept +0.006 / +0.005. Test (descriptive): +0.171 / +0.134, +0.115 / +0.038, −0.042 / −0.046 (CIs include 0). |
| **RQ2**: do format and intent add value? | **No.** CF1 − CF1−FI on validation: content_fit −0.020 [−0.042, +0.000] / −0.013, brand_overall −0.015 / −0.020: removing them is, if anything, slightly better. In CF2's drop-one (§12), format slightly hurts (removing it +0.017 Judge A) and intent is neutral. |
| **RQ3**: budget as filter only (CF2) vs filter + tie-breaker (CF1)? | **No difference in the normal condition**: brand_overall +0.000 / −0.005, creator_accept −0.005 / −0.006 (CF2 − CF1, validation). In the cold condition the tie-breaker helps a little: CF2 − CF1 creator_accept −0.019 [−0.034, −0.005]. On test, side by side (not a paired test): creator_accept CF2 −0.054 vs CF1 −0.042 against B0. |
| **RQ4**: is CF1's gain over B0 at least doubled in the cold profile? | **No.** Validation content_fit gain cold +0.241 vs normal +0.204 (×1.18; difference +0.037 [−0.028, +0.104]) Judge A, ×1.10 Judge B. On test: ×1.39 (CF1) and ×1.42 (CF2), Judge A. Content-first loses less when categories are missing (B0 −0.057, CF1 −0.020 content_fit on validation), but its gain is not doubled. |
| **RQ8**: do the two judges agree on content fit? | **Yes.** content_fit quadratic kappa 0.861 (check set), 0.862 (validation), 0.849 (test). brand_overall agrees least (0.70–0.73). |

**Judge A vs Judge B (quadratic kappa [95 % CI], exact agreement)**

| Question | Check set (n = 100) | Validation (n = 912) | Test (n = 1,374) |
|---|---|---|---|
| content_fit | 0.861 [0.804, 0.904], 0.58 | 0.862 [0.845, 0.877], 0.63 | 0.849 [0.835, 0.862], 0.58 |
| brand_overall | 0.716 [0.618, 0.790], 0.50 | 0.704 [0.673, 0.735], 0.53 | 0.732 [0.708, 0.756], 0.54 |
| creator_accept | 0.876 [0.825, 0.915], 0.64 | 0.816 [0.791, 0.840], 0.60 | 0.833 [0.815, 0.849], 0.58 |

**Other pre-registered checks (validation):**
- **Commercial ablation** (CF1 − CF1−NC): content_fit −0.012 [−0.025, −0.000], creator_accept −0.010 [−0.018,
  −0.002] (Judge A). The commercial component slightly hurts: it measures how often a creator posts sponsored
  content, and it is near 0 for almost everyone (pair mean 0.045).
- **Gold check:** CF1 with gold vs derived requirements on the 20 gold validation campaigns gives content_fit
  −0.009 [−0.076, +0.053] (A) and −0.018 (B). Top 10 shared 7.0 of 10. Derived requirements rank as well as gold
  ones.

## 10. R07 descriptive comparisons on test

- **HY vs B0:** content_fit +0.158 / +0.123 and brand_overall +0.090 / +0.072. creator_accept is **+0.092 [+0.047,
  +0.140] / +0.071 [+0.023, +0.123]**, the only arm that raises it, in both conditions. HY passes rules 1–5 on test
  with both judges and has no significant drop in any group. SALES: content_fit +0.122 / +0.113, CI above 0.
- **CF2−NP:**
  - 606 test pool pairs in 27 campaigns have no posts. CF2 puts 26 of them into its test top 10s; CF2−NP puts 0.
  - Against CF2: content_fit +0.027 [+0.007, +0.054] / +0.026 and brand_overall +0.025 / +0.014 (CIs above 0).
    creator_accept is unchanged (−0.015 / −0.002). The effect is largest in SALES (content_fit +0.072 / +0.066).
  - Against B0 it fails rule 2 for Judge A (creator_accept −0.069 [−0.125, −0.007]), because it keeps CF2's creator
    side.
- **CF1 vs B0:** content_fit +0.171 / +0.134, brand_overall +0.115 / +0.038, creator_accept −0.042 / −0.046. CF1
  passes rules 1–5 on test.

## 11. Validation → test shrinkage (CF2)

**CF2 gain vs B0, validation → test, NDCG@10 (Judge A / Judge B)**

| Question | Condition | Judge A | Judge B |
|---|---|---|---|
| content_fit | normal | +0.214 → +0.177 | +0.211 → +0.140 |
| brand_overall | normal | +0.120 → +0.123 | +0.093 → +0.037 |
| creator_accept | normal | +0.001 → -0.054 | -0.002 → -0.058 |
| content_fit | cold | +0.241 → +0.252 | +0.217 → +0.203 |
| brand_overall | cold | +0.131 → +0.165 | +0.105 → +0.077 |
| creator_accept | cold | -0.063 → -0.048 | -0.070 → -0.052 |

- **content_fit** shrank in the normal condition: by 17 % for Judge A and 34 % for Judge B. It did not shrink in the
  cold condition.
- **brand_overall** held for Judge A and fell to a CI that includes 0 for Judge B.
- **creator_accept** moved from neutral to slightly negative.

Validation chose CF2 over CF1 by 0.0097. That is well inside sampling noise, and some shrinkage is expected for the
selected arm (winner's curse).

## 12. Which dimensions matter in CF2 (descriptive, validation only)

How CF2 uses **category** and **subcategory**:
- **Category, twice:**
  - **Eligibility:** no rule filters on the campaign's category. R6 fails a creator only when the campaign's
    category is one they block, and Gate 1 requires the campaign to have a declared category.
  - **Brand side:** **category_fit** has weight 0.15. It is the graded taxonomy overlap between the campaign's
    category plus preferred categories and the creator's *declared* profile categories.
- **Category on the creator side:** AFF = category_pref (0.35 of Sc).
- **Subcategory:** only through CA's **sub** component, the share of the creator's *posts* whose predicted
  subcategory is wanted. Its effective weight in Sb is 0.75 × 0.30 = 0.225.
- **The cold condition** blanks the declared categories. category_fit then becomes 0.5 for everyone, while sub
  still works from the posts.

**Drop-one terms of CF2 (validation, normal): NDCG@10 change vs CF2 [95 % CI], Judge A / Judge B; top-10 overlap with CF2 (mean shared of 10)**

| Dropped | content_fit | brand_overall | creator_accept | Top-10 shared | Labelled share of top 10 |
|---|---|---|---|---|---|
| sub | -0.085 [-0.132, -0.040] / -0.082 [-0.124, -0.042] | -0.035 [-0.073, +0.000] / -0.040 [-0.073, -0.009] | -0.012 [-0.045, +0.023] / -0.004 [-0.039, +0.034] | 6.3 | 0.77 |
| best_post | -0.044 [-0.083, -0.011] / -0.044 [-0.081, -0.012] | -0.056 [-0.088, -0.029] / -0.054 [-0.086, -0.023] | -0.040 [-0.067, -0.014] / -0.029 [-0.058, -0.002] | 7.5 | 0.83 |
| format | +0.017 [+0.002, +0.034] / +0.009 [-0.009, +0.026] | +0.006 [-0.010, +0.021] / +0.019 [+0.005, +0.034] | +0.009 [-0.008, +0.029] / +0.013 [-0.007, +0.032] | 8.9 | 0.96 |
| intent | -0.002 [-0.025, +0.015] / -0.007 [-0.030, +0.011] | -0.005 [-0.026, +0.012] / -0.001 [-0.020, +0.013] | -0.007 [-0.018, +0.004] / -0.001 [-0.016, +0.014] | 9.2 | 0.97 |
| commercial | +0.015 [+0.004, +0.028] / +0.004 [-0.008, +0.016] | +0.003 [-0.010, +0.018] / +0.012 [+0.002, +0.022] | +0.010 [-0.000, +0.022] / +0.017 [+0.003, +0.032] | 9.4 | 0.97 |
| tags | -0.007 [-0.019, +0.005] / -0.006 [-0.017, +0.002] | -0.004 [-0.012, +0.005] / -0.009 [-0.018, +0.000] | -0.006 [-0.013, +0.000] / -0.008 [-0.018, +0.002] | 9.4 | 0.97 |
| category_fit | -0.038 [-0.065, -0.013] / -0.041 [-0.069, -0.018] | -0.049 [-0.076, -0.023] / -0.034 [-0.061, -0.010] | -0.039 [-0.061, -0.019] / -0.025 [-0.047, -0.006] | 8.5 | 0.95 |
| RQ | -0.008 [-0.029, +0.012] / -0.014 [-0.033, +0.004] | -0.019 [-0.035, -0.006] / -0.007 [-0.024, +0.010] | +0.022 [+0.002, +0.044] / +0.029 [+0.011, +0.049] | 8.8 | 0.93 |
**Share of the within-campaign variance of Sb (validation, mean over campaigns)**

| CF2 term | Nominal weight in Sb | Variance share |
|---|---|---|
| best_post | 0.75 × 0.25 | 0.356 |
| category_fit | 0.15 | 0.232 |
| sub | 0.75 × 0.30 | 0.142 |
| no_evidence | 0.75 × 0.5 (CA by rule) | 0.122 |
| format | 0.75 × 0.15 | 0.057 |
| intent | 0.75 × 0.10 | 0.044 |
| RQ | 0.10 | 0.025 |
| tags | 0.75 × 0.10 | 0.014 |
| commercial | 0.75 × 0.10 | 0.007 |

| B0 term | Weight AWARENESS / SALES | Variance share AWARENESS / SALES |
|---|---|---|
| category_fit | 0.290 / 0.173 | 0.656 / 0.498 |
| budget_fit | 0.574 / 0.649 | 0.264 / 0.413 |
| content_fit | 0.050 / 0.144 | 0.016 / 0.074 |
| engagement | 0.085 / 0.033 | 0.064 / 0.016 |
| reach_fit | 0.000 / 0.000 | 0.000 / 0.000 |

- **Subcategory from posts matters most for content fit.** Dropping sub costs −0.085 / −0.082 content_fit and
  changes the top 10 most (6.3 of 10 shared). Dropping category_fit costs −0.038 / −0.041.
- **Category_fit matters more for the other two questions.** Dropping it costs −0.049 / −0.034 brand_overall and
  −0.039 / −0.025 creator_accept; dropping sub costs −0.035 / −0.040 and −0.012 / −0.004.
- **The two are complements, not substitutes.** Keep both.
- **best_post** carries the most variance (36 %). It is the only term whose removal hurts all three questions for
  both judges.
- **format** and **commercial** slightly hurt (removing either raises content_fit for Judge A); **intent** and
  **tags** are neutral.
- **RQ** helps brand_overall a little for Judge A, but costs creator_accept.
- **"No evidence"** (the 0.5 given to creators with no posts) carries 12 % of Sb's variance: the no-posts fix
  addresses a real source of ranking noise.
- **Compared with B0:** B0's brand side is mostly category_fit (66 % of variance in AWARENESS) and budget_fit
  (26 %; 41 % in SALES). Its content_fit is nearly inert (2–7 %).
- **Caveat:** each drop-one variant's top 10 is only partly labelled (77–97 %), because the pools were built from
  the four main arms.

## 13. Worked examples (validation; no ids, no text)

1. **CF1 moved a creator up and the judges agreed.** A skincare moisturiser campaign; the creator posts honest
   skincare reviews and multi-week product tests. They moved from B0 rank 68 to CF1 rank 3. Both judges gave
   content_fit 5 and creator_accept 5. brand_overall was 3, because the creator is below the follower minimum and
   outside the target region. Both are soft facts for eligibility (R07), so the creator was eligible.
2. **CF1 moved a creator up wrongly.** A wellness-drink SALES campaign; the creator is a yoga and fitness profile
   with **no posts**, so CA was 0.5 by rule. They moved from B0 rank 96 to CF1 rank 2. Both judges gave content_fit
   2, because nothing shows the content the brand wants. This is the case CF2−NP fixes.
3. **Budget decided the order.** A smart-wearable setup campaign; the creator is a tech reviewer who posts
   unboxings. They were at B0 rank 119, CF2 rank 2 and CF1 rank 5: in CF1, the budget tie-breaker (budget_fit 0.56)
   and DA (0.85) pushed them down. Both judges gave content_fit 5 and brand_overall 5 / 4, but creator_accept 2: the
   creator takes paid deals only, the deal is affiliate, and their rate is above the cap.

## 14. Recommendation

- **Confirmatory:** CF2 replicated under the pre-registered verdict (rules 1–2, Judge A, supported by Judge B).
  - On test it fails rule 3: gold campaigns' creator_accept drops significantly.
  - Its creator_accept gain is negative on test with both judges, and its CI upper bound only just clears 0.
- **Deployment candidate: HY + the no-posts fix, for AWARENESS campaigns first.**
  - HY passes rules 1–5 on validation and on test with both judges, and it raises creator_accept (test +0.092 /
    +0.071).
  - It keeps B0's brand side (including budget_fit) at 0.65 and its creator side, so it changes the least that
    people already see.
  - The no-posts fix gave +0.027 content_fit over CF2 on test, and the same logic applies to HY's CA.
  - The evidence for HY on test is **descriptive** (declared in R07 before the test labels existed), not
    confirmatory.
  - HY + no-posts as one arm was never scored. Its first shadow run must report the same metrics.
  - **SALES is unproven:** 15 test campaigns. CF2's SALES gain has a CI that includes 0; HY's SALES content_fit is
    above 0, but its brand_overall CI includes 0.
- **Why CF's creator side (DA) does worse than production's pay_fit for creator_accept:**
  - **Evidence:** the three arms that use DA (CF1, CF2, CF2−NP) have creator_accept gains of about 0 or below. HY,
    with B0's creator side, gains about +0.09. The mechanism below is an interpretation; no arm isolated DA against
    pay_fit.
  - **Money enters B0 twice:** budget_fit is 57–65 % of B0's brand weights (26–41 % of Sb's variance), and pay_fit
    is 30 % of Sc. HY keeps both. CF2 removes budget_fit from Sb entirely, so money reaches the ranking only through
    Sc, which the harmonic mean dilutes once a creator passes the gate.
  - **DA is a coarser signal than pay_fit:**
    - It saturates at 1 for 54 % of pairs, so it does not separate affordable creators.
    - It is missing, and set to 0.5, for 34 %: 14 campaigns have no offer, plus pairs with no rate-card ask.
    - It ignores the brand's stretch band. pay_fit uses budget_stretch_v2: 1 at or under budget, 0.5 at the limit,
      0 beyond.
    - "offered" falls back to the whole campaign budget when there is no per-creator cap.
  - **DA's weight also differs:** 0.45 of Sc, against pay_fit's 0.30. With DA, 72.9 % of pool pairs pass the gate,
    against 85.9 % with B0's creator side (R03).
- **Not recommended now:** CF1 or CF2 as the live scorer (the creator_accept risk); format and commercial components
  in CA (no value); learning weights from AI labels.

## 15. What we learned

- **Posts tell you what a creator makes better than their declared profile does.**
  - Subcategory shares from posts and post-to-requirement similarity are the two strongest content signals.
  - Content-first ranking gains +0.13 to +0.28 content_fit NDCG@10 over B0 on test, and more when the profile
    categories are missing.
- **Content fit is not the whole decision.** A ranking that maximises content fit can lower the chance the creator
  accepts. The money signal has to stay strong somewhere, as in B0 and HY.
- **A neutral default is not neutral when it beats the median.** The pool's median CA is about 0.19, so CA = 0.5 for
  creators with no posts lifted them above most real evidence.
- **Two judges from different model families agree well on content fit** (kappa 0.85–0.86) and less on the overall
  brand view (0.70–0.73).
- **Validation-selected effects shrink on test** (17–34 % here). One frozen test run and pre-declared descriptive
  comparisons kept that visible.

## 16. Limits

- **Synthetic data:** creators, posts and campaigns are all synthetic. Real creators may differ in posting mix,
  rates and acceptance.
- **Requirements came from an LLM:** they were derived from briefs by Claude Code. The gold check (47 campaigns)
  shows similar ranking quality, but the gold marks come from one person.
- **AI judges only:** there are no human labels and no outcomes. The human mini set was not done.
- **Shared view:** CA and the judges both see the derived requirements (the "Brand's requirements" box on the
  cards). Agreement between CA and the judges is therefore partly built in, and gains may be overstated against
  judgements made from the raw brief alone.
- **Small SALES sample:** 15 test campaigns and 14 validation campaigns, so SALES results are imprecise.
- **One snapshot:** post dates, rates and availability are frozen at one point in time, and no slates or
  diversity were measured.
- **Source definition:** rule 3's "source" is the gold flag, chosen by the owner in P4+P5 (R07), because v2's label
  sets do not exist for v3.

## 17. Deferred

- **RQ5, real creators:** re-run on real, consented creator data once it exists.
- **RQ6, slates:** diversity and coverage of a shortlist, not only pair quality.
- **RQ7, LLM parser vs the rule reader:** derive the seven fields in production (brief parser) and compare with the
  guide v2.1 annotation.
- **Matching v3.1, human labels from the team:**
  - **Labels:** about 100 check-set pairs plus about 100 test pairs, two team members each, on the same Rule H page
    and rubric.
  - **Agreement:** report human–human agreement and human–judge agreement per question.
  - **Ranking:** check whether the arm ranking (B0 < HY ≈ CF2 on content_fit; HY best on creator_accept) holds on
    human labels.
  - **Exclusions:** exclude the 10 validation campaigns shown in the B0-vs-CF2 viewer, because the owner has seen
    their rankings and ratings.

## Files

- `DECISIONS_matching_v3.md` (R01–R10), `PREREGISTRATION_v3.md`, `config/matching_v3_preregistration.json`
  (v2 `95172621…2e72`), `config/matching_v3_selection_record.json` (`293159b9…a1fc`).
- `HANDOFF_matching_v3.md`, `OUTCOME_LOGGING_SPEC.md`, `monastery_matching_snapshot_v3.json`.
- Code: `backend/app/ml/training/matching_v3/`, `backend/scripts/matching_v3.py`.
- Private runs: `p2_20261201T191347Z` (arms), `p45_20261202T051233Z` (validation), `p7b_20261202T132450Z` (test,
  `p7b_result.json` `f178d831…4423`), `p8_dimensions_20261202T133407Z` (§12).
