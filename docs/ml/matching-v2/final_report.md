# Matching v2: final report

Branch `feature/content-understanding`. Plan `MATCHING_V2_PLAN_SPEC.md` v1.1; pre-registration `PREREGISTRATION_v2.md`;
decisions N01–N23 in `DECISIONS_matching_v2.md`; aggregates in `monastery_matching_snapshot_v2.json`; team handoff in
`HANDOFF_matching_v2.md`. Every number is an aggregate with a 95 % campaign-bootstrap CI (1,000 resamples on
validation, 2,000 on test). "Mutual" is the lower of the brand and creator ratings; NDCG@5 throughout.

**Every v2 result is validated against AI judges (Claude + a second model family), not humans (N09).** Results for
V2a are descriptive.

## Headline

**B0 stays: content off, profile category_fit, the v1 selected weights (M51), hand creator side, harmonic
combination, creator gate 0.5.** No content arm passed the pre-registered v1 selection rule on validation (N14).
V2a (post-similarity signals on subcategory clusters) was the strongest arm: significantly better on combined
validation, but rejected because it was lower on two sources, and its gain did not replicate on the one-time test
rated by a second-family judge (N20). On v1's human test labels for the same campaigns, V2a was no worse than B0.

| One-time test (25 campaigns, 248 pairs; second-family judge) | B0 | V2a | V2a − B0 |
|---|---|---|---|
| Mutual NDCG@5, all creators | 0.746 | 0.733 | −0.013 [−0.046, +0.023] |
| Brand / creator NDCG@5 | | | −0.025 [−0.058, +0.007] / +0.011 [−0.016, +0.043] |
| Mismatch@5 | | | −0.016 [−0.048, +0.016] |
| Gold campaigns (15) / non-gold (10), mutual | | | +0.003 [−0.038, +0.049] / −0.040 [−0.090, +0.009] |
| v1 human-label guard (same 25 campaigns), mutual | 0.671 | 0.666 | −0.005 [−0.045, +0.033] |

## RQ1: how accurately are the campaign dimensions derived from briefs? (N05, N06)

Claude (guide v2.1) vs Mohit's 50 blind gold briefs; set-valued F1, micro over campaigns (`not_stated` = empty set).

| Dimension | F1 [95 % CI] | Gate 1 (F1 ≥ 0.6) |
|---|---|---|
| Subcategories | 0.642 [0.557, 0.726] | kept |
| Subject tags | 0.424 [0.267, 0.576] | dropped (S2) |
| Editorial formats | 0.569 [0.447, 0.674]; top-1 0.58 [0.44, 0.72] | dropped (S3) |
| Intent | 0.562 [0.442, 0.667] | dropped (S4) |
| Commercial intent | 0.790 [0.696, 0.876] | kept |
| Language groups | 0.897 [0.869, 0.923] | kept |

The pre-registered hypothesis (subcategory, tag, language F1 ≥ 0.8) holds only for language groups. The largest
disagreements are rule-interpretation differences between annotators: Hinglish marked in 25 gold briefs where Claude
did not, and sponsored vs affiliate commercial intent (N06).

## RQ2: do raters who see posts rate differently? (N10, N11, N14)

- **Part 1** (same check pairs, v2 cards vs the v1 labels): ratings on v2 cards are lower on both sides (Claude judge
  −0.44 brand, −0.37 creator; second judge −0.23 / −0.20).
- **Control** (the same Claude judge, same prompt, cards without the posts): **posts make brand ratings stricter**
  (−0.19 brand; kappa 0.808 [0.722, 0.874]) and **leave the creator side unchanged** (−0.03; kappa 0.912 [0.847,
  0.961]). The rest of the shift is the judge / prompt change (v1 labels vs v2 judge without posts: −0.25 brand,
  −0.34 creator).
- **Part 2** (701 validation pairs with v1 labels): v2 vs v1 kappa 0.613 brand, 0.698 creator, shifts −0.19 / −0.24.
  The 26 pairs whose creator's posts disagree with the profile category shift most on the creator side (−0.39,
  kappa 0.519), too few to conclude.

## RQ3 / RQ4: do content signals improve matching? (N13, N14)

Each arm vs the winner so far under the v1 rule with the v2 sources (CI of mutual NDCG@5 above 0 on combined
validation, not lower on any of v4 / v5 / pool, no significant side drop). B0 won every step.

| Step (validation, 1,087 v2 judge labels) | Δ mutual [95 % CI] | v4 / v5 / pool | Rule |
|---|---|---|---|
| V1 (S1, S5, S6, S9, S10) vs B0 | −0.000 [−0.025, +0.023] | +0.003 / +0.027 / −0.013 | no |
| C (structured campaign vector) vs B0 | +0.007 [−0.014, +0.029] | +0.005 / +0.025 / −0.012 | no |
| **V2a** (+ S8; S9 on subcategory clusters) vs B0 | **+0.023 [+0.002, +0.045]** | −0.0002 / +0.022 / −0.015 | no (lower on v4 and pool) |
| V2b (label-free sub-clusters) vs B0 | +0.023 [+0.001, +0.047] | −0.0002 / +0.021 / −0.010 | no |
| V3 (learned weights) vs B0 | −0.011 [−0.044, +0.017] | | no (creator −0.044, significant) |
| B1 (v1 content on), reference | +0.007 [+0.000, +0.016] | | (would fail on pool) |

