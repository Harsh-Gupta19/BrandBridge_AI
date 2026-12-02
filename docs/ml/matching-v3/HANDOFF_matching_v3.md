# Matching v3: handoff

For **Harshit** (matching code) and **Manjusha** (deployments and database writes). This is the short, practical
version of `final_report.md`. Every result is measured against two AI judges, not people; see the report's limits.

## What to build, in one paragraph

Production keeps B0 today. The candidate to add is **scoring-v3 = HY + the no-posts fix**: 65 % of today's brand
side plus 35 % content alignment (CA) from the creator's posts, with today's creator side unchanged.
- It passed every pre-registered rule on validation and on test with both judges.
- It is the only tested arm that also raised creator_accept.
- On test it beat B0 on content fit by +0.158 NDCG@10 (Judge A) and +0.123 (Judge B).

It goes live behind a flag, runs in shadow next to B0, and then switches for **AWARENESS campaigns only**. SALES
stays on B0 until there is more evidence.

## Phase 1: fixes that need no new data (Harshit)

| Id | What | Where | Change |
|---|---|---|---|
| D1 | R4 compares the campaign's ISO language codes with the content summary's language *groups*. With content on, about 97 % of eligible pairs would go to REVIEW (v1). | `app/services/eligibility_v4.py` `rule_language` (the `shares` branch) | Map the wanted ISO codes to groups before summing shares: `en` → english + hinglish, `hi` → hindi + hinglish, regional codes → other_indian_languages_and_dialects (the approved M36 map). Put the map in production config (e.g. `app/core/taxonomy/`); do **not** import `app.ml.training.*`. Add tests. |
| D2 | `creator_hard_boundary_cap` (0.2) is configured and validated, but no code reads it | `app/core/matching/config.py`, `scoring-v2.yaml`, `app/services/pair_engine.py` | Apply the pay cap in `PairEngine` as documented, or remove the setting. Decide with the team; add a test either way. |
| No-posts | A creator with no usable posts gets CA = 0.5 by rule, above the pool median of about 0.19. Such creators took 20 of CF2's 400 validation top-10 slots, with judge content_fit about 1.1–1.5. | new pure function (scoring module, phase 4) | **CA for a creator with no CA component present = the lowest CA among the creators *with* posts in the same campaign's eligible pool**; 0.5 only when no one in the pool has posts. Write it and its tests now; it is used in phase 4. If content signals are switched on before phase 4, treat a missing content_fit the same way rather than with the 0.5 prior. |

## Phase 2: content model generation (Manjusha deploys, Harshit checks)

v3 used the **NEW bundle v1.1 (A + C1)** predictions from run `new_bundles_20261129T150021Z_2b1b3364`:
- **C1** for subcategory, subject tags, editorial format and intent;
- **category** from the subcategory first (S2: category = the parent of the predicted subcategory);
- **A** for commercial intent and language.

**Production today stores the OLD runtimes** (Output01 AC, Output02, Output03). The NEW bundle is not registered.

1. **Reconcile the category source.**
   - The two integration documents disagree: `integration_notes.md` says "A category + C1"; `switching_model_versions.md`
     says "C1 alone, category = parent of subcategory".
   - v3 was validated on the second. Re-predict a fixed sample of posts with the bundle as it will be deployed and
     compare against run `new_bundles_20261129T150021Z_2b1b3364`. Labels and abstain flags must match 100 %.
   - Record which category source is deployed.
2. **Register** the three bundles as `candidate` model versions (`app/services/content_models.py`) with their
   manifests and hashes. Check the LoRA merge or `peft` and Python parity, as the integration checklist says.
3. **Post vectors.** CA's best_post needs a vector for every post with a caption:
   - pinned base e5 `fd1525a9`, role `query`, 128 tokens, normalised;
   - stored in `content_item_embeddings`.
   Either run the worker with `--store-vectors`, or add the separate embedding step. That step needs its own
   `model_versions` task, which means a migration widening `ck_model_task`. Check on a sample that the vectors equal
   the ones v3 used (the v1 base-e5 query vectors).
