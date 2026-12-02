# Content clusters and reciprocal scoring

How the content models' outputs reach matching: what is built on this branch and what is still to
build. Background: [../content_intelligence/ARCHITECTURE.md](../content_intelligence/ARCHITECTURE.md);
the eligibility rules that run first: [README.md](README.md).

## Built

| Piece | Where | What it does |
|---|---|---|
| Creator summary | `creator_profiles.content_analysis["output01"]`, `app/services/content_signals.py` | Category, language, commercial and intent shares (`intent_shares`, `intent_posts`; "unclear" left out), content areas, `sufficient_support`; stale reasons |
| Matching guard | `ContentSignalsService.matching_summary()` | Returns the summary only if every model it came from is active; otherwise matching treats the creator as having no summary |
| Content clusters | `creator_content_clusters`, `app/services/content_clusters.py`, `scripts/content_intelligence.py build-clusters --role passage\|query` | One centroid per content area (at most 4) with the pinned E5 encoder; role and encoder recorded; three exemplar posts each |
| Cluster lookup | `ContentIntelligenceRepository.cluster_similarities()` | Exact cosine of one campaign vector against the current Output01 clusters of the given eligible creators (no ANN needed: at most 4 per creator) |
| Category crosswalk | `app/ml/content/output01_crosswalk.json`, `crosswalk.py` | Output01 category ids ↔ the app's 12 category ids (one-to-many, gaps allowed) |
| Scoring functions | `app/ml/inference/reciprocal.py` (pure functions, unit-tested in `tests/unit/test_content_signals_v2.py`) | `semantic_fit`, `brand_side` (Sb), `authenticity`, `creator_side` (Sc), `reciprocal` (harmonic Sr), `passes_creator_gate` |

`semantic_fit` = 0.60 × best cluster (rescaled cosine 0.70–0.92 → 0–1, damped for a share under
40 %) + 0.25 × overall creator similarity + 0.15 × the creator's share of posts in the campaign's
categories. Sb blends ml, semantic, reach, engagement and budget by campaign objective
(`SCORING_PROFILES`; without an active ranker the ml weight is redistributed) and multiplies by an
authenticity factor from `sponsored_share` (1.0 up to 35 % sponsored, down to 0.7). Sc combines
category fit, pay fit, model match, values fit, workload fit and brand fit. Pay below the creator's minimum does not cap Sc. Measured 2 Dec 2026: capping would lower 33,854 of 242,295 pairs (14%), move 11,205 out of the top 200, 303 of 534 campaigns. Product decision pending. Sr is the harmonic mean; a campaign with Sc below 0.5 is not shown to the creator.
**Every weight is a hypothesis to validate on `pair_labels`.**

## Pair engine (Matching v3.1)

`app/services/pair_engine.py` scores one campaign–creator pair the same way for Discover,
Opportunities and evaluation: eligibility-v4 → features → Sb and Sc (weighted sums from
`app/core/matching/config/scoring-v1.yaml`, by objective) → harmonic Sr → gate. The contract stored
in `match_scores.components` is `app/schemas/matching.py`. A missing signal takes the prior 0.5
with confidence 0 and no weight moves.

| Side | Feature | How it is read |
|---|---|---|
| Brand | `content_fit` | Models active: 0.55 × best cluster (rescaled cosine, damped by share) + 0.20 × `profile_sim` + 0.15 × category share + 0.10 × `intent_fit`. Otherwise `profile_sim` alone |
| Brand | `category_fit` | Campaign and preferred categories vs her own, as taxonomy ids with `category_relatedness` |
| Brand | `reach_fit`, `engagement` | Percentiles within the shared pool (below); engagement within her follower band |
| Brand | `cluster_engagement`, `authenticity` | Best area's engagement lift; sponsored share. Models active only |
| Brand | `budget_fit` | `budget_stretch_v2` |
| Creator | `category_pref` | Best related value between the campaign category and her accepted words (`preference_crosswalk.json`) or her own categories |
| Creator | `pay_fit`, `deal_model_fit`, `rules_fit`, `workload_fit`, `brand_pref` | Pay curve; deal model in her preferences; R11 (PASS 1.0, REVIEW 0.5); room in her month; 1.0 (a blocked brand is excluded) |
| Creator | `values_fit` | Not available: no values vector is stored (prior, confidence 0) |

