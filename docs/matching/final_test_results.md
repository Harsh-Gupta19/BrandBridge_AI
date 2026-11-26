# Matching v3.1 — final test results and the adopted weights

The test split was run once on 2026-11-25 (19:01 UTC), on the LOCAL COPY, exactly as written in
[`final_test_plan.md`](final_test_plan.md) (SHA-256
`61f24fabc6d0f5b53f0b56e4b6524808cb0bf0a63e660270c015e85b5fe238f9`). The result file
`final_test.json` (kept in `.local/evidence/matching_v3/phase9/`, not in git) has SHA-256
`a5368f5ce8a4214a9b3166d36b02767d5294c22b979ee4145521fa07ec43e66d`.

## Data

Human test labels: 596 pairs on 50 campaigns (514 pairs from `pairs-v1-human`, averaged per pair;
82 where `pairs-v2-human-adj` overrides). Positives (rating ≥ 2): 142 brand, 156 creator, 112
mutual. Every campaign has 9–20 labelled pairs, so @5 is a real top 5. This is the only
measurement of agreement with people; validation (AI labels) measures agreement with the AI rater.

## Results

Mean over campaigns with a bootstrap 95 % CI (1,000 resamples over campaigns, seed 20261126).

| Variant | Mutual NDCG@5 (primary) | Brand NDCG@5 | Creator NDCG@5 | Mismatch@5 |
|---|---|---|---|---|
| Random order (expected) | 0.477 [0.441, 0.511] | 0.498 [0.461, 0.533] | 0.514 [0.479, 0.545] | – |
| E1 popularity (context) | 0.379 [0.312, 0.439] | 0.409 [0.336, 0.483] | 0.469 [0.404, 0.528] | 0.092 [0.048, 0.144] |
| E2 rules + popularity (context) | 0.501 [0.439, 0.559] | 0.541 [0.469, 0.609] | 0.569 [0.509, 0.628] | 0.108 [0.060, 0.160] |
| E3 rules + profile cosine (context) | 0.606 [0.543, 0.667] | 0.616 [0.550, 0.683] | 0.645 [0.581, 0.704] | 0.148 [0.092, 0.204] |
| **E5** hand weights (scoring-v1) | **0.630** [0.567, 0.693] | 0.624 [0.554, 0.696] | 0.645 [0.582, 0.706] | 0.132 [0.084, 0.184] |
| **E5b-brand** learned brand side, hand creator side | **0.652** [0.594, 0.709] | 0.650 [0.577, 0.721] | 0.668 [0.604, 0.734] | 0.124 [0.080, 0.172] |
| **E5b** all learned (scoring-v2-full) | **0.644** [0.584, 0.703] | 0.640 [0.569, 0.712] | 0.652 [0.586, 0.719] | 0.128 [0.080, 0.176] |

Differences vs E5 (paired bootstrap, the same campaigns drawn for both):

| Variant | Mutual NDCG@5 | Brand NDCG@5 | Creator NDCG@5 |
|---|---|---|---|
| E5b-brand | **+0.026 [+0.0001, +0.051]** | +0.023 [−0.002, +0.047] | +0.022 [−0.002, +0.045] |
| E5b | +0.016 [−0.012, +0.043] | +0.007 [−0.018, +0.032] | +0.013 [−0.010, +0.037] |

Exposure@5 (share of top-5 slots by follower band) is close across E5 and both learned variants;
both learned variants give micro and nano creators slightly more of the top 5 (micro 24–25 %, nano
17 %, against 22 % and 15 % for E5).

`pairs-v2-rubric` (507 pairs, rubric v2, no mutual positives) was reported separately and not used
for the decision: mutual NDCG@5 E5 0.930, E5b-brand 0.926, E5b 0.923 — no gain from the learned
weights on these labels.

## Decision under the plan's rule

The rule: adopt a learned variant only if its difference vs E5 on mutual NDCG@5 has a 95 % CI
above 0; if both qualify, prefer E5b-brand; otherwise keep scoring-v1.

- **E5b-brand qualifies and is adopted** — **borderline**: the CI's lower end is **+0.0001**. Its
  brand-side and creator-side gains alone are each just short of significance.
- **The full learned E5b is rejected** (CI includes 0). Its larger `deal_model_fit` (0.51 vs 0.15)
  learned the AI rater's deal-type rule on partly synthetic card deal types and does not carry
  over to people's labels. It stays only in `.local` as `scoring-v2-full.yaml` ("not adopted
  (final test)", SHA-256 `357ddee4…b511`).

The adopted file is [`backend/app/core/matching/config/scoring-v2.yaml`](../../backend/app/core/matching/config/scoring-v2.yaml),
SHA-256 `9f2c8675de31f8798da8127140c7d90c8cf5da9be4cc782c20e06017cb4b6bbd`: the candidate's
brand side plus scoring-v1's creator side, with a `learned_from` block (training data hash, n,
dates, plan and result hashes, the E5b-brand numbers). Rules, R5 and the gate are unchanged.

The engine uses scoring-v2 only while its `model_versions` row (task `match_ranker`) is active and
its SHA-256 matches the file; otherwise scoring-v1. Rollback = retire the active row
(`python -m scripts.match_ranker retire …`; registering and activating are in the same script,
each confirmed by a person typing the phrase).

## Notes on the adopted weights

- **reach_fit ≈ 0 for AWARENESS and SALES.** The learned brand side gives reach no weight (hand
  weights: 0.25 and 0.05). The AI raters gave follower count little weight; popularity alone
  ranked below a random order on both validation and test. LAUNCH and CONTENT had no training
  labels and keep their hand weights (LAUNCH still has reach 0.15).
- **budget_fit dominates the brand side** (0.57 AWARENESS, 0.65 SALES). Budget fit is a soft score;
  the budget rule R5 is unchanged.
- Validation (AI labels) favoured the full E5b; the human test did not. Future weight changes need
  new human labels, never the opened test set.

## Eligibility exclusions on human positives — future work

eligibility-v4 excludes some pairs that people rated as good. On the test pairs:

| | Brand | Creator | Mutual |
|---|---|---|---|
| Positives | 142 | 156 | 112 |
| Excluded | 24 (16.9 %) | 39 (25.0 %) | 18 (16.1 %) |
| by content type | 12 | 16 | 10 |
| by location | 12 | 14 | 9 |
| by availability | 13 | 14 | 9 |
| by platform | 0 | 5 | 0 |
| by **R5 budget** | 2 | 2 | 1 |
| by **R8 followers** | 0 | 13 | 0 |

(A pair can fail several rules.) **No threshold was changed.** These are recorded as future work:
check the content-type, location and availability rules against **new** labels; never tune on
the opened test set.