No secondary view (annotated campaigns only, specialist / non-specialist creators, not-unsure pairs, v1–v2
consensus pairs) adopted anything. The post-similarity signals separate positives from negatives best (AUC: S8 0.712,
S9 on subcategory clusters 0.710, S9 on category clusters 0.671).

**Ablations on V2a** (descriptive, N16): **post similarity carries V2a's gain**: removing S8 and S9 together costs
−0.029 [−0.047, −0.012]; S9 alone −0.013, S5 alone −0.012, S8 alone −0.010; removing the label-share group
(S1, S5, S6, S10) nets −0.005 (brand −0.017, creator +0.007).

**V3 learned weights hurt the creator side**: V3 on V2a's signals vs V2a −0.051 [−0.081, −0.025] (creator −0.051);
V3 on B0's features vs B0 −0.011 (creator −0.044). The learned weights favour category_fit and the similarity signals
and rank worse than the hand weights.

## Budget: filter vs score (N21, N22)

Descriptive check on validation (v2 judge labels; test not touched): **B0 minus budget_fit**, its weight spread over
the remaining brand features in their proportions; R5 (the hard budget filter) and pay_fit unchanged.

| B0 minus budget_fit vs B0 | Δ mutual [95 % CI] | Δ brand | Δ creator | v4 / v5 / pool |
|---|---|---|---|---|
| All 1,087 validation labels | −0.020 [−0.043, +0.003] | +0.011 [−0.009, +0.030] | **−0.028 [−0.051, −0.007]** | −0.018 / −0.046 / −0.012 |
| 823 pairs where budget_fit is present | **−0.029 [−0.054, −0.004]** | +0.015 [−0.011, +0.037] | **−0.037 [−0.059, −0.018]** | −0.021 / −0.055 / −0.019 |
| v1 ablation (M53; v1 AI labels, 76 campaigns) | **−0.022 [−0.042, −0.003]** | | −0.036 | |

budget_fit helps, and on both label sets it helps through the creator side: it moves up pairs where the campaign pays
the creator well. Design view: the hard filter (R5) guarantees feasibility; the score should express preference, and a
budget that fits is a preference of the creator more than of the brand. The alternative is a small value-for-money
tie-breaker in place of a full budget_fit weight. To be decided in Matching v3 on outcome data (accept rates by budget
fit), not on these labels.

## RQ5: matching with gold vs derived campaign fields (N16)

Arm G on V2a (Mohit's gold fields for S1, S5, S6, S10) on the 35 gold campaigns in train and validation (307 labelled
pairs): mutual Δ −0.000 [−0.011, +0.011]; creator +0.009 [+0.000, +0.026]. **Gold = derived for ranking**, despite
RQ1's moderate field agreement.

## Gates

| Gate | Result |
|---|---|
| 1 (field F1 ≥ 0.6) | subject tags, editorial formats and intent dropped (S2–S4) (N05) |
| 2 (cross-model, N09) | Claude judge vs second judge (GPT-5) on 100 check pairs: kappa brand 0.539 [0.397, 0.661], creator 0.708 [0.595, 0.792] ≥ v1 human-human 0.17 / 0.29: passed (N10). AI-AI agreement measures consistency, not correctness. |
| 3 (record before test) | `config/matching_v2_selection_record.json` SHA-256 `8e6513d8…172e9`, committed before any test pair was drawn (N17) |

Judge labels (N11): 2,863 pairs (train 1,776, validation 1,087 incl. 386 new pool pairs); drift on 137 repeats kappa
0.863 brand, 0.857 creator.

## Deviations

- **No human rater** in v2; Gate 2 cross-model, test rated by a second-family AI judge (N09).
- **Judge sessions**: the Claude judge ran in fresh sessions of about 25 cards (context size), same model and prompt
  files throughout (N08, N11); prompt split into a public rubric and private worked examples (N08).
- **S7 dropped** for coverage: only ~2 % of posts have like counts (N13).
- **Train pools rebuilt** with v1's builder so similarity signals have full pools on train (N13).
- **V2b fallback** to the v1 category centre for small categories (N07).
- Rule sources extended to v4 / v5 / pool; V3 missing flags passed as false (N14).
- **Analyses run on V2a** (ablations, V3, arm G) because B0 has no content signals (N15).
- Test set 248 pairs, not 250 (two campaigns had 9 labelled pairs) (N18); test judge ChatGPT-6.2 Astra, a different
  OpenAI version from the GPT-5 check judge (N19).

## Limitations

- **AI judges only**: the Claude judge for train / validation, ChatGPT for the check set and the test, of different
  versions. Agreement between them measures consistency, not correctness.
- **Synthetic, templated data**: creator profiles almost always match their posts (1 of 100 check creators disagreed
  at category level), so the setting where content should matter most is rare.
- **Small test**: 25 campaigns, 248 pairs; wide CIs.
- **Single gold annotator** for RQ1 / RQ5.

## Conclusion

B0 performs at the level these labels can measure. Content signals, the post-similarity ones above all, show a
validation gain that is not robust across sources and does not replicate on the test; nothing here justifies changing
the production configuration.

## Deferred to Matching v3

RQ6 (slates); RQ7 (brief parsing); human and outcome validation; C1 fine-tuned vectors; taxonomy v1.2; a
pre-registered, noise-tolerant per-source rule (the current "not lower on any source" rejected V2a on a −0.0002 v4
difference).