**The pool for `reach_fit` and `engagement` (Phase 7).** The percentiles are taken over every
*discoverable* creator's best account on the campaign's platforms, not over the creators the
eligibility rules keep. Reasons: (1) symmetry: a pair gets the same score from Discover (campaign →
creators) and from Opportunities (creator → campaigns), which would otherwise need a full
eligibility run for every live campaign on each creator refresh; (2) stability: a campaign's
requirements do not move the percentiles of the creators who pass; (3) cost: the pool is built
once per platform set. Each score records it in `components.versions.pool` (definition) and
`pool_size` (creators with a follower count on those platforms).

**`intent_fit` (Phase 6b, inside `content_fit`).** The campaign's wanted intents are the objective's
distribution in the `intent` block of `scoring-v1.yaml` (an unknown objective reads as AWARENESS).
Intent words in the brief (`intent.brief_words`: tutorial / how-to / recipe → teach; review /
unboxing / specs / comparison → inform; vlog / day in the life → share_experience; skit / comedy →
entertain; motivation → inspire; poll / giveaway / contest → engage), found by
`brief_reader.read_intents`, add 0.3 to their intent once each; the result is renormalised. Her
side is `intent_shares` from the Output01 summary, "unclear" left out. `intent_fit` = Σ min(wanted,
her share), in 0–1; fewer than 3 posts with an intent is missing. The intent ids are the shared
taxonomy file's. `components.content.intent` = `{used, wanted, words_found, creator_shares,
creator_posts, intent_fit, confidence, value, note}`. While any content model is a candidate it is
shown but never scored, so scores are unchanged.

**Activation steps.** After the content models are made active: `refresh-summaries --all` (fills
`intent_shares`; older summaries have none), then `build-clusters --role <chosen> --all`, then
regenerate matches. Details: [../content_intelligence/RUNBOOK.md](../content_intelligence/RUNBOOK.md),
"After activation".

**For Phase 8 (screens).** E02 gets an intent line from `components.content.intent` ("this campaign
wants mostly reviews; 70 % of her posts inform"), only when `used` is true. D08 can show "we read the
brief as …" from `words_found` and `wanted`.

**For Phase 9 (evaluation).** Ablation E5c: with and without `intent_fit` (weight 0.10 back into the
other three parts), on active models only; with candidate models the two runs are identical.

## Discovery API (Phase 7, behind `MATCHING_V2_ENABLED`)

`app/services/discovery.py` stores and serves matches; routes in `app/api/v1/endpoints/matching.py`
(Build Manual §6.4 names). Flag off: those routes are 404 and Opportunities / search behave as
before.

- **Generate on D08 confirm** runs inside the request with a timeout
  (`MATCHING_GENERATE_TIMEOUT_SECONDS`, default 10). Past it the confirmation stands and the
  campaign's set is cleared, so reads say `not_generated` until the brand generates. Move it to a
  background task once there are more than about 5,000 creators or a run takes more than 5 s
  (today: about 2 s for 1,381 creators).
- **Batch** when the flag is turned on: `python -m scripts.discovery generate-all [--campaign ID
  ...] [--apply]`. Dry run by default (counts only). For every live campaign it scores each pair
  once and writes both directions (the campaign ranking and the creators' Opportunities rows), one
  campaign per transaction with one `run_id`, then ranks each creator's rows. `--apply` needs the
  typed confirmation and refuses the LOCAL COPY; it is for throwaway copies and, after the final
  merge, Supabase (a person runs it).

## Still to build

- **Wiring:** the creator Opportunities service (`app/services/opportunity.py`, Mayank's) uses its
  own rule-based two-sided fit and harmonic ranking; it does not call `reciprocal.py`, the
  clusters or the summary yet. Connecting them, and storing the components used in
  `match_scores.components`, is a later step (with Mayank).
- **Cluster role:** choose `passage` or `query` on the pair labels (ROC-AUC, NDCG@5) before
  building clusters for every creator (Prompt 4 in
  [../content_intelligence/RUNBOOK.md](../content_intelligence/RUNBOOK.md)).
- **Search text:** add the summary's content areas and top subject tags to the creator search text
  and rebuild creator vectors once (Prompt 5, Mayank's files).
- **Two-level matching:** retrieve with eligibility and the overall creator vector, then re-rank the
  retrieved creators with `cluster_similarities` and the scoring functions.
- **Activation first:** none of this uses model outputs until the models are active (Prompt 3).
- **Crosswalk gaps:** four Output01 categories have no app id, `other` maps to none, and
  `education_and_finance` maps to both education and finance; gaming could come back through a
  subcategory-level crosswalk (`other__gaming`).
- **Learned ranker:** `model_versions` task `match_ranker` stays the slot for a trained ranker; until
  one is active, Sb runs without the ml weight.
