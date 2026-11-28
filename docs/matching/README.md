# Matching v3.1 — how it works

Brands find creators for a campaign (Discover, E01–E05) and creators find campaigns (Opportunities,
B11–B12). Both directions use one engine and one stored set of scores. Everything below runs only
with `MATCHING_V2_ENABLED=true` (backend) and `VITE_MATCHING_V2_ENABLED=true` (frontend); with the
flags off the app behaves as before.

Design: [BrandBridge_Matching_Architecture_v3.1.md](BrandBridge_Matching_Architecture_v3.1.md).
Inputs (migration 0018, the split, deal models, labels): [0018_matching_inputs.md](0018_matching_inputs.md).
Operations: [RUNBOOK.md](RUNBOOK.md). Results: [TEST_REPORT.md](TEST_REPORT.md),
[final_test_results.md](final_test_results.md).

## The pipeline

```
confirmed campaign (D08) ─┐
                          ├─► eligibility-v4 (13 rules) ─► features ─► Sb, Sc ─► Sr ─► gate ─► stored set
discoverable creators ────┘     PASS / REVIEW / FAIL        (0–1 each)   weighted   harmonic   both directions
```

1. **Eligibility-v4** (`app/services/eligibility_v4.py`, `eligibility-v4.yaml`). Thirteen pure rules
   (location, platform, content type, language, budget R5, creator blocks, availability, followers
   R8, competitors, deal model, content rules, exclusivity, workload). All run for every pair.
   Any FAIL excludes the pair (an `eligibility_exclusions` row, shown on E03); REVIEW pairs are
   scored and flagged; information notes never become flags.
2. **Features** (`app/services/pair_engine.py`, pure). Brand side: content fit, category fit, reach,
   engagement, cluster engagement, authenticity, budget fit. Creator side: category preference, pay
   fit, deal model fit, content rules, values, workload, brand preference. A missing signal takes a
   neutral prior with confidence 0 (never re-weighted). Reach and engagement are percentiles in one
   shared pool: every discoverable creator's best account on the campaign's platforms.
3. **Scores.** Sb and Sc are weighted sums (weights per campaign objective on the brand side);
   Sr is their harmonic mean, so a pair must suit both sides. Creators below the creator-side gate
   (0.5) are badged on Discover and demoted on Opportunities.
4. **Weights.** `scoring-v1.yaml` (hand weights) or `scoring-v2.yaml` (adopted after the final test:
   learned brand side, hand creator side). The engine uses the **active** `match_ranker` row in
   `model_versions` (SHA-checked), else scoring-v1. Rollback = retire the active row.
5. **Stored set** (`app/services/discovery.py`). Generating a campaign scores every discoverable
   creator and replaces its set in one transaction (`match_scores` both directions,
   `match_evidence`, `eligibility_exclusions`), with a `run_id` and every config version and hash
   in `components.versions`. D08 confirm generates automatically (with a timeout); a creator's
   refresh rescores that creator against every live campaign; the batch `scripts/discovery generate-all`
   does all live campaigns. Reads never recompute: they report `stale` when inputs changed.

A pair gets the same Sb, Sc and Sr in both directions: same facts, same day, same pool.

## Screens and APIs

| Screen | API (behind the flag) |
|---|---|
| D08 deal terms, D09 counts | `PUT /campaigns/{id}` (confirm generates) |
| E01 recommended creators, filters | `GET /campaigns/{id}/recommendations` (`status`, `price_band`, `platform`) |
| E05 shortlist check | `POST /campaigns/{id}/shortlist/check` |
| E03 left out and flagged | `GET /campaigns/{id}/exclusions` |
| E02 / B12 why this match | `GET /matches/{campaign_id}/{creator_id}` (shaped by role) |
| B11 opportunities | `GET /creators/me/opportunities`, `POST /creators/me/opportunities/refresh` |
| B16 public brand page | `GET /brands/{brand_id}/public` |
| E01 regenerate | `POST /campaigns/{id}/recommendations/generate` |

## Labels and evaluation

Train and validation labels are AI ratings (`pairs-v4-ai-train`, `pairs-v4-ai-val`); the test labels
are people's (`pairs-v1-human`, `pairs-v2-human-adj`), used once in a pre-registered final test.
The harness (`scripts/evaluate_matching.py`) and the trainer (`scripts/train_matching_weights.py`)
use the same engine; see [final_test_plan.md](final_test_plan.md) and
[final_test_results.md](final_test_results.md).

## Not in v3.1 (later)

Content signals (best cluster, cluster engagement, intent) switch on only when the three content
models are active; values fit has no stored vector yet; the eligibility exclusions of human
positives (content type, location, availability) are to be checked against new labels.
The older stage-1 guide is kept as [legacy-eligibility-v3.md](legacy-eligibility-v3.md).
