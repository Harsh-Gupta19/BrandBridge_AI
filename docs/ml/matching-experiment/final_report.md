# Matching experiment: final report

Branch `feature/content-understanding`. Pre-registration `PREREGISTRATION.md` (SHA-256 `9533f835…`, M19);
decisions M01–M63 in `DECISIONS_matching.md`; aggregates in `monastery_matching_snapshot_v1.json`; team
handoff in `HANDOFF_matching_team.md`. Every number below is an aggregate with a 95 % campaign-bootstrap CI
(1,000 resamples on validation, 2,000 on test); "mutual" is the lower of the brand and creator ratings.

## Headline: the one-time human test (Phase 8)

**The selected configuration is E5b-brand**: content off, category_fit from profile categories, the
scoring-v2 brand weights, the hand creator weights, harmonic combination and creator gate 0.5 (M51). No
candidate change passed the pre-registered selection rule on validation, so the selected configuration equals
the team's baseline. The selection record (`config/matching_selection_record_v1.json`, SHA-256
`9ec032d3…c83c`) was committed (`6499909`) before any test label was read, and the test ran once (M59–M61).

| Human test (50 campaigns, 596 labelled pairs) | Mutual NDCG@5 | Brand | Creator | Mismatch@5 |
|---|---|---|---|---|
| Selected = E5b-brand, averaged ratings | **0.654** [0.580, 0.722] | 0.670 | 0.660 | 0.140 |
| Random order, averaged ratings | 0.477 [0.440, 0.511] | 0.498 | 0.514 | |
| Selected, single-rater scale (589 double-rated pairs) | 0.545 [0.471, 0.612] | 0.571 | 0.602 | 0.214 |
| **Noise ceiling** (human vs human, single-rater scale) | **0.555** [0.493, 0.618] | 0.585 | 0.583 | |
| Random order, single-rater scale | 0.402 [0.377, 0.426] | 0.436 | 0.475 | |

**The gains seen on AI labels do not transfer to human labels (M61; descriptive, does not change the
selection).** Four candidates that looked better on combined validation were scored against E5b-brand on the
test, paired:

| Candidate (validation gain on AI labels) | Test mutual, averaged | Brand | Creator | Mutual, single-rater |
|---|---|---|---|---|
| LambdaMART v4 (+0.059) | **−0.049** [−0.101, −0.007] | **−0.053** [−0.099, −0.015] | −0.040 [−0.091, +0.004] | **−0.047** [−0.095, −0.003] |
| LambdaMART v4 + v5 (+0.064) | −0.037 [−0.088, +0.005] | **−0.052** [−0.101, −0.011] | −0.018 [−0.071, +0.026] | −0.032 [−0.083, +0.013] |
| Learned creator weights v4 (+0.058) | −0.011 [−0.029, +0.002] | **−0.017** [−0.034, −0.005] | −0.008 [−0.019, +0.002] | −0.011 [−0.026, +0.001] |
| Learned creator weights v4 + v5 (+0.048) | −0.003 [−0.011, +0.005] | **−0.009** [−0.019, −0.002] | −0.002 [−0.010, +0.005] | −0.002 [−0.008, +0.002] |

Bold: CI entirely below 0. Every point estimate is at or below E5b-brand, and every candidate is significantly
lower on brand NDCG@5. The validation gains came mostly from ordering pairs across the two AI label sources
(M48, M50), which a one-source test cannot reward, and the learned models lean on what the AI raters weighed
(deal model, pay, a stated budget; M46, M55). On the single-rater scale, E5b-brand (0.545) is within the noise
ceiling's CI: human raters agree with each other about as well as the baseline agrees with them.

## 1. Set-up

**Labels (dataset `matching-pairs-v1`, M18; frozen export SHA-256 `9ccbc077…`).**

| Split / source | Pairs | Campaigns | Mutual positives | Who rated |
|---|---|---|---|---|
| train, pairs-v4-ai-train | 1,454 | 364 | 421 | AI (Claude Fable 5.2) |
| train, pairs-v5-ai-train | 450 (322 usable) | 364 | 31 | AI judge (Claude Sonnet 5.5, M13–M17) |
| validation, pairs-v4-ai-val | 312 | 78 | 77 | AI (v4) |
| validation, pairs-v5-ai-val | 546 (389 usable) | 78 | 37 | AI judge (v5) |
| test, pairs-v1-human | 596 pairs, 1,192 ratings | 50 | 66 | 5 human raters |
| test, pairs-v2-human-adj | 82 | 23 | 82 | adjudicator (overrides) |

