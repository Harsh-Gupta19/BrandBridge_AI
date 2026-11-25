# Matching v3.1 — final test plan (pre-registered)

Written on 2026-11-26, **before any run on the test split**. The test split is run once, by
`scripts/evaluate_matching.py --final-test`, which follows this plan and nothing else. There is
no re-run with changed code, weights or variants.

## Why a plan first

Train and validation are AI labels (`pairs-v4-ai-train`, `pairs-v4-ai-val`), rated with the same
rubric by the same AI rater. Validation therefore measures agreement with the AI rater. Only the
test split, rated by people, measures agreement with people. On validation the learned weights
beat the hand weights, but about 60 % of that gain depends on a larger `deal_model_fit`, which
follows the rater's own deal-type rule on partly synthetic card deal types. The test run decides,
under the rule below, written down before the numbers exist.

## Data

- **Split:** `pair_labels.ml_split = 'test'`. The harness refuses the run if any label's split
  differs from its campaign's brand split, if an AI label is on test, if a human label is outside
  test, or if a source spans two splits.
- **Labels (human):** `pairs-v1-human`, ratings averaged per (campaign, creator) pair. Where a pair
  has a `pairs-v2-human-adj` label, that label overrides the pair's `pairs-v1-human` ratings
  (averaged if a pair has several adjudicated rows).
- **`pairs-v2-rubric`:** evaluated with the same variants and reported in its own section. Never
  mixed into the human labels and never used for the decision.
- **Facts:** loaded as of the run, the same eligibility-v4 and `PairEngine` as validation, the
  shared reach / engagement pool of Phase 7. A labelled pair that eligibility-v4 excludes has no
  score and is ranked last. Nothing is written to `match_scores`.

## Variants

Exactly three decide:

| Variant | Weights |
|---|---|
| **E5** | hand weights, `scoring-v1` (as configured in `backend/app/core/matching/config/`) |
| **E5b-brand** | learned brand side from the candidate, hand creator side |
| **E5b** | all learned: the candidate `scoring-v2.yaml` |

All three rank by Sr (harmonic combination) with eligibility-v4 and the creator-side gate on.

The candidate is `.local/evidence/matching_v3/phase9/scoring-v2.yaml` with SHA-256
`357ddee470144ea313da0fa4274598e91974f928117f6cf7fa7cd53695bab511`. The harness refuses a file
with any other SHA-256.

Baselines for context only (never adopted): **E1** popularity without rules, **E2** rules +
popularity, **E3** rules + profile cosine.

## Metrics

- **Primary:** mutual NDCG@5 (gain 2^r − 1 on min(brand rating, creator rating)) per campaign;
  the mean over campaigns with a bootstrap 95 % CI over campaigns, 1,000 resamples, seed
  20261126 (as on validation). Campaigns where the metric is undefined (no gain) are left out and
  counted.
- **Secondary:** brand NDCG@5, creator NDCG@5, one-sided mismatch@5, exposure@5 by follower band,
  each with the same bootstrap where it applies. The expected NDCG of a random order is reported
  next to them.
- **Differences:** each learned variant minus E5, per campaign, with a paired bootstrap 95 % CI
  (the same campaigns drawn for both).

## Decision rule

- A learned variant is adopted **only if** its difference vs E5 on the primary metric has a 95 % CI
  above 0.
- If both E5b-brand and E5b qualify, **E5b-brand** is preferred.
- Otherwise the hand weights stay (`scoring-v1`).
- Adoption still needs Harshit's approval (candidate → active, with `approved_by` /
  `approved_at`); rule thresholds and R5 are never changed by this test.

## Exclusions report

From eligibility-v4 on the test pairs: how many human positives (rating ≥ 2) are EXCLUDED, for
the brand side, the creator side and mutual, by rule, with **R5 (budget)** and **R8 (followers)**
shown separately. No threshold change follows automatically; it is Harshit's decision.

## Running it (once, after Harshit says "final test")

Harshit runs it himself, with `DATABASE_URL` set to the LOCAL COPY by his env helper:

```
cd backend
python -m scripts.evaluate_matching --split test --final-test \
  --learned ../.local/evidence/matching_v3/phase9/scoring-v2.yaml \
  --learned-sha 357ddee470144ea313da0fa4274598e91974f928117f6cf7fa7cd53695bab511
```

The harness writes a `final_test_started_*.json` marker before scoring and
`evaluation_test_*.json` at the end (in `.local/evidence/matching_v3/phase9/`); while either
exists it refuses another final test. The report records this plan's SHA-256. No database rows
are written unless `--apply` is added and the phrase is typed by a person.
