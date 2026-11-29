# Dataset card: matching pairs v1

The frozen set of (campaign, creator) pair labels for the matching experiment, taken from the local
`pair_labels` on 2026-11-29 after decisions M01–M17. Aggregates only. The per-row export, the
excluded-row list and the judge files are private (git-ignored evidence folder; see Files).

## Summary

- **4,543 label rows** in 7 label sources, over train / validation / test campaigns. The split is
  the campaign's split, which is its brand's split.
- **Rubric** pair-rubric-v1 for every source. Brand side: "would this brand want this creator?"
  0 No · 1 Weak · 2 Good · 3 Excellent. Creator side: "would this creator take this campaign?"
  0 Refuse · 1 Unlikely · 2 Likely · 3 Jump at it. A pair is **mutually relevant** when both
  sides are ≥ 2. A side is **positive** when its rating is ≥ 2.
- **Raters:**
  - Test: 5 people (`pairs-v1-human`, pseudonymised H1–H5), plus adjudications
    (`pairs-v2-human-adj`) and a rule engine (`pairs-v2-rubric`).
  - Train / validation: AI judges. **v4 = Claude Fable 5.2** (`pairs-v4-ai-*`, 25 Nov).
    **v5 = Claude Sonnet 5.5** (`pairs-v5-ai-*`, 29 Nov; decisions M07–M17).
- **v5 is its own label source.** Pooling v4 and v5 is a training-time choice. It is allowed by M11
  (judge vs v4 within-1 ≥ 85 % on both sides) and not built into this dataset. The evaluation
  harness's default sources are unchanged: v4 for train / validation; human labels, with the
  adjudications taking precedence, for test.

## Sources

| Split | Source | Rater | Pairs | Campaigns | Creators | Ratings |
|---|---|---|---|---|---|---|
| test | pairs-v1-human | 5 people | 596 | 50 | 524 | 1,192 |
| test | pairs-v2-human-adj | 1 person (adjudication) | 82 | 23 | 80 | 82 |
| test | pairs-v2-rubric | rule engine | 507 | 50 | 460 | 507 |
| train | pairs-v4-ai-train | Claude Fable 5.2 | 1,454 | 364 | 1,090 | 1,454 |
| train | **pairs-v5-ai-train** | Claude Sonnet 5.5 | 450 | 364 | 363 | 450 |
| validation | pairs-v4-ai-val | Claude Fable 5.2 | 312 | 78 | 312 | 312 |
| validation | **pairs-v5-ai-val** | Claude Sonnet 5.5 | 546 | 78 | 220 | 546 |

No v5 pair is labelled by any other source. Every v5 row's split equals both its campaign's and
its creator's split.

## Sampling: v4 vs v5

