# HY matching (scoring-v3)

HY adds what a creator **posts** to how AWARENESS campaigns rank creators, on top of today's
scorer. It is **off by default** (`MATCHING_HY_ENABLED=false`). With the flag off, nothing in
matching changes.

The evidence comes from the Matching v3 experiment (branch `feature/content-understanding`,
`docs/ml/matching-v3/final_report.md`). On the 40 validation campaigns, HY + the no-posts rule, scored
as one arm, passed every pre-registered rule with both AI judges. NDCG@10 against today's scorer
(B0), normal condition, Claude judge / ChatGPT judge:

| Question | Change vs B0 |
|---|---|
| content fit | +0.190 / +0.182 |
| brand overall | +0.115 / +0.118 |
| creator would accept | +0.102 / +0.098 |

HY alone also passed every rule on the 60 one-time test campaigns. All of these labels come from AI
judges, not people, and the HY + no-posts numbers are descriptive.

## What it computes

For a campaign whose objective is in `hybrid.objectives` (AWARENESS):

```
Sb = 0.65 x (sum_f w[f] x feature_f) / sum_f w[f]  +  0.35 x CA
```

- **w:** scoring-v2's brand weights for the objective.
- **Features:** read with **content models off**. content_fit is the profile similarity; cluster
  engagement and authenticity take their priors. This holds even after content models are activated,
  because this is the B0 the experiment validated.
- **Unchanged from scoring-v2:** the creator side Sc, the 13 rules and R5, Sr = harmonic(Sb, Sc),
  and the 0.5 creator gate.
- **Other objectives** score exactly as scoring-v2.

### Content alignment (CA)

CA is computed in `app/services/content_alignment.py`, a port of the experiment's formula. Each
component is read from the creator's posts:

| Component | Weight | What it measures |
|---|---|---|
| sub | .30 | Confidence-weighted share of posts whose subcategory the campaign wants |
| best_post | .25 | Mean of the 3 highest cosines between post vectors and the requirement vector, as a within-pool percentile |
| format | .15 | Share of posts in a wanted format minus the share in an unwanted one |
| intent | .10 | Share of posts with a wanted intent |
| commercial | .10 | Share of posts with a wanted commercial intent |
| tags | .10 | Share of tagged posts with at least one wanted tag |

- **Shrinkage:** every share is pulled toward 0.5 when a creator has fewer than 10 posts:
  e(n) = min(1, n / 10).
- **Empty campaign fields:** a component whose campaign field is empty drops out, and the
  remaining weights are renormalised.
- **No-posts rule:** a creator with no component present gets the **lowest CA among the pool's
  creators with posts**, not 0.5. This is the experiment's no-posts fix.
- **The pool is always the campaign's whole eligible pool.** Single-creator rescoring, ranked search
  and Opportunities use the same pool, so a pair scores the same whichever way it is asked.

CA reads only the predictions of the content models the experiment validated:
`output01-bundle-v1.1@29276c590fae` and `commercial_intent-bundle-v1.1@02d4c414dd92`. The
output01 bundle is C1 alone, with category taken from the parent of C1's subcategory (S2). While
those two models are not active, or while a campaign has no content requirements, the campaign
scores as scoring-v2, and the reason is stored in `components.content.hy`.

## Campaign content requirements

Migration `0024_campaign_content_reqs` adds seven fields to `campaign_requirements`, all lists of
taxonomy ids: `subcategories`, `subject_tags`, `formats_wanted`, `formats_not_wanted`, `intents`,
`commercial_intents`, `language_groups`. It also adds the requirement text, its SHA-256, its vector
and the encoder revision. They come from two sources:

- **Existing campaigns:** their guide-v2.1 annotations, the values the experiment validated,
  imported with `scripts/backfill_campaign_requirements.py`.
- **New and app-created campaigns:** `campaign_parser_v2`, on D08 confirmation, when
  `CAMPAIGN_CONTENT_REQUIREMENTS_ENABLED` is on. It runs before matches are generated and never
  undoes a confirmation. campaign_parser_v1 is unchanged.

The source is recorded in `extraction_confidence["content"]`. The requirement text uses the
experiment's template and is encoded with the pinned e5 search recipe in the query role. On the
experiment's 100 campaigns, the production fields and texts equal the experiment's (100/100).

## Turning it on

Each step is done by the person named. Nothing here runs automatically.

1. **Apply migration `0024_campaign_content_reqs`** (Manjusha). It is additive and was tested
   up → down → up.
2. **Activate the v1.1 content models** with `scripts/ops/switch_content_models` (see
   `docs/ml/content-understanding/SHADOW_RUNBOOK.md`). Every post must have its v1.1 rows.
3. **Make sure post vectors exist.** These are query vectors of the pinned encoder in
   `content_item_embeddings`. The v1.1 worker stores none; the earlier Output01 worker does, with
   `CONTENT_STORE_POST_VECTORS`.
4. **Backfill the campaign requirements:**
   `python -m scripts.backfill_campaign_requirements --annotations <run folder>`. Run the dry run
   first, then `--apply`. It needs the search model for the vectors.
5. **Turn on new campaigns' requirements:** `CAMPAIGN_CONTENT_REQUIREMENTS_ENABLED=true`, which also
   needs `AI_CHAINS_ENABLED`.
6. **Check readiness:**
   `python -m scripts.matching_hy_readiness --pools 20 --compare-parser <run folder>`. It must be
   ready, and parser_v2's agreement with the annotations must be judged acceptable.
7. **Add a per-campaign CA cache (required, not in this PR).** Compute CA in generate and
   generate-all, and have live scoring read it. Without it, HY adds about 2.8 s to every live
   single-pair score: measured read-only on bb-local-db over 10 campaigns, the full-pool
   eligibility pass CA needs took 2.8 s median (3.4 s max), against 0.6 s for today's single-pair
   score. Live scoring should fall back to scoring-v2 when the cache is missing.
8. **Turn on HY:** `MATCHING_HY_ENABLED=true` while scoring-v2 is the active match_ranker. Then run
   the nightly matching job. To roll back, set the flag to false; no re-scoring is needed.

## Not included (separate work)

- **The per-campaign CA cache** (step 7). It must be in place before the flag is turned on.

- **D2**, the unused creator pay cap. It changes every scorer and goes in its own PR.
- **SALES and the other objectives.** The experiment could not show a gain for SALES.
- **Frontend labels** for the new `content_alignment` feature in the score breakdown.
- **Outcome logging**, which will replace AI labels
  (`docs/ml/matching-v3/OUTCOME_LOGGING_SPEC.md` on the research branch).