4. **Backfill.** Score **every** post with the new generation (not only new posts), then rebuild summaries and
   clusters.
5. **Activate the three content tasks together**, in one transaction with typed approval, as
   `switching_model_versions.md` §1 and §5 describe. Matching ignores a creator whose summary mixes generations.

**Warning:** activating content models also switches content on inside B0 (content_fit, R4 shares, clusters), so B0
itself changes. v3's B0 and HY were measured with content **off**. Either keep B0's content_fit term off in
scoring-v3's B0 part (as in v3), or re-check B0 on the new distributions first. Do not do both silently.

## Phase 3: campaign requirements (Manjusha migrates, Harshit codes)

**Migration 0025** (after `0024_caption_prose_groups`; take the next free number if main has moved on) on `campaign_requirements`. Columns only, all additive,
with a working `downgrade` that drops them:

| Column | Type | Default |
|---|---|---|
| `subcategories` | `text[]` NOT NULL | `{}` |
| `subject_tags` | `text[]` NOT NULL | `{}` |
| `formats_wanted` | `text[]` NOT NULL | `{}` |
| `formats_not_wanted` | `text[]` NOT NULL | `{}` |
| `intents` | `text[]` NOT NULL | `{}` |
| `commercial_intents` | `text[]` NOT NULL | `{}` |
| `language_groups` | `text[]` NOT NULL | `{}` |
| `requirement_text` | `text` | NULL |
| `requirement_text_hash` | `varchar(64)` | NULL |
| `requirement_embedding` | `vector(384)` | NULL |
| `requirement_encoder_revision` | `varchar(64)` | NULL |

The categories already exist (`category`, `preferred_categories`). Test up → down → up on a local Postgres, keep the
models identical (autogenerate shows no difference), and update `tests/unit/test_migration_contract.py`.

**Parser** (`app/services/brief_parse.py` and its `campaign_parser_v1` output schema):
- Extend it to suggest the seven fields as **taxonomy ids**, with a confidence and the source words per field.
- Code validates every id against `brandbridge_taxonomy.json` and drops unknown ids.
- The brand applies or ignores each suggestion on D08, and only the D08 confirmation writes
  (`app/services/campaign.py`).
- An empty field is fine: CA leaves that component out.
- Derived fields ranked as well as gold ones (gold check), so confirmation is for trust, not accuracy.

**Requirement text and vector:**
- **Text:** v2's arm C template with all seven dimensions in words, as `matching_v3/requirements.py` builds it.
- **Vector:** encoded with the v1 search recipe (`e5-search-400token-normalized-mean-v1`), **query** role, pinned
  encoder.
- **When:** written on confirmation and on every requirement change (`search_refresh.py` or a small new step),
  together with the hash and the encoder revision.

**Backfill** existing campaigns:
- Run the parser and store the result as suggestions, with provenance in `extraction_confidence`. Those values
  apply when the brand confirms, or in bulk if the team decides the derived fields may be used unconfirmed (v3 used
  them unconfirmed).
- Then encode the requirement texts.

## Phase 4: scoring-v3 behind a flag (Harshit; Manjusha switches)

**Formulas, exactly as validated:**