v5 pairs that eligibility EXCLUDED when sampled are never used (M18). The judge passed a one-time check
against the human test raters before it labelled anything (M14, M15).

**Metrics and views.** Mutual NDCG@5 is the headline; brand and creator NDCG@5 and mismatch@5 are also
reported. Each metric is given in three views: all pairs, in-sample creators (those the content models were
trained on) and clean creators (never trained on). On validation the in-sample vs clean split coincides with
v4 vs v5 (M28); the test separates them within one label source. Excluded pairs are ranked last (M38). The
selection rule decides on combined validation (v4 + v5). A change is adopted only if three things hold: the
paired CI of mutual NDCG@5 excludes 0, the point estimate is not lower on either source, and neither side drops
significantly. Otherwise the simpler choice stays.

**Pipeline.** Everything is files and the local database, and production code is only imported (M06, M21).
- Posts: 155,607 posts from 1,615 creators were re-classified by two generations of content models. OLD is the
  current Output01/02/03 models. NEW is the C1 + A bundles v1.1 from the content-understanding experiment.
  ORACLE uses the gold labels and is a reference only (M33).
- Search vectors: built for every labelled campaign and creator (M34).
- Scoring: the 14 matching features of every pair were scored with production's `PairEngine` into a feature
  cache, and every variant re-scores that cache.

## 2. Baselines and noise ceiling (M38)

| | Validation combined, mutual | Test, mutual (averaged) | Test, single-rater |
|---|---|---|---|
| Random order | 0.48 | 0.477 [0.440, 0.511] | 0.402 |
| E5 (scoring-v1) | | 0.635 [0.565, 0.699] | 0.535 |
| E5b-brand (scoring-v2) | 0.735 [0.677, 0.789] | 0.654 [0.580, 0.722] (reported: 0.652) | 0.545 |
| Human vs human (noise ceiling) | | | 0.555 [0.493, 0.618] |

E5b-brand was reproduced locally within 0.002 of the team's reported value. E5b-brand − E5 on test: +0.019
[+0.001, +0.038]. On validation the per-source lists are short (about 4 v4 and 7 v5 pairs per campaign), so
per-source NDCG@5 sits near its ceiling (random 0.74–0.78). The combined view (about 11 pairs per campaign,
random 0.48) is the one that separates variants.

## 3. Answers to MQ1–MQ7 (combined validation, all creators, mutual NDCG@5)

| Question | Result | Decision |
|---|---|---|
| **MQ1** content on vs off, scoring-v2 frozen (descriptive) | off 0.735, OLD 0.746, NEW 0.746; on − off +0.010 [+0.003, +0.019] (both generations); in-sample +0.002, clean +0.006 / +0.007 | descriptive (M40) |
| **Content on vs off under the rule**, each side refit | off 0.734, OLD 0.747; OLD − off +0.013 [−0.004, +0.034] | **content off** (M43) |
| **MQ2** NEW vs OLD (brand side refit per generation) | OLD 0.747 [0.691, 0.801], NEW 0.742 [0.686, 0.797]; NEW − OLD −0.005 [−0.015, +0.003]; creator −0.010 [−0.021, −0.001] | **OLD stays** (M41) |
| | ORACLE 0.739; ORACLE − NEW −0.003 [−0.022, +0.017]; NEW on gold posts − ORACLE −0.000 | reference only |
| **MQ3** category_fit: profile vs content summary vs mix | profile 0.747, summary 0.738, mix 0.744; summary − profile −0.010 [−0.027, +0.004]; mix − profile −0.004 [−0.017, +0.006], creator drop | **profile categories** (M42) |
| **MQ4** learned brand weights vs scoring-v2 | learned 0.734 vs 0.735; −0.001 [−0.018, +0.015] | **scoring-v2 stays** (M45) |
| **MQ5** learned creator weights vs hand | v4: +0.058 [+0.026, +0.092] but lower on v5 (−0.002); v4 + v5: +0.048 [+0.020, +0.082], passes only with 182 circular v5 pairs (without them neither passes) | **hand weights stay** (M46) |
| **MQ6** combination vs harmonic | product −0.001 [−0.002, 0.000]; minimum −0.015 [−0.033, +0.003]; weighted mean (0.7) −0.009 [−0.021, +0.002], creator drop | **harmonic stays** (M49) |
| **MQ7** LambdaMART vs logistic regression; v4 vs v4 + v5 | LambdaMART v4 +0.059 [+0.019, +0.101] (lower on v5); LambdaMART v4 + v5 +0.064 [+0.023, +0.106] (lower on v5); LR v4 + v5 −0.007, creator drop | **LR on v4 (scoring-v2) stays** (M50) |