| | v4 (`label_pairs_rubric plan --quota fit=2,near_rate=1,far=1`) | v5 (M16) |
|---|---|---|
| Pairs per campaign | 4 (train and validation) | validation 7; train 1, or 2 for 86 of the 364 campaigns (450 in total) |
| Strata | the pair sampler's coarse groups: **fit** (passes every coarse rule) 2, **near_rate** (lowest rate between 1× and 3× the cap) 1, **far** (category mismatch or no account on the platforms) 1 | **eligibility-v4 status** (the matching rules, R1–R13): ELIGIBLE : REVIEW : EXCLUDED = 3 : 2 : 2 |
| Creator pool | any creator except the held-out ones, of **any** creator split (so 305 of the 312 v4 validation creators also appear in v4 train labels) | only creators of the **same split** as the campaign, held-out creators excluded |
| Creator reuse | at most 3 pairs per creator per split (the plan's default `--max-use 3`) | at most 4 (validation) / 2 (train) new pairs per creator |
| Already labelled pairs | excluded | excluded (any source) |
| Seeds | `pairs-v3` per campaign | `matching-judge-v5-validation`, `matching-judge-v5-train` |

v5 pairs actually drawn by status: validation 188 / 201 / 157, of which 46 ELIGIBLE slots were
filled from REVIEW where a campaign had too few eligible creators; train 181 / 141 / 128.

## Positive rates

### Per pair

| Split | Source | Pairs | Brand + | Creator + | Mutual |
|---|---|---|---|---|---|
| train | v4 | 1,454 | 36.1 % | 34.2 % | **29.0 %** |
| train | v5 | 450 | 14.4 % | 15.8 % | **6.9 %** |
| train | v5 without EXCLUDED | 322 | 18.0 % | 16.8 % | 9.3 % |
| validation | v4 | 312 | 33.0 % | 29.2 % | **24.7 %** |
| validation | v5 | 546 | 14.8 % | 18.1 % | **6.8 %** |
| validation | v5 without EXCLUDED | 389 | 19.5 % | 17.5 % | 9.5 % |
| test | human (the harness's view, ratings averaged) | 596 | 23.8 % | 26.2 % | 18.8 % |
| test | pairs-v1-human alone (averaged) | 596 | 17.4 % | 20.8 % | 11.1 % |

### v5 by eligibility status

Mutual positives per status:

| Split | ELIGIBLE | REVIEW | EXCLUDED |
|---|---|---|---|
| validation | 24 / 188 (12.8 %) | 13 / 201 (6.5 %) | 0 / 157 |
| train | 26 / 181 (14.4 %) | 4 / 141 (2.8 %) | 1 / 128 |

Side positives per status (brand / creator):

| Split | ELIGIBLE | REVIEW | EXCLUDED |
|---|---|---|---|
| validation | 42 / 39 | 34 / 29 | 5 / 31 |
| train | 40 / 43 | 18 / 11 | 7 / 17 |

### Per campaign: the campaigns NDCG counts

A campaign counts in NDCG for a target only if it has at least one positive for that target.

| Split | Source | Campaigns | With ≥ 1 mutual + | With ≥ 1 brand + | With ≥ 1 creator + |
|---|---|---|---|---|---|
| train | v4 | 364 | 235 | 287 | 256 |
| train | v5 | 364 | 31 | 65 | 70 |
| train | v5 without EXCLUDED | 274 | 30 | 58 | 53 |
| validation | v4 | 78 | 50 | 63 | 52 |
| validation | v5 | 78 | 28 | 46 | 50 |
| validation | v5 without EXCLUDED | 78 | 28 | 45 | 39 |
| test | human (harness) | 50 | 31 | 36 | 35 |
| test | pairs-v1-human alone | 50 | 27 | 32 | 34 |
| test | pairs-v2-human-adj | 23 | 23 | 23 | 23 |
| test | pairs-v2-rubric | 50 | 0 | 32 | 26 |

The v5 train labels have 1–2 pairs per campaign, so only 31 training campaigns have a mutual
positive. v5 train adds pairwise signal for training, but it is weak as a per-campaign ranking set.
On v5 validation, 28 of 78 campaigns can be scored for mutual NDCG (v4 validation: 50).

## Why v5 has fewer positives

1. **Sampling.** Only about a third of the v5 pairs are eligibility-v4 ELIGIBLE, and EXCLUDED pairs
   are almost never mutual (1 of 285). v4's "fit" group (half of v4) is a looser coarse filter.
2. **The v5 creator-side rule.** The frozen judge prompt (v2, M13) adds this clarification to the
   rubric (the rubric text itself is unchanged):
   > Creator 0 (Refuse) when any of these holds: the deal type is not among the creator's deals;
   > the most the campaign pays per creator is clearly below their minimum rate; the product or
   > category is in their excludes or goes against their values.

   The rule was added in Stage 3 because v4 already rated these cases 0 and v1 of the prompt did
   not. It lifted creator-side agreement with v4 (QWK 0.60 → 0.81). Even so, v5 has fewer positives
   than v4 on comparable pairs.

### The creator-side rule mirrors two PairEngine features

| v5 creator rating → 0 when | PairEngine feature | Feature value in that case |
|---|---|---|
| the deal type is not one of the creator's preferred deals | `deal_model_fit` (1 if the campaign's model is one the creator prefers, 0 if not, 0.5 if none stated) | 0 |
| the pay is clearly below the creator's minimum rate | `pay_fit` (offered pay against the creator's ask) | low / 0 |

**Consequence for training and evaluation.** For these cases the v5 creator-side label is close to
a deterministic function of two ranker inputs. A ranker trained or evaluated on v5 can look good on
the creator side just by learning that rule, which is circular. `deal_model_fit` also depends on
partly synthetic deal data (it is already flagged in `matching_training.deal_flag`, and see M02 /
M03). When v5 is used, report creator-side results also without those pairs, or ablate the two
features. The human test labels were made without this rule, on cards made before M02 / M03 (which
deal data those cards showed is not recorded).

## Use flags