```
CA (per creator x campaign; posts = the creator's posts with a COMPLETED Output01 row of the active generation)
  dimension values per post: the top value with confidence > 0 (formats: the highest-confidence format)
  n_d = posts counting in dimension d; e(n) = min(1, n / 10); shrink(x) = e*x + (1 - e)*0.5; n_d = 0 -> missing
  sub        = shrink( sum q*[subcategory in W_sub] / sum q )              W_sub = campaign subcategories
  intent     = shrink( sum q*[intent in W_int] / sum q )                   q = the value's confidence
  commercial = shrink( sum q*[commercial in W_com] / sum q )               (organic posts count too)
  format     = shrink( clip(share_wanted - share_not_wanted, 0, 1) )      confidence-weighted, top format
  tags       = shrink( share of tagged posts with >= 1 tag in W_tags )     n = posts with any tag; unweighted
  best_post  = percentile, within the campaign's eligible pool, of mean(top-3 cosine(post vector, requirement
               vector)); >= 3 posts with vectors, else missing; fewer than 5 values in the pool -> missing
  a component whose campaign field is empty is left out
  CA = sum w_k*c_k / sum w_k over present components; w = sub .30, best_post .25, format .15, intent .10,
       commercial .10, tags .10
  no component present -> CA = min CA over the pool's creators with >= 1 component present (0.5 if none)   [no-posts fix]

Sb_v3 = 0.65 * ( sum_f w[obj][f] * x_f / sum_f w[obj][f] ) + 0.35 * CA     w = scoring-v2 brand_side, B0's features
Sc_v3 = scoring-v2 creator_side, unchanged (category_pref .30, pay_fit .30, deal_model_fit .15, workload_fit .10,
        rules_fit / values_fit / brand_pref .05)
Sr    = harmonic(Sb_v3, Sc_v3) as scoring-v2's combine; creator gate Sc >= 0.5, unchanged; rules and R5 unchanged
```

**Feature mapping** (the v3 harness feature names are production's own): category_fit, reach_fit, engagement,
budget_fit, content_fit (B0's brand side, as today); category_pref, pay_fit, deal_model_fit, workload_fit,
rules_fit, values_fit, brand_pref (creator side, as today).

**Files to change:**
- `app/core/matching/config/scoring-v3.yaml` (new; `brand_side` = scoring-v2's, plus `hybrid: {b0_share: 0.65,
  ca_share: 0.35, objectives: [AWARENESS]}` and the CA weights);
- `app/core/matching/config.py` (schema for the new keys);
- `app/services/matching_config.py` (selection, flag);
- `app/services/pair_scoring.py` (load the posts' current predictions and vectors per creator and the campaign's
  requirement vector, with a fixed number of queries);
- `app/services/pair_engine.py` (CA feature, HY brand side, no-posts rule);
- `app/services/content_signals.py` (per-post dimension values);
- `app/services/discovery.py` and `app/services/match_explanation.py` (store CA and its components as evidence;
  explain "posts like this brief");
- tests for each.

**Rollout:**
1. **Shadow:** compute B0 (live) and scoring-v3 for the same pairs and store both in `match_scores`, with the arm
   recorded (see `OUTCOME_LOGGING_SPEC.md`). Compare the top-10 overlap, the pool and gate shares, and the number of
   no-posts creators in the top 10. The first shadow report must also re-run v3's validation metrics for this exact
   arm, because "HY + no-posts" as one arm was never scored.
2. **Switch AWARENESS campaigns only**, with typed approval like `scripts/match_ranker.py`. SALES and other
   objectives stay on B0.
3. Keep B0 one switch away (no re-scoring needed to roll back).

## What NOT to change

- **Eligibility and the gate:** the 13 eligibility rules (other than D1), R5, the creator gate (0.5) and the harmonic
  combination.
- **The creator side:** do not use v3's DA (deal attractiveness). It underperformed pay_fit on creator_accept.
- **Weights:** no weights learned from AI labels. Do not drop or reweight CA components on the strength of v3's
  descriptive drop-one: format and commercial looked slightly harmful and intent and tags neutral, but the validated
  arm uses all six; changing them needs a new experiment.
- **Code boundaries:** production must not import `app.ml.training.*`; copy the small pure pieces (CA formulas, M36
  map) into production modules with tests.
- **Model generations:** never mix them for one creator, and never activate content models without the phase 2
  check.
- **Outputs:** no API, log or explanation shows raw post text, handles or tokens beyond what the product shows today.

## Files

- `final_report.md`, `DECISIONS_matching_v3.md` (R01–R10), `OUTCOME_LOGGING_SPEC.md`,
  `monastery_matching_snapshot_v3.json`.
- Reference code (experiment, do not import): `backend/app/ml/training/matching_v3/content_alignment.py`, `arms.py`,
  `requirements.py`, `p7.py` (no-posts rule).