**Where the combined-view gains came from (M48, diagnostic).** For learned creator weights v4, 22 of the 28
top-5 changes swap a v4 pair with a v5 pair. Holding the cross-source order fixed leaves +0.013 [−0.004,
+0.037]; the cross-source reordering adds +0.044. For LambdaMART v4, the within-source part is +0.026
[−0.004, +0.058] and the cross-source part +0.033. A source-stratified view (NDCG@5 within each source,
averaged) is reported beside the rule from M48 on. No candidate passes in that view either.

**Why content made little difference (M39, M41).** About 75 % of content_fit is base-e5 cosine (best cluster
0.55 + profile similarity 0.20), and all generations share those vectors; only the cluster membership differs.
Those cosines separate mutual positives from negatives by only about 0.01 at the median, within a 0.83–0.91
band. So better content labels (NEW, or even ORACLE) barely move the features: mean |difference| of
content_fit NEW vs OLD is 0.008.

## 4. Profile accuracy (predicted creator profiles vs gold, 1,367 creators with gold posts)

| Generation | Top niche accuracy | Category-share error | Sponsored-share error | Language-share error |
|---|---|---|---|---|
| OLD, all posts | 0.929 | 0.121 | 0.041 | 0.155 |
| NEW, all posts | 0.943 (in-sample 0.946, clean 0.929) | 0.116 | 0.026 | 0.112 |
| OLD on the gold posts | 0.973 | 0.050 | 0.027 | 0.121 |
| NEW on the gold posts | 0.982 (in-sample 0.982, clean 0.979) | 0.042 | 0.009 | 0.048 |

NEW profiles are more accurate than OLD on every measure (in-sample 1,127 creators, clean 240). The
improvement does not show in ranking on these labels (MQ2).

## 5. MQ8: descriptive analysis on the selected configuration (validation; recommendations only)

**One-feature ablations** (weight 0, rest renormalised; 76 campaigns; change in combined mutual NDCG@5; M53):

| Dropped | Change | Stratified |
|---|---|---|
| category_fit | −0.050 [−0.074, −0.025] | −0.024 |
| deal_model_fit | −0.045 [−0.073, −0.022] | −0.024 |
| budget_fit | −0.022 [−0.042, −0.003] | −0.022 |
| category_pref | +0.009 [−0.017, +0.039] | −0.004 |
| engagement | +0.008 [−0.017, +0.032] | −0.007 |
| content_fit, pay_fit, rules_fit, workload_fit, brand_pref | within ±0.001 | |
| authenticity, cluster_engagement, values_fit, reach_fit | 0 (missing with content off, or weight 0) | |

**Thresholds (M53).**

| Threshold | Result | Recommendation |
|---|---|---|
| Gate 0.55 vs 0.50 | −0.001 [−0.002, +0.000]; creator negatives at or above the gate 89.8 % → 73.2 %, creator positives below it 0 → 0.7 % (138 / 462) | keep 0.5 (it only badges / demotes) |
| Cosine rescale p10–p90 (0.838–0.887) | −0.004 [−0.022, +0.014] | keep 0.70–0.92 |
| Cosine rescale p5–p95 (0.829–0.893) | −0.008 [−0.021, +0.003] | |
| Sponsored tolerance 0.25 / 0.50 vs 0.35 | 0.000; 20–95 pairs change authenticity, but its weight is ≤ 0.0001 for AWARENESS / SALES | keep 0.35 (not identifiable here) |

**False exclusions per hard rule (M54)**, AI labels:

| Rule | v4 train: mutual positives removed (alone) | v4 validation |
|---|---|---|
| CONTENT_TYPE | 52 (47) of 421 = 11 % | 8 (8) of 77 = 10 % |
| AVAILABILITY | 26 (4) | 7 (2) |
| GEOGRAPHY | 20 (0) | 5 (0) |
| FOLLOWERS | 0 (29 creator positives) | 0 |
| BUDGET | 1 | 0 |
| PLATFORM | 0 | 0 |

**Missingness (M55).** budget_fit and pay_fit are missing on the same pairs (19–30 % by source), and always
for one reason: the campaign sets no budget per creator. The AI raters rate those pairs positive far less
often (mutual positive rate v4 validation 7.8 % vs 38.8 %; v5 validation 0 % vs 12.8 %). This is why
LambdaMART learned the missing flag (gain share 0.24, M50).