- **285 v5 rows** (validation 157, train 128) were EXCLUDED by eligibility-v4 when sampled. They
  stay in `pair_labels` and in the export, marked
  `use = "excluded by eligibility: not for ranker training or ranking evaluation"`. Matching never
  scores an EXCLUDED pair, so these rows describe pairs the ranker never sees. They are useful only
  for checking the rules (false exclusions); one of them is a mutual positive.
- All other rows: `use = "usable"`. The flag applies to v5 rows only; v4 rows were not sampled by
  eligibility status.

## Quality

- **Judge vs v4 on train development pairs** (Stage 3, prompt v2, 100 pairs): within-1 brand 92 % /
  creator 96 %; QWK 0.563 / 0.814.
- **Judge vs humans on test** (Stage 4, once, sealed before any human rating was read; pass rule
  M14): judge mean QWK brand 0.403 vs human-vs-human 0.172; creator 0.370 vs 0.286. Within-1:
  83.3 % vs 70.1 % (brand), 82.8 % vs 78.4 % (creator). **Passed on both sides**, including both
  M03 subgroups. The humans agree with each other only modestly, so this is a low bar. See
  `STAGE4_TEST_CHECK.md`.
- **Judge self-agreement on the v5 repeats** (10 %, each in a later blind batch):

| | Repeats | Brand within-1 / exact | Creator within-1 / exact | Same mutual call |
|---|---|---|---|---|
| validation | 55 | 100 % / 78.2 % | 96.4 % / 83.6 % | 92.7 % |
| train | 45 | 100 % / 80.0 % | 100 % / 82.2 % | 97.8 % |

- Unsure: v5 validation 21, train 13 (stored as the `[unsure] ` rationale prefix, as in v4).

## How the v5 labels were made

- **Cards:** exactly the v4 card, `pair_cards.compact()` over `PairCardRepository` facts. The cards
  never show ids, eligibility hints, failing rules, scores or existing labels. A blind check refuses
  any card that contains an id or a hidden field name.
- **Judge:** Claude Code subagents with model `sonnet` (Claude Sonnet 5.5), one fresh subagent per
  blind shuffled batch of 25. Each reads only its own batch file, kept in a folder without plans or
  labels. Every answer was checked with `validate_batch` and for completeness.
- **Prompt v2** SHA-256 `2d57dfd7ec1e016d59ac7c567ee6c9470bb8a97e03e293856eeeedfdcd3d448b`. Rubric
  `f12144d0…ad03c`, renderer `3e462c80…75c32`, card facts `f935a00a…6494e`, judge code
  `84639056…e36d5` (full hashes in M13).
- **Budget:** 2,015 judge ratings in total (Stage 3: 330, Stage 4: 589, Stage 5: 1,096), against a
  cap of 2,100.
- **Insert:** one transaction of INSERTs into the local database only, after a `pair_labels` backup;
  the existing rows' checksum is unchanged. The manifest of the 996 inserted ids allows an exact
  undo (M17). Supabase was never written.

## Known limits

- The v4 labelling instructions (`AI_LABELLING.md`) and the v4 card files are not available (M12),
  so the v4 prompt is unknown.
- v5 cards are rendered from the 29 Nov data, which includes the imports of `collaboration_model`
  (M02) and `preferred_models` (M03). v4 and the human raters saw earlier data.
- The v5 creator-side rule mirrors `deal_model_fit` / `pay_fit` (see above).
- v5 train has 1–2 pairs per campaign and few positives, so it is weak for per-campaign ranking
  metrics.
- v4 mixes creator splits (validation labels on train creators). v5 does not, so the two sources
  are not directly comparable as held-out sets.
- Some validation campaigns had too few ELIGIBLE creators (46 slots backfilled from REVIEW).

## Files

Private (git-ignored local evidence folder `dataset_v1_frozen/`):

- `pair_labels_v1.csv`: 4,543 rows, one per `pair_labels` row: label id, source, split, campaign
  and creator ids, rater (people pseudonymised), ratings, mutual, unsure, v5 eligibility status,
  use flag. No rationale text. SHA-256
  `9ccbc0779538628312d07f5af082aa6ff0089c609f5db0b1eba2f51849f3c317`.
- `manifest_private.json`: the aggregate manifest plus the 285 excluded label ids.
- `SHA256SUMS`.

Committed: this card, `dataset_manifest_v1.json` (aggregates and SHA-256s only),
`JUDGE_DEVELOPMENT.md`, `STAGE4_TEST_CHECK.md`, `DECISIONS_matching.md` (M01–M18).

A copy for the private Drive must pseudonymise creator ids first (content-understanding rule 5).