**R4 language rule with content on (M56; 78 campaigns, 19,525 pairs).** Production as is: 18,720 pairs (96 %)
go to REVIEW, including 1,743 of the 1,800 ELIGIBLE pairs. With the approved ISO-to-group mapping: 222 (OLD) /
298 (NEW) REVIEWs and 4 ELIGIBLE → REVIEW. NDCG is unchanged (REVIEW is ranked with ELIGIBLE), but
Discover would hide about 97 % of eligible creators.

**Creator documents (M57, descriptive).** 0 captions vs the production 10: −0.002 [−0.018, +0.011]. 30 vs 10:
+0.004 [+0.0004, +0.0085], stratified +0.002 [0.000, +0.005]. This would meet the rule's conditions, but M35
made the comparison descriptive. **Rank movement NEW vs OLD**, content on: 9.2 % of creators change rank
(median change 1, p99 11), and the top 5 changes in 6.4 % of campaigns.

**Slices (M58; combined mutual NDCG@5, all creators; campaigns; random in brackets).**

| Slice | NDCG@5 |
|---|---|
| AWARENESS / SALES | 0.724 (58; 0.498) / 0.766 (20; 0.441) |
| Instagram / Instagram + YouTube / YouTube | 0.701 (36; 0.450) / 0.820 (28; 0.514) / 0.650 (14; 0.503) |
| en / hi only / regional languages | 0.726 (33; 0.489) / 0.745 (43; 0.476) |
| Verticals, lowest | kids 0.472 (2; below random 0.524), fashion 0.601 (13), fitness 0.678 (11) |
| Verticals, highest | entertainment 0.875 (5), travel 0.849 (7), beauty 0.821 (17) |
| Follower bands | 0.865–0.987 (random 0.77–0.90; few pairs per band, near the ceiling) |

**Rater bias (M58).**

| Rater / source | Brand / creator / mutual positive rate |
|---|---|
| Human raters H1 / H2 / H3 / H4 / H5 | 54 / 53 / 37 %, 67 / 53 / 43 %, 22 / 30 / 19 %, 8 / 17 / 6 %, 45 / 42 / 29 % |
| v4 validation / v5 validation | 33 / 29 / 25 %, 20 / 18 / 10 % |
| Stage 4 judge on the 589 test pairs | 46 / 27 / 17 % |

Judge minus human over 1,185 comparisons: brand +0.44 (they disagree on 66 %; the judge is higher in 72 % of
those), creator −0.13 (disagree 56 %). The judge compresses the scale: its mean at human rating 0 / 3 is
1.04 / 2.02 (brand) and 0.50 / 1.51 (creator).

**Stage timings for the HPC report (M58).**

| Stage | Machine | Rate | Peak RAM |
|---|---|---|---|
| OLD Output01 + base-e5 vectors | Colab GPU | 213 posts/s | 3.7 GB |
| NEW bundles v1.1 | Mac arm64 CPU | 26.2 posts/s (5,944 s) | 1.9 GB |
| OLD Output02 / 03 | Mac | 162 posts/s | 1.4 GB |
| Creator summaries and clusters | Mac | 77–330 creators/s | 2.2 GB |
| Search vectors | Mac | 14.7–16.4 documents/s | 0.6 GB |
| Feature scoring, content off / on | Mac | 1,216 / 588–598 pairs/s | 0.8 GB |
| Phase 7 analysis | Mac | 100 s in total | 0.8 GB |

## 6. Phase 8 by view

| Mutual NDCG@5, averaged ratings | All (50) | In-sample (50; random 0.588) | Clean (45; random 0.882) |
|---|---|---|---|
| Selected = E5b-brand | 0.654 [0.580, 0.722] | 0.753 [0.682, 0.818] | 0.901 [0.852, 0.948] |
| LambdaMART v4 − E5b-brand | −0.049 [−0.101, −0.007] | −0.013 [−0.051, +0.028] | −0.014 [−0.035, +0.003] |
| LambdaMART v4 + v5 − E5b-brand | −0.037 [−0.088, +0.005] | −0.015 [−0.057, +0.027] | −0.014 [−0.035, +0.003] |
| Creator weights v4 − E5b-brand | −0.011 [−0.029, +0.002] | +0.001 [−0.013, +0.014] | −0.008 [−0.023, +0.000] |
| Creator weights v4 + v5 − E5b-brand | −0.003 [−0.011, +0.005] | +0.004 [−0.007, +0.015] | 0.000 (same ranking) |

The test setup reproduced M38 exactly (the averaged result, the single-rater result and the noise ceiling).
Clean-view lists are short (101 pairs, about 2 per campaign), so random order already scores 0.882 there.

## 7. Content effects: not measurable with these labels (M44)

No label source saw posts, captions or content-model outputs. The human, v4 and v5 cards are profile-only:
campaign facts and creator profile fields. So a ranking that uses content can be rewarded only where content
agrees with the profile.

The matching code also uses little of what the content models produce:
- **Used:** Output01 category (clusters, category share, cluster engagement), intent (0.10 of content_fit),
  sponsored share (authenticity), and base-e5 vectors (best cluster, 0.55 of content_fit).
- **Not used:** subcategory, editorial format, subject tags and the commercial-intent label. Output03
  language is used only by R4, which is dormant and has a key mismatch.

The brief side has no content taxonomy:
- The live parser is rule-based (`brief-rules-0.3`), and the LLM parser exists but nothing calls it.
- Brief categories map to taxonomy categories, but editorial format and commercial intent are never read from
  briefs.

Content on vs off, NEW vs OLD and summary-based category_fit therefore all came out near zero. The correct
reading is **"not measurable with these labels"**, not "content does not help".

## 8. Limitations

- **Training and selection used AI labels; only the test is human.** On validation, in-sample vs clean is
  confounded with v4 vs v5 (M28). The human test has 50 campaigns, so its CIs are wide.
- **Circular v5 pairs.** The v5 judge's creator-0 rule mirrors deal_model_fit and pay_fit (182 validation pairs
  flagged, M18, M46).
- **Unseen inputs.** Card facts were read from today's database. The v4 labelling instructions are not
  available (M12), and the human card format is not in the repository (M44).
- **OLD has no in-sample view.** Its training creators cannot be linked read-only, so OLD gets the all-creators
  view only, with a possible-overlap caveat (M26, M33).
- **Few objectives.** Labelled campaigns are AWARENESS and SALES only, so LAUNCH / CONTENT weights and
  authenticity are untested (M45, M53).
- **Coverage choices.** Full-coverage search vectors are used instead of production's live-status index (M34).
  R4 is off for MQ1–MQ7 (M36).

## 9. Deviations and clarifications

| M | Kind | What |
|---|---|---|
| M20 | clarification | Before Phase 8, test labels were used only for label-only statistics (noise ceiling, leniency) and the E5b-brand reproduction |
| M35 | addendum | Creator-document variants (0 / 10 / 30 captions), descriptive only |
| M48 | diagnostic (not a deviation) | Within- / cross-source decomposition and a source-stratified secondary view; the rule's metric is unchanged |
| M59 | deviation | Selected = E5b-brand, so the planned difference is 0. Four descriptive candidates were scored on test without re-selection, and the LambdaMART models were recreated by one deterministic fit at the recorded M50 settings (reproducing M50 exactly; accepted by the owner) |

Choices that affect comparability: full-coverage vectors (M34), R4 off for MQ1–MQ7 (M36), and no autofill
simulation (M24).

## 10. Future work, in dependency order

1. **Content-aware labels.** Rate pairs from cards that show the creator's posts or content summaries, so
   content effects become measurable. Everything below depends on this.
2. **Campaign side in the content taxonomy.** Use the LLM brief parser to read editorial format, commercial
   intent and subject tags from briefs.
3. **Per-dimension features.** Features that match campaign and creator per taxonomy dimension (subcategory,
   editorial format, intent), instead of one blended content_fit.
4. **Sharper similarity.** Fine-tuned (C1) vectors in place of base-e5, which separates positives from
   negatives by only about 0.01 (M39).

Independent of that chain:
- **CONTENT_TYPE as a soft rule:** REVIEW instead of FAIL; it removes 10–11 % of mutual positives (M54).
- **30 captions per creator document:** a pre-registered comparison; +0.004 descriptive (M57).
- **LLM teacher-student cascade:** an LLM rates or ranks a shortlist, and a fast model learns from it.
- **Real outcomes:** invitations accepted and collaborations completed, as labels.

Deferred by the pre-registration: diversity re-ranking, shortlist analysis, fine-fit features, cold start,
rationale mining and Sr calibration.

## 11. Reproducibility

- Selection record: `config/matching_selection_record_v1.json` (SHA-256 `9ec032d3…c83c`), committed in
  `6499909`. Test results were committed in `9209743`.
- Experiment code: `backend/app/ml/training/matching_experiment/`. CLI: `backend/scripts/matching_experiment.py`.
- Run folders, model files and backups are private and local (M63 records the clean-up). Every run folder holds
  its config hash, environment, input and output hashes, and timings.
