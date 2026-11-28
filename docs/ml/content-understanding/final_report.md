# Content understanding: final results

Research report of the content-understanding experiment (IIT Bombay capstone, BrandBridge AI). Aggregates only; examples are synthetic. Source of every number: [monastery_snapshot_v8.json](monastery_snapshot_v8.json). † = 95% creator-bootstrap interval excludes 0.

## 1. Summary

This experiment built and evaluated a content-understanding layer for BrandBridge: from a
post's caption it predicts seven dimensions (category, subcategory, subject tags, editorial
format, intent, commercial intent, language), which feed each creator's profile and, through it,
creator-brand matching. Every choice was made on validation under a protocol locked before any
model ran; the sealed test set was read once, after the selection record was approved (D172).

**Result.** The selected pipeline — **A** (TF-IDF + logistic regression, with a disclosure rule
for commercial intent and an other-Indic script rule for language) for category, commercial intent and language, and **C1** (a LoRA-tuned multilingual
e5-small, one multi-task model) for subcategory, subject tags, editorial format and intent — is
**significantly better than production today on 6 of 7 dimensions on the test set**, even
though production's models may have seen some test posts in training. Category is the exception.

**Open question passed on.** On test, C1 beat A for category and commercial intent; on
validation the two were level for category and A was ahead for commercial intent. The
diagnostics point to the test label batch (category) and the label-source mix (commercial
intent) rather than to the models alone; the A vs C1 choice for these two dimensions is passed
to the follow-up experiment and will be settled on a fresh labelled test set (D175).

| Dimension | Chosen system | Test score | Δ vs production today* |
|---|---|---|---|
| category | A | 0.815 | -0.026† [-0.048, -0.001] |
| subcategory | C1 | 0.636 | +0.040† [+0.024, +0.069] |
| subject_tags | C1 | 0.677 | +0.247† [+0.226, +0.271] |
| editorial_format | C1 | 0.812 | +0.183† [+0.163, +0.204] |
| intent | C1 | 0.746 | +0.043† [+0.023, +0.064] |
| commercial_intent | A | 0.696 | +0.073† [+0.033, +0.125] |
| language | A char n-gram (Phase 5) | 0.735 | +0.032† [+0.012, +0.052] |

\*Production today: possible overlap with its training data; a reference only.

## 2. Answers to the research questions

**RQ1 — Which approach best understands captions?** *Expected: C > B > A, largest gains on
subcategory, tags and format.* Partly. C1 won subcategory (C1 0.658 vs A 0.627), subject tags (C1 0.740 vs A 0.719),
editorial format (C1 0.863 vs A 0.838) and intent (C1 0.791 vs A 0.757) on validation, as expected; but A matched it on
category (A 0.887 vs C1 0.882) and beat it on commercial intent (A 0.743 vs C1 0.717), A's character model won
language, and frozen-e5 B was never selected. On test the chosen mix beats production today on
6 of 7 dimensions.

**RQ2 — How should a caption be prepared?** *Expected: cleaning, a reserved hashtag budget and
typed links help, mostly on long YouTube captions.* The reserved Tags section matters most:
removing it costs category −0.021 on B and −0.019 on C2's best (significant on 4 of 6 C heads).
The Links section raised the YouTube affiliate signal kept in the 256-token input from 78% to
98%. Longer inputs did not help: 512 tokens cost −0.006 to −0.011 on three B heads (+0.008 on
intent) and −0.009 on subcategory on C2's best, with no gain elsewhere. Boilerplate cleaning was a
wash (small significant gains and losses by head, in both directions).

**RQ3 — Where do simple rules help a learned model?** *Expected: rules + model beat the model
alone on commercial intent and language.* Not for the chosen systems. On commercial intent the
hybrid (M4) was −0.006 [−0.013, −0.001] vs model only for A and helped only the weaker B probe (+0.013 [+0.006, +0.023]); on language the
other-Indic script rule changed nothing (+0.000 macro-F1). The two rules are kept as transparent,
auditable overrides (`decided_by = RULE`), not for accuracy — a deliberate trade-off for
commercial intent (D180).

**RQ4 — Do post predictions give a correct creator profile?** *Expected: confidence-weighted
aggregation recovers the main niche for most creators from ~20 posts.* Yes, but production's
plain hard counts (M1) did it — the alternatives M2–M4 never beat M1 significantly (D152). Top-1 niche matches the
label-based profile for 98.0% of public-majority validation creators (C, the headline per
D156; 98.7% over all validation creators) and 92.3% of test creators; with
20 posts per creator top-1 agreement with the full profile is 0.985 (random posts) /
0.966 (most recent).

**RQ5 — Can a new label be added without rebuilding?** *Expected: ~20 examples get close to a
full retrain; a definition alone is a usable start.* Partly. With 20 examples on C's vectors a
prototype reaches AP 0.77 against a full retrain's 0.94 (subcategory); 100 examples reach
about 90% for a subcategory and a tag but a format lags. A definition alone (zero-shot AP
0.15) is not a usable start, and the new label's F1 needs the balanced head update (D167):
≈ 0 → 0.53 (F1) at k = 100.

## 3. Pipeline

```mermaid
flowchart LR
    cap["Caption + stored hashtags"] --> pre["preprocess_v2<br/>clean body, typed links,<br/>hashtag split + prior"]
    pre --> A["A: TF-IDF + logistic regression<br/>category, commercial, language"]
    pre --> C1["C1: e5-small + LoRA, multi-task<br/>subcategory, tags, format, intent"]
    A --> rules["M4 rules<br/>disclosure rule (commercial)<br/>other-Indic script rule (language)"]
    C1 --> dec["Decision rules<br/>tags / formats: shrunk thresholds"]
    rules --> cal["Temperature scaling<br/>+ abstain threshold τ"]
    C1 --> cal
    cal --> out["Per-post labels<br/>with confidence or abstain"]
    dec --> out
    out --> prof["Creator profile<br/>(M1 hard counts)"]
    prof --> match["Matching inputs<br/>niche, content areas, language,<br/>sponsored share"]
```

## 4. Problem and taxonomy

Taxonomy v1.1-draft: 14 categories + `unclear` (handled by a rule gate, not a trained class),
74 subcategories (hierarchical under category), 90 subject tags and 16 editorial formats
(multi-label), 7 intent labels (6 trained + `unclear`), 4 commercial-intent classes and
5 language groups. A label counts in the headline only when it is *measurable* (≥ 20 posts
from ≥ 5 creators in validation and in test); others are trained and reported as low support.
Primary metric: macro-F1 over measurable labels, except editorial format (micro-F1).

## 5. Data

Database: 155,607 posts; 1,648 creator profiles split by creator (train 1,154, validation 247, test 247). Totals by platform and provenance are pending until the database is up (integration step).

`dataset_v1` (frozen 2026-11-26): 98,377 annotated posts from 1,601 creators.

| Split | Creators | YouTube | Instagram public | Instagram synthetic | AI-finalised labels | Imported labels | Posts |
|---|---|---|---|---|---|---|---|
| train | 1,127 | 47,517 | 2,156 | 25,334 | 38,079 | 36,928 | **75,007** |
| validation | 240 | 10,348 | 371 | 5,591 | 8,201 | 8,109 | **16,310** |
| test | 234 | 4,657 | 258 | 2,145 | 4,899 | 2,161 | **7,060** |

Test label batch of 26 Nov: 2,500 posts (YouTube 1,897, Instagram 603), all AI-finalised. Prose groups: 80,406 (3,812 repeated); 2,915 validation and 1,108 test posts share prose with train (weighted, flagged, never moved).

Phase 1 field states: a masked field is left out of training and scoring for that dimension only. Tags and formats are trained positives-only (posts with at least one label; D69), so their `never_reviewed` masks are expected.

| Dimension | Posts not used for this dimension (all splits) | Reasons |
|---|---|---|
| category | 0 | — |
| subcategory | 1,762 | reviewed_empty:insufficient_evidence 1,364, pending_review 374, reviewed_empty:no_applicable_existing_label 24 |
| subject_tags | 49,341 | never_reviewed 45,543, no_applicable_existing_label 1,932, insufficient_evidence 1,701, category_adjudication_required 83, no_applicable_existing_label_after_category_adjudication 51, requires_semantic_review 31 |
| editorial_format | 41,010 | never_reviewed 37,261, insufficient_evidence 3,103, no_applicable_existing_label 609, requires_semantic_review 37 |
| intent | 9,611 | promote_ambiguous 8,732, not_applicable 879 |
| commercial_intent | 923 | reviewed_unresolved 923 |
| language | 0 | — |

## 6. Protocol

- **Locked first.** Protocol v1 was locked (SHA-256 recorded) before any model ran; every later
  change is a dated deviation (section *Deviations*).
- **Split by creator.** Train / validation / test are creator-disjoint (`creator_profiles.ml_split`),
  so a model never sees a test creator's other posts. Repeated prose is weighted 1/n within a split.
- **Validation only for every choice.** Tuning budgets were fixed per approach (≤ 20 trials);
  calibration and abstain thresholds are cross-fitted by creator on validation.
- **Uncertainty.** 95% intervals come from a creator bootstrap (resampling creators, not posts);
  a difference counts only when the paired interval excludes 0 (marked †).
- **Selection (protocol §6).** Rank by pooled primary, then hard limits (ECE ≤ 0.05, no platform
  regression > 3 F1 vs the runner-up, throughput ≥ 5 posts/s on one 6-thread CPU worker), ties go
  to the simpler family, at most two families overall.
- **One test run.** The sealed test file was read once by a script locked to the selection
  record's hash, with start / done markers (D172); no re-selection after the test (§8).

```mermaid
flowchart TD
    P0["0 Scope + protocol lock"] --> P1["1 Data freeze: dataset_v1"]
    P1 --> P2["2 Preprocessing: preprocess_v2"]
    P2 --> P3["3 Baselines: B0, Z, A, B, B+"]
    P3 --> P4["4 Fine-tuned model C: C1, C2"]
    P4 --> P5["5 Rules, calibration, abstain"]
    P5 --> P6["6 Ablations + error analysis"]
    P6 --> P7["7 Creator profiles"]
    P7 --> P8["8 Extensibility: new labels, discovery"]
    P8 --> P9["9 Selection record + ONE test run"]
    P9 --> P10["10 Final report + Monastery<br/>then team review"]
```

## 7. Methods

- **Preprocessing (`preprocess_v2`, frozen).** Caption cleanup, boilerplate line rules, typed
  links, hashtags split into content / generic / disclosure,
  a hashtag prior learned on train, the model input truncated to 256 tokens.
- **B0 / Z (references).** B0 = class prior or majority; Z = zero-shot similarity between the
  post's e5 vector and label names / definitions / cue words.
- **A.** TF-IDF (word + character n-grams) + logistic regression, with structured features.
  Language uses a character n-gram model with a romanised-Hindi word ratio (Phase 5).
- **B / B+.** Linear probe, kNN or MLP heads on frozen multilingual-e5-small vectors; B+ adds the
  structured features.
- **C.** Fine-tuned e5-small, one multi-task model with six heads. C1 = LoRA adapters (base
  frozen); C2 = the top 4 encoder layers unfrozen (full fine-tuning, C3, was not run). C1 was
  chosen by the pre-registered tie rule (D143, D158).
- **Rules (M4 hybrid).** Kept only if validation precision ≥ 0.90: the **disclosure rule**
  (commercial intent; code id `C1_disclosure`, unrelated to model C1) and the **other-Indic
  script rule** (language; `L_other_indic`) override the model where they fire.
- **Calibration and abstain.** Temperature scaling, then an abstain threshold τ set for 90%
  coverage on validation; multi-label heads use per-label decision rules (D141).
- **Creator profile.** M1 = production's hard counts over a creator's predicted posts (chosen in
  Phase 7 over three alternatives, M2–M4).

## 8. Results by phase (validation)

### Phase 2: preprocessing (`preprocess_v2`)

Hand check: 150 / 150 posts OK (100 YouTube, 50 Instagram; nothing over- or under-removed). Typed-link coverage 87.2% (target 90%, accepted as a deviation). The `unclear` rule gate fires on 25 of 91,317 train + validation posts (0.03%).

Share of posts truncated at 128 / 256 / 512 tokens:

| Platform | Split | Posts | Body tokens (median / p90) | 128 | 256 | 512 |
|---|---|---|---|---|---|---|
| instagram | train | 27,490 | 31 / 50 | 2.6% | 0.9% | 0.0% |
| instagram | validation | 5,962 | 32 / 52 | 3.6% | 2.4% | 0.7% |
| youtube | train | 47,517 | 148 / 587 | 59.7% | 35.4% | 13.5% |
| youtube | validation | 10,348 | 170 / 621 | 64.4% | 39.5% | 14.5% |

Commercial signal (disclosure, affiliate, coupon, shop link) kept in the model input: the Links section raised the YouTube affiliate signal at 256 tokens from 78.1% (the first version of the preprocessing report, commit 2a28dd6) to the value below.

| Platform | Label | Posts | Signal in features | In input 128 | 256 | 512 |
|---|---|---|---|---|---|---|
| instagram | affiliate_marketplace | 118 | 15.3% | 66.7% | 94.4% | 100.0% |
| instagram | brand_sponsored | 3,977 | 96.6% | 99.5% | 99.9% | 100.0% |
| youtube | affiliate_marketplace | 2,221 | 62.1% | 91.4% | 97.9% | 99.5% |
| youtube | brand_sponsored | 475 | 91.6% | 94.3% | 98.9% | 99.8% |

### Phase 3: baselines

| Dimension | Production today* | A | best B | best B+ | best Z | best B0 |
|---|---|---|---|---|---|---|
| category | 0.921 | 0.887 | 0.863 | 0.880 | 0.665 | 0.069 |
| subcategory | 0.654 | 0.627 | 0.625 | 0.603 | 0.299 | 0.018 |
| subject_tags | 0.457 | 0.681 | 0.652 | 0.643 | 0.334 | 0.002 |
| editorial_format | 0.707 | 0.832 | 0.829 | 0.818 | 0.441 | 0.251 |
| intent | 0.722 | 0.757 | 0.758 | 0.741 | 0.272 | 0.163 |
| commercial_intent | 0.612 | 0.748 | 0.668 | 0.714 | 0.245 | 0.245 |
| language | 0.730 | 0.738 | 0.697 | 0.707 | 0.163 | 0.199 |

\*Production today on validation: possible overlap with its training data. Tags and formats in this table use per-label thresholds; the Phase 9 and "final" columns use each system's D141 decision rule (hence A tags 0.681 here vs 0.719 in Phase 9).

### Phase 4: fine-tuned model C and the learning curve

C1: 16 trials, single best `r16 lr 0.0004 wn 0.1 bce uncertainty` (mean primary 0.750); C2: 9 trials, best `C2 enc lr 4e-05 head lr 0.001 wn 0.1 bce uncertainty 10 ep` (0.768). Final C1 (up to 15 epochs, seed 13, `6965d8b6`): C2 − C1 = +0.0011 [−0.0044, +0.0072], a tie, so C1 (D158).

| Head | A (Phase 3) | C1: best trial per head (upper bound, D129) | C2: best trial per head (upper bound, D129) | C1 final, refit [95% CI] |
|---|---|---|---|---|
| category | 0.887 | 0.880 | 0.888 | 0.882 [0.847, 0.905] |
| subcategory | 0.627 | 0.650 | 0.668 | 0.658 [0.629, 0.674] |
| subject_tags | 0.681 | 0.609 | 0.691 | 0.740 [0.713, 0.752] |
| editorial_format | 0.832 | 0.860 | 0.857 | 0.863 [0.847, 0.879] |
| intent | 0.757 | 0.786 | 0.776 | 0.791 [0.771, 0.809] |
| commercial_intent | 0.748 | 0.712 | 0.729 | 0.717 [0.669, 0.770] |

The A and best-trial columns score tags / formats with per-label thresholds; the C1 final column uses its D141 decision rule (shrunk) — hence tags 0.609 (best C1 trial) vs 0.740 (final).


![learning curve](final_report/learning_curve.svg)

| Train share | category | subcategory | subject_tags | editorial_format | intent | commercial_intent | Mean |
|---|---|---|---|---|---|---|---|
| 10% | 0.840 | 0.584 | 0.457 | 0.772 | 0.747 | 0.671 | 0.678 |
| 25% | 0.868 | 0.631 | 0.544 | 0.837 | 0.775 | 0.713 | 0.728 |
| 50% | 0.875 | 0.652 | 0.647 | 0.856 | 0.777 | 0.728 | 0.756 |
| 100% | 0.882 | 0.657 | 0.709 | 0.861 | 0.791 | 0.721 | 0.770 |

One seed (13) per point, same C1 configuration; values as logged by each training run (validation, tags / formats at the run's own thresholds), so the 100% point differs slightly from the refit leaderboard.

### Phase 5: rules, calibration, abstain

Rules kept (M4 hybrid): the disclosure rule for commercial intent (`C1_disclosure`) and the other-Indic script rule for language (`L_other_indic`).

| Dimension | Chosen | T | ECE before | ECE after | τ | Coverage at τ | Error, all | Error, kept |
|---|---|---|---|---|---|---|---|---|
| category | A | 0.999 | 0.015 | 0.015 | 0.706 | 0.900 | 0.070 | 0.031 |
| subcategory | C1 | 0.839 | 0.060 | 0.021 | 0.467 | 0.900 | 0.214 | 0.165 |
| intent | C1 | 0.834 | 0.038 | 0.015 | 0.611 | 0.897 | 0.147 | 0.108 |
| commercial_intent | A | 1.489 | 0.031 | 0.004 | 0.816 | 0.898 | 0.060 | 0.029 |
| language | A char n-gram (Phase 5) | 0.962 | 0.012 | 0.010 | 0.620 | 0.895 | 0.125 | 0.084 |

![calibration](final_report/calibration_chosen.svg)

Reliability and risk–coverage curves for A / B / B+ (Phase 5): [category reliability](phase5/reliability_category.svg), [risk–coverage](phase5/risk_coverage_category.svg) · [subcategory reliability](phase5/reliability_subcategory.svg), [risk–coverage](phase5/risk_coverage_subcategory.svg) · [intent reliability](phase5/reliability_intent.svg), [risk–coverage](phase5/risk_coverage_intent.svg) · [commercial_intent reliability](phase5/reliability_commercial_intent.svg), [risk–coverage](phase5/risk_coverage_commercial_intent.svg) · [language reliability](phase5/reliability_language.svg), [risk–coverage](phase5/risk_coverage_language.svg)

### Phase 6: ablations and error analysis

Input ablations on B whose 95% interval excludes 0 (Δ = ablation − default; unadjusted — Holm / Benjamini–Hochberg adjustments in [phase6_report.md](phase6_report.md), D139):

| Dimension | Ablation | Δ [95% CI] |
|---|---|---|
| category | len512 | -0.006 [-0.011, -0.001] |
| category | chunk_pool | -0.008 [-0.013, -0.001] |
| category | keep_chapter_titles | -0.004 [-0.007, -0.002] |
| category | tags_off | -0.021 [-0.033, -0.012] |
| category | tags_raw | -0.008 [-0.015, -0.002] |
| category | links_off | -0.005 [-0.008, -0.002] |
| subcategory | len512 | -0.011 [-0.019, -0.003] |
| subcategory | boilerplate_off | +0.008 [+0.002, +0.017] |
| subcategory | keep_chapter_titles | +0.007 [+0.002, +0.014] |
| subcategory | keep_legal_lines | +0.007 [+0.001, +0.012] |
| subcategory | tags_raw | +0.008 [+0.002, +0.016] |
| subcategory | links_off | +0.007 [+0.002, +0.012] |
| subcategory | separator | +0.007 [+0.001, +0.014] |
| subject_tags | len512 | -0.010 [-0.017, -0.004] |
| subject_tags | chunk_pool | -0.028 [-0.040, -0.016] |
| subject_tags | keep_legal_lines | -0.005 [-0.010, -0.001] |
| subject_tags | tags_off | -0.010 [-0.020, -0.003] |
| subject_tags | links_off | -0.004 [-0.008, -0.000] |
| editorial_format | boilerplate_off | -0.011 [-0.018, -0.006] |
| editorial_format | keep_chapter_titles | +0.006 [+0.004, +0.009] |
| editorial_format | tags_raw | +0.008 [+0.005, +0.011] |
| editorial_format | separator | +0.004 [+0.001, +0.008] |
| intent | len512 | +0.008 [+0.000, +0.014] |
| commercial_intent | len128 | -0.021 [-0.039, -0.004] |
| commercial_intent | keep_legal_lines | -0.011 [-0.021, -0.000] |
| commercial_intent | tags_raw | -0.013 [-0.025, -0.001] |
| commercial_intent | separator | -0.023 [-0.042, -0.004] |

![error codes](final_report/error_codes.svg)

| Head | System | G1 rows (of 50) | Observed accuracy | Accuracy if G1 rows were right |
|---|---|---|---|---|
| commercial_intent | A | 37 | 0.945 | 0.989 |
| intent | C1 | 26 | 0.855 | 0.943 |
| language | A | 33 | 0.875 | 0.929 |
| subcategory | C2 | 12 | 0.805 | 0.896 |
| subject_tags | C2 | 16 | 0.517 | 0.777 |

The adjusted accuracy treats every G1 row as a model success; the coder saw the model's prediction, so it is an optimistic upper bound (D146, D147).

The top three input ablations confirmed **on C2's best** configuration (D140; not rerun on the final C1), Δ vs the base run [95% CI], † = interval excludes 0:

| Head | Tags off | Boilerplate off | 512 tokens |
|---|---|---|---|
| category | −0.019 [−0.029, −0.012]† | +0.001 [−0.004, +0.007] | −0.002 [−0.006, +0.002] |
| subcategory | −0.019 [−0.028, −0.010]† | −0.009 [−0.015, −0.002]† | −0.009 [−0.014, −0.003]† |
| subject_tags | −0.009 [−0.016, −0.001]† | +0.008 [+0.003, +0.013]† | +0.005 [−0.003, +0.012] |
| editorial_format | −0.001 [−0.006, +0.004] | −0.002 [−0.006, +0.003] | +0.000 [−0.004, +0.005] |
| intent | +0.001 [−0.006, +0.009] | +0.007 [+0.000, +0.013]† | +0.005 [−0.001, +0.012] |
| commercial_intent | −0.018 [−0.033, −0.004]† (YouTube −0.073†) | +0.005 [−0.003, +0.014] | +0.000 [−0.020, +0.017] |

### Phase 7: creator profiles (validation)

Headline: creators whose posts are mostly public (D156); synthetic- and AI-finalised-majority creators sit at a ceiling (top-1 = 1.0), so the all-creator rows are secondary.

| System | Creators | Top-1 [95% CI] | Top-2 | Jaccard | Share MAE | Category-fit κ | Sponsored-heavy κ |
|---|---|---|---|---|---|---|---|
| A — public-majority (headline, D156) | 152 | 0.967 [0.934, 0.993] | 0.987 | 0.901 | 0.009 | 0.901 | 0.661 |
| B — public-majority (headline, D156) | 152 | 0.954 [0.914, 0.980] | 0.993 | 0.905 | 0.010 | 0.900 | 0.428 |
| B+ — public-majority (headline, D156) | 152 | 0.967 [0.934, 0.993] | 0.987 | 0.902 | 0.009 | 0.902 | 0.657 |
| C — public-majority (headline, D156) | 152 | 0.980 [0.954, 1.000] | 0.987 | 0.906 | 0.009 | 0.900 | 0.441 |
| A — all creators | 229 | 0.978 [0.956, 0.996] | 0.991 | 0.921 | 0.008 | 0.922 | 0.663 |
| B — all creators | 229 | 0.965 [0.939, 0.987] | 0.991 | 0.914 | 0.010 | 0.913 | 0.433 |
| B+ — all creators | 229 | 0.974 [0.948, 0.991] | 0.991 | 0.909 | 0.009 | 0.911 | 0.660 |
| C — all creators | 229 | 0.987 [0.969, 1.000] | 0.991 | 0.929 | 0.007 | 0.924 | 0.414 |

![creator stability](final_report/creator_stability.svg)

### Phase 8: extensibility

| Dimension | System | Zero-shot AP | Prototype k=20 | Head update k=20 | Head update k=100 | Full retrain |
|---|---|---|---|---|---|---|
| subcategory | B | 0.259 | 0.741 | 0.691 | 0.839 | 0.923 |
| subcategory | C | 0.150 | 0.774 | 0.775 | 0.846 | 0.940 |
| subject_tags | B | 0.203 | 0.541 | 0.611 | 0.738 | 0.850 |
| subject_tags | C | 0.239 | 0.584 | 0.586 | 0.783 | 0.891 |
| editorial_format | B | 0.089 | 0.412 | 0.068 | 0.547 | 0.876 |
| editorial_format | C | 0.274 | 0.561 | 0.237 | 0.624 | 0.892 |

![few-shot subcategory](final_report/fewshot_subcategory.svg)
![few-shot subject_tags](final_report/fewshot_subject_tags.svg)
![few-shot editorial_format](final_report/fewshot_editorial_format.svg)

**Balanced head update (D167, subcategory `restaurants_and_eating_out`).** A plain head update ranks the new label well (AP) but almost never predicts it; rescaling the k new rows to the average class weight fixes F1 without hurting the old labels (F1 of the new label, plain → balanced):

| System | k = 5 | k = 20 | k = 100 | Old-label macro-F1 at k = 100 |
|---|---|---|---|---|
| B | 0.00 → 0.07 | 0.00 → 0.28 | 0.08 → 0.55 | 0.616 |
| C | 0.02 → 0.11 | 0.01 → 0.20 | 0.13 → 0.53 | 0.650 |

### Phase 9: final validation leaderboard and selection

```mermaid
flowchart TD
    s0["Per dimension: finalists A, B / B+, C1<br/>(validation only, one refit platform)"] --> s1["Rank by pooled primary metric"]
    s1 --> s2{"Hard limits<br/>ECE ≤ 0.05<br/>no platform drop > 3 F1 vs runner-up<br/>throughput ≥ 5 posts/s"}
    s2 -- fails --> s1
    s2 -- passes --> s3{"Paired creator bootstrap:<br/>CI of the difference includes 0?"}
    s3 -- yes --> s4["Tie: the simpler family wins (A < B < C)"]
    s3 -- no --> s5["Best system wins"]
    s4 --> s6{"At most 2 families overall"}
    s5 --> s6
    s6 --> s7["Smallest total primary loss<br/>= selection record v1 (D172)"]
```

| Dimension | System | Validation pooled [95% CI] | Instagram | YouTube | ECE after |
|---|---|---|---|---|---|
| category | A | 0.887 [0.853, 0.906] | 0.929 | 0.859 | 0.015 |
| category | B | 0.858 [0.817, 0.882] | 0.871 | 0.828 | 0.005 |
| category | B+ | 0.874 [0.839, 0.895] | 0.920 | 0.840 | 0.007 |
| category | C1 | 0.882 [0.847, 0.905] | 0.930 | 0.850 | 0.010 |
| subcategory | A | 0.627 [0.598, 0.645] | 0.765 | 0.514 | 0.030 |
| subcategory | B | 0.613 [0.583, 0.629] | 0.706 | 0.519 | 0.049 |
| subcategory | B+ | 0.598 [0.573, 0.615] | 0.725 | 0.495 | 0.031 |
| subcategory | C1 | 0.658 [0.629, 0.674] | 0.783 | 0.554 | 0.021 |
| subject_tags | A | 0.719 [0.694, 0.731] | 0.748 | 0.600 | — |
| subject_tags | B | 0.683 [0.651, 0.697] | 0.732 | 0.552 | — |
| subject_tags | B+ | 0.669 [0.635, 0.684] | 0.740 | 0.510 | — |
| subject_tags | C1 | 0.740 [0.713, 0.752] | 0.839 | 0.597 | — |
| editorial_format | A | 0.838 [0.820, 0.857] | 0.948 | 0.738 | — |
| editorial_format | B | 0.829 [0.810, 0.846] | 0.928 | 0.739 | — |
| editorial_format | B+ | 0.826 [0.808, 0.843] | 0.942 | 0.722 | — |
| editorial_format | C1 | 0.863 [0.847, 0.879] | 0.958 | 0.779 | — |
| intent | A | 0.757 [0.735, 0.778] | 0.877 | 0.666 | 0.016 |
| intent | B | 0.762 [0.738, 0.781] | 0.877 | 0.685 | 0.012 |
| intent | B+ | 0.747 [0.723, 0.769] | 0.869 | 0.657 | 0.010 |
| intent | C1 | 0.791 [0.771, 0.809] | 0.896 | 0.731 | 0.015 |
| commercial_intent | A | 0.743 [0.677, 0.800] | 0.859 | 0.697 | 0.004 |
| commercial_intent | B | 0.682 [0.622, 0.737] | 0.703 | 0.581 | 0.008 |
| commercial_intent | B+ | 0.705 [0.650, 0.753] | 0.681 | 0.617 | 0.008 |
| commercial_intent | C1 | 0.717 [0.669, 0.770] | 0.886 | 0.653 | 0.017 |
| language | A | 0.738 [0.699, 0.775] | 0.750 | 0.699 | 0.015 |
| language | B | 0.704 [0.656, 0.745] | 0.723 | 0.664 | 0.013 |
| language | B+ | 0.706 [0.655, 0.747] | 0.807 | 0.668 | 0.007 |
| language | A char n-gram (Phase 5) | 0.741 [0.703, 0.777] | 0.736 | 0.708 | 0.010 |

![category leaderboard](final_report/leaderboard_category.svg)
![subcategory leaderboard](final_report/leaderboard_subcategory.svg)
![subject_tags leaderboard](final_report/leaderboard_subject_tags.svg)
![editorial_format leaderboard](final_report/leaderboard_editorial_format.svg)
![intent leaderboard](final_report/leaderboard_intent.svg)
![commercial_intent leaderboard](final_report/leaderboard_commercial_intent.svg)
![language leaderboard](final_report/leaderboard_language.svg)

Selection record v1, SHA-256 `4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487` (approved D172). Throughput on one 6-thread CPU worker (posts/s): A 115.2, B 22.4, C 13.2 (C: conservative lower bound, D171).

Commercial intent is A **+ the disclosure rule** (M4), although M4 is −0.006 [−0.013, −0.001] against A alone on validation: a deliberate trade-off fixed in the Phase 9 design before the test, so sponsored decisions are traceable to an explicit disclosure (auditability for brands); keeping the rule is an integration decision for the team (D180).

| Dimension | Chosen at ≥ 5 posts/s (D171) | Validation primary | At ≥ 25 posts/s (D166, sensitivity) |
|---|---|---|---|
| category | A (A) | 0.887 | A (A) |
| subcategory | C1 (C) | 0.658 | A (A) |
| subject_tags | C1 (C) | 0.740 | A (A) |
| editorial_format | C1 (C) | 0.863 | A (A) |
| intent | C1 (C) | 0.791 | A (A) |
| commercial_intent | A (A) | 0.743 | A (A) |
| language | A char n-gram (Phase 5) (A) | 0.741 | A char n-gram (Phase 5) (A) |

## 9. Cost and efficiency

C1 (`6965d8b6`): 118.3 M parameters, 0.67 M trained (LoRA), adapter 1.34 MB (fp16); 1,724 posts/s on an L4 GPU, 48.9 posts/s for the forward pass alone on CPU (D165).

Whole pipeline on one 6-thread CPU worker (AMD EPYC 7B12, 512 posts; preprocessing and the language model included), posts/s:

| Family | Used for selection | Length-sorted batches (supplementary, D168) |
|---|---|---|
| A | 115.2 | 100.5 |
| B / B+ | 22.4 | 20.0 |
| C1 | 13.2 | 19.2 |

C1's 13.2 posts/s (unsorted batches) is a conservative lower bound (D171); the budget is ≥ 5 posts/s, a full re-score of 155,607 posts in ≈ 8.6 h.

## 10. Test results (one-time run)

| Dimension | Chosen | Validation | Test [95% CI] | Instagram | YouTube | Real Instagram | Production today* | Chosen − production [95% CI] |
|---|---|---|---|---|---|---|---|---|
| category | A | 0.887 | **0.815** [0.769, 0.838] | 0.852 | 0.778 | 0.425 | 0.840 | -0.026† [-0.048, -0.001] |
| subcategory | C1 | 0.658 | **0.636** [0.601, 0.656] | 0.751 | 0.547 | 0.448 | 0.596 | +0.040† [+0.024, +0.069] |
| subject_tags | C1 | 0.740 | **0.677** [0.644, 0.697] | 0.784 | 0.544 | 0.399 | 0.429 | +0.247† [+0.226, +0.271] |
| editorial_format | C1 | 0.863 | **0.812** [0.786, 0.834] | 0.929 | 0.730 | 0.790 | 0.629 | +0.183† [+0.163, +0.204] |
| intent | C1 | 0.791 | **0.746** [0.715, 0.772] | 0.863 | 0.665 | 0.701 | 0.703 | +0.043† [+0.023, +0.064] |
| commercial_intent | A | 0.743 | **0.696** [0.645, 0.751] | 0.802 | 0.612 | 0.669 | 0.624 | +0.073† [+0.033, +0.125] |
| language | A char n-gram (Phase 5) | 0.741 | **0.735** [0.688, 0.776] | 0.843 | 0.684 | 0.722 | 0.703 | +0.032† [+0.012, +0.052] |

\*Production today: possible overlap with its training data; a reference only.

![validation vs test](final_report/validation_vs_test.svg)

![chosen vs production](final_report/chosen_vs_production.svg)

**C1 seeds** (seed 13 deployed; D160):

| Dimension | Seed 13 | Seed 14 | Seed 15 | Mean ± SD |
|---|---|---|---|---|
| category | 0.839 | 0.833 | 0.830 | 0.834 ± 0.004 |
| subcategory | 0.636 | 0.625 | 0.621 | 0.627 ± 0.007 |
| subject_tags | 0.677 | 0.654 | 0.683 | 0.671 ± 0.015 |
| editorial_format | 0.812 | 0.811 | 0.811 | 0.811 ± 0.000 |
| intent | 0.746 | 0.750 | 0.743 | 0.746 ± 0.004 |
| commercial_intent | 0.742 | 0.742 | 0.744 | 0.742 ± 0.001 |

**Abstain** (τ from validation, target coverage 0.90):

| Dimension | Coverage | Error, all | Error, kept |
|---|---|---|---|
| category | 0.862 | 0.111 | 0.053 |
| subcategory | 0.866 | 0.259 | 0.195 |
| intent | 0.857 | 0.210 | 0.157 |
| commercial_intent | 0.919 | 0.081 | 0.046 |
| language | 0.857 | 0.153 | 0.095 |

Category `unclear` (162 test posts, not a class): A abstains on **108** (66.7%); the rule gate caught 1 (precision 1.00, recall 0.006).

**Creator level** (234 test creators): top-1 0.923 [0.889, 0.957], top-2 0.957, category-share MAE 0.018, category-fit κ 0.854, sponsored-heavy κ 0.499.

### By label batch and label source

**category** (A vs C1; diagnostics only, D174)

| Split | Slice | Posts | A | C1 | C1 − A [95% CI] |
|---|---|---|---|---|---|
| validation | all | 16,310 | 0.887 | 0.882 | -0.004 [-0.019, +0.012] |
| validation | platform: instagram | 5,962 | 0.929 | 0.930 | +0.002 [-0.033, +0.021] |
| validation | platform: youtube | 10,348 | 0.859 | 0.850 | -0.009 [-0.028, +0.017] |
| validation | label source: ai | 8,201 | 0.908 | 0.910 | +0.002 [-0.012, +0.018] |
| validation | label source: imported | 8,109 | 0.862 | 0.851 | -0.010 [-0.028, +0.017] |
| test | all | 6,898 | 0.815 | 0.839 | +0.024† [+0.006, +0.045] |
| test | platform: instagram | 2,388 | 0.852 | 0.877 | +0.026 [-0.003, +0.078] |
| test | platform: youtube | 4,510 | 0.778 | 0.809 | +0.031† [+0.005, +0.068] |
| test | label source: ai | 4,737 | 0.799 | 0.836 | +0.037† [+0.018, +0.060] |
| test | label source: imported | 2,161 | 0.862 | 0.838 | -0.024 [-0.091, +0.023] |
| test | label batch: ai_26nov | 2,338 | 0.739 | 0.795 | +0.056† [+0.029, +0.096] |
| test | label batch: ai_earlier | 2,399 | 0.861 | 0.874 | +0.013 [-0.040, +0.046] |
| test | label batch: imported | 2,161 | 0.862 | 0.838 | -0.024 [-0.091, +0.023] |

**commercial_intent** (A vs C1; diagnostics only, D174)

| Split | Slice | Posts | A | C1 | C1 − A [95% CI] |
|---|---|---|---|---|---|
| validation | all | 16,215 | 0.743 | 0.717 | -0.026 [-0.074, +0.021] |
| validation | platform: instagram | 5,950 | 0.859 | 0.886 | +0.027 [-0.046, +0.092] |
| validation | platform: youtube | 10,265 | 0.697 | 0.653 | -0.043 [-0.105, +0.012] |
| validation | label source: ai | 8,106 | 0.760 | 0.797 | +0.037 [-0.026, +0.096] |
| validation | label source: imported | 8,109 | 0.691 | 0.561 | -0.130† [-0.166, -0.075] |
| test | all | 6,972 | 0.696 | 0.742 | +0.046† [+0.014, +0.080] |
| test | platform: instagram | 2,386 | 0.802 | 0.807 | +0.005 [-0.129, +0.114] |
| test | platform: youtube | 4,586 | 0.612 | 0.597 | -0.015 [-0.068, +0.085] |
| test | label source: ai | 4,811 | 0.715 | 0.797 | +0.082† [+0.033, +0.124] |
| test | label source: imported | 2,161 | 0.475 | 0.380 | -0.095 [-0.207, +0.087] |
| test | label batch: ai_26nov | 2,437 | 0.704 | 0.754 | +0.050† [+0.004, +0.102] |
| test | label batch: ai_earlier | 2,374 | 0.720 | 0.851 | +0.132† [+0.060, +0.181] |
| test | label batch: imported | 2,161 | 0.475 | 0.380 | -0.095 [-0.207, +0.087] |

## 11. Findings

1. **Simple models are strong here.** On validation A matched the fine-tuned model on category
   and beat it on commercial intent (C1 has no language head; A's character model won language);
   C1 won where labels are many or multi-label (subcategory, tags, format) and on intent.
2. **Rules add transparency more than accuracy.** Two rules passed the 0.90 precision bar (the
   disclosure rule and the other-Indic script rule); on validation they did not raise the chosen
   systems' scores (RQ3). For commercial intent the disclosure rule even costs −0.006
   [−0.013, −0.001] against A alone; it was kept on purpose, fixed in the Phase 9 design before
   the test (D166, D180), so every sponsored decision it makes is traceable to an explicit
   disclosure — an auditable reason for brands. Keeping it in production is for the team to
   decide at integration. An affiliate rule (precision 0.345) failed the bar and became a taxonomy
   question (D125).
3. **Calibration is cheap and works.** Every chosen system meets ECE ≤ 0.05 after temperature
   scaling; on test, abstaining on 8–14% of posts cuts the error on the rest by a quarter
   (subcategory) to a half (category).
4. **Creator profiles are stable.** Top-1 category matches the label-based profile for 92% of
   test creators; the sponsored-heavy flag is the weakest output (few positives).
5. **New labels can be added cheaply.** On C's vectors, a head update with 100 examples reaches
   about 90% of a full retrain's AP for a new subcategory and tag (0.846 / 0.940, 0.783 / 0.891);
   a new editorial format lags (0.624 / 0.892) (Phase 8).
6. **Label quality limits the headline.** About half of sampled validation errors on the weak
   heads were coded as label problems (D145–D147), and the test drop for category sits in one
   label batch (26 Nov).
7. **Team finding — truncated Devanagari hashtags.** The platform adapters store Devanagari
   hashtags cut at the first vowel sign (97.6% of stored Devanagari tags in train are such
   fragments). `preprocess_v2` drops the fragments and reads the full tags from the caption;
   production today uses the fragments.

## 12. Limitations

- **Label noise (D147).** One coder, who saw a model's suggestion; about half of the sampled
  validation errors on the weak heads were coded as label problems. AI-finalised labels are not
  human-verified.
- **Synthetic Instagram.** Most Instagram posts are synthetic; platform and provenance are
  confounded, and the real-Instagram test slice is small (258 posts, 17 creators).
- **The test set is spent.** It informed no choice, but its results are now known; the open A vs
  C1 question needs a fresh labelled test set (D175).
- **Test labels are uneven.** The 2,500 posts labelled on 26 Nov behave differently from earlier
  labels, and the category `unclear` label exists only there.
- **Platform effects.** Logistic-regression fits differ slightly across CPU platforms (D119); all
  finalists were refit on one platform (D124).
- **Tags and formats: precision is a lower bound** (D74): a label missing from a labelled post
  counts as a negative.
- **A post-hoc choice.** Excluding kNN from the B+ − B structured-features verdict was decided
  after the results were seen (D104, D110).
- **Learning curve: one seed per point**, and early stopping with patience 2 on a creator
  holdout can end a run before its best epoch.
- **Python version.** The refit and the test ran on Python 3.13 (Colab); production runs 3.12 —
  a parity check is an integration step (D172).
- **Intra-rater agreement** (25-item self-recheck of the error coding, same coder after a gap; D184): primary code 68% [48%, 84%], Cohen's κ 0.55 [0.28, 0.77]; G1 vs not-G1 84% [68%, 96%], κ 0.68 [0.34, 0.92] (G1 on 11 items the first time, 11 on the recheck). Moderate consistency on the exact code, better on gold-wrong vs not; it measures consistency, not the anchoring bias (D147).
- **Deviations.** Listed below; none was decided after seeing test data.

### Deviations from the protocol (§9)

| Date | Change | Reason |
|---|---|---|
| 2026-11-26 | preprocess_v2 typed-link coverage is 87.2%, below the 90% target; accepted | The committed `link_domains_v1.yaml` lists only domains used by ≥ 5 train creators plus public platforms; creator-owned domains stay private (local file only) and are typed by URL patterns or left `other` |
| 2026-11-26 | No pre-change `pg_dump` was taken before the `freeze_prep_2026-11-26` annotation steps | The planned step-7 backup file is not present in `~/brandbridge_backups` |
| 2026-11-26 | Model C tuning (C1) runs on a T4 GPU instead of an L4 (D107) | No L4 or A100 capacity on Colab |
| 2026-11-26 | Model C gains one structured-features trial: A's structured features before the category and commercial-intent heads only, on the best text-only configuration (D109) | Phase 3 B+ − B: structured features helped only those two dimensions with trained heads |
| 2026-11-26 | Keep rule of the structured-features trial updated (D111, replaces the rule in the entry above) | Project owner's instruction: Phase 3 verdict shape |
| 2026-11-27 | Model C: up to 10 epochs with early stopping (patience 2) on the creator holdout for C2 and one extended C1 trial, instead of the design's 3–5 epochs (D127); comparisons and selection use C's single best configuration (D129) | Every C1 trial peaked at its last epoch on the holdout (decided from holdout curves, not validation); one model serves all heads |
| 2026-11-27 | The multi-task vs single-task ablation (category, format; section 7) is dropped from this experiment and moved to the follow-up experiment (D154) | Time; the GPU budget goes to the seeds, the Phase 8 retrain, the learning curve, cost and export |
| 2026-11-28 | Throughput budget (section 6, hard limit 3) replaced: D166's ≥ 25 posts/s → **≥ 11 posts/s** for the whole pipeline on one 6-thread CPU worker (D169) | The 25 posts/s figure was ad hoc; the requirement is a full re-score of all 155,607 posts within 4 hours by the background worker that scores posts after sync (not live). Decided after the first throughput results (A 115.2, B 22.4, C1 13.2 posts/s) but before the selection record and any test run |
| 2026-11-28 | Throughput budget set again: **≥ 5 posts/s** for the whole pipeline on one 6-thread CPU worker (D171), replacing D166's 25 posts/s and the entry above (≥ 11 posts/s, D169) | Background worker after sync, not live: a full re-score of 155,607 posts takes ≈ 8.6 h at 5 posts/s (overnight backfill), a new creator with 500 posts ≈ 100 s. Decided before the selection record and any test run, with the throughput results known |

## 13. Decisions summary

Full text: [DECISIONS.md](DECISIONS.md).

| Phase | Decisions |
|---|---|
| 0–2 | 65 |
| 3 | 29 |
| 4 | 34 |
| 5 | 12 |
| 6 | 12 |
| 6 (addendum) | 1 |
| 7 | 5 |
| 8 | 4 |
| 8 (addendum) | 1 |
| 9 | 14 |
| 10 | 7 |

<details><summary>All decisions (first sentence)</summary>

| Id | Phase | Decision |
|---|---|---|
| D01 | 0–2 | **D01 [setup] Research only; production untouched.** No `model_versions` rows, no worker/API/`content_item_predictions` changes, Output01/02/03 code and packages unchanged |
| D02 | 0–2 | **D02 [setup] Two branches:** `feature/content-understanding-foundations` (migration 0019 view, `prose_groups.py`, `commercial_review.py`, tests) → PR to main; `feature/content-understanding` for the experiment (no PR un |
| D03 | 0–2 | **D03 [setup] Paths:** code `backend/app/ml/training/content_understanding/`; config inside the package, SHA-256 pinned; notebooks `notebooks/model_experiments/content_understanding/`; docs `docs/ml/content-understanding |
| D04 | 0–2 | **D04 [setup] Split source of truth = `creator_profiles.ml_split`** (creator-level profile split); `prose_groups` default changed from `annotation.dataset_membership` to profile |
| D05 | 0–2 | **D05 [setup] `annotation` schema stays local-only;** the frozen Parquet export + manifest is the contract. |
| D06 | 0–2 | **D06 [setup] Environment pins:** Python 3.12 (CI parity; venv rebuilt from 3.13), torch 2.6.0, transformers 4.48.3 (worker versions), peft 0.14.0, accelerate 1.3.0, hdbscan 0.8.40, regex and pyyaml at worker pins; nbstr |
| D07 | 0–2 | **D07 [setup] Production reference row:** Output01/02/03 scored offline as "production today (possible overlap)" — may have been trained on posts now in validation/test, so scores may be optimistic; only dimensions they  |
| D08 | 0–2 | **D08 [setup] Data privacy on Drive:** private folder in the Colab Pro account, no shared links; creator ids salted-hashed (salt only on the local machine); no handles or names in model text. |
| D09 | 0–2 | **D09 [setup] Experiment taxonomy:** pinned copy of `brandbridge_taxonomy_v1_1_draft_defs_d1.json` (SHA-256 `ae44cc73…`) in the package config; app `app/core/taxonomy/` untouched |
| D10 | 0–2 | **D10 [setup] Category = 14 trained classes;** `unclear` is the rule-gate output (taxonomy has 15 terms). |
| D11 | 0–2 | **D11 Annotation closed.** Test annotation stopped at 2,500 of 18,396 selected posts; 15,896 left for a later, separately labelled test evaluation. |
| D12 | 0–2 | **D12 Drafts discarded:** T006 (280/500), T007 (48/500), T008 (180/500) partial; T037 complete but 43 of 302 required independent reviews missing |
| D13 | 0–2 | **D13 C041 saved (all 500: 474 train/val + 26 test; 384 fills).** 42 posts changed after the writer's snapshot → checked against current rows (`--current-snapshot`); no field overlap, nothing skipped; the 3 "wrong home c |
| D14 | 0–2 | **D14 Label source:** the C041 writer re-marked 341 imported rows as AI-finalised; `label_source_pre_freeze` added and used for the label-source slice |
| D15 | 0–2 | **D15 T005 corrections applied** (2 test posts, second-reviewer agreed); old versions kept. |
| D16 | 0–2 | **D16 Field states:** new key `field_metadata.field_state` (`field_state_v1`) for all 7 dimensions; 98,377 new version rows; one run per step under `freeze_prep_2026-11-26` (`_c041`, `_t005_corrections`, `_field_state`); |
| D17 | 0–2 | **D17 Masks (not_annotated):** intent 9,611 (`promote_ambiguous` 8,520 + 212 test; `not_applicable` 879); subcategory 1,388 reviewed-empty + 374 pending; commercial 923 reviewed_unresolved; pending tags 104, formats 37,  |
| D18 | 0–2 | **D18 Tags and formats trained positives-only;** reviewed-empty tag (3,543) and format (3,593) posts kept as `reviewed_empty` but not used as negatives |
| D19 | 0–2 | **D19 Category `unclear` (162, test only) = labeled gate label;** excluded from 14-class training/scoring |
| D20 | 0–2 | **D20 Language `unclear` (1,108) = labeled** (real class) |
| D21 | 0–2 | **D21 Re-annotation list:** 258 masked-intent posts with commercial = organic (239 promote-null + 2 test + 17 not_applicable), ids saved locally. |
| D22 | 0–2 | **D22 Consistency issues not fixed (annotation closed):** 858 tag–subcategory duplicate posts (pairs `family_and_relationships`, `religion_and_devotion`); prose-group label conflicts (e.g |
| D23 | 0–2 | **D23 dataset_v1 frozen:** 98,377 posts (train 75,007 / validation 16,310 / test 7,060); trainval SHA `78edfc1e…`, test SHA `7e1a43d5…`; test in a sealed file, readable only with `allow_test=True` by the Phase 9 script. |
| D24 | 0–2 | **D24 Support policy result:** all labels trainable; low support (fails measurable rule): 23 subcategories, 34 tags, 1 format (`haul_and_try_on`) |
| D25 | 0–2 | **D25 Held-out labels confirmed:** restaurants_and_eating_out 895/141 train, 266/32 val; street_food 537/121, 128/27; comparison 1,827/414, 334/85 (posts/creators). |
| D26 | 0–2 | **D26 `has_title` = 0 of 62,522 YouTube posts** → dropped as a slice; title effect checked on app-synced posts after integration |
| D27 | 0–2 | **D27 Freeze-prep scripts** archived on private Drive only (SHA `94932c89…cdbd12e05`), not in git (contain test annotation rows). |
| D28 | 0–2 | **D28 [deviation] No pre-change backup** before freeze-prep was taken; the post-freeze `pg_dump` is the restore point |
| D29 | 0–2 | **D29 "Lab Station" renamed "Monastery"** (`/monastery`, `monastery_snapshot_vN.json`). |
| D30 | 0–2 | **D30 Protocol v1 locked** (`PROTOCOL.md`, SHA `e8a2fe4c…`, commit `fd342c9`), hash in the dataset manifest notes. |
| D31 | 0–2 | **D31 Statistics defaults:** ECE 15 bins; bootstrap 1,000 resamples by creator for validation, 2,000 for the one-time test. |
| D32 | 0–2 | **D32 Throughput budget** still open; must be set before the Phase 9 selection record, otherwise selection limit 3 is skipped and logged. |
| D33 | 0–2 | **D33 Held-out labels** are normal labels in Phases 3–7, hidden only in Phase 8. |
| D34 | 0–2 | **D34 Reuse:** Output01 regexes, generic-tag list and disclosure patterns imported unchanged; production Output01 untouched; pinned e5 tokenizer verified by hash. |
| D35 | 0–2 | **D35 Stored hashtags:** dataset_v1 already contains `metrics_json.hashtags` (0 mismatches on 91,317 posts); no re-export. |
| D36 | 0–2 | **D36 Link-domain list:** committed list = domains with ≥ 5 train creators + well-known public platforms; creator-owned domains typed by URL pattern or `other`; full top-200 kept local |
| D37 | 0–2 | **D37 [deviation] Typed-link coverage 87.2% < 90% target,** accepted — creator-owned domains kept private |
| D38 | 0–2 | **D38 Gate keeps Output01 meaning** (content hashtags count as judgeable); `body_empty` flag added; 376 body-empty + content-tag posts (mostly travel, music & dance) |
| D39 | 0–2 | **D39 Inputs stored at 128 / 256 / 512 tokens;** default 256 |
| D40 | 0–2 | **D40 Template** `query: {body} \/ Tags: {tags}`; Output01 `</s>` separator kept as a Phase 6 ablation switch. |
| D41 | 0–2 | **D41 Private fields** (`raw_handles`, removed-line text) in a separate `features_private.parquet`; 0 of 91,317 model inputs contain a handle or email. |
| D42 | 0–2 | **D42 Hashtag prior:** 5 creator folds within train; validation from all train; smoothing and minimum count (≥ 5 train posts). |
| D43 | 0–2 | **D43 Boilerplate rules:** word caps added to subscribe/contact rules (saved ~160 content lines per 1,900 YouTube posts); rules read lines with URLs masked (`t.me` false contact match fixed). |
| D44 | 0–2 | **D44 Chapter lines removed** (category keyword only in chapter lines: 0.1% < 2% decision rule); "keep chapter titles" = Phase 6 ablation. |
| D45 | 0–2 | **D45 Legal-disclaimer lines removed;** main source of keyword-only-in-removed-lines (377 posts; overall 1.4% train / 1.8% val YouTube); "keep legal lines" = Phase 6 ablation. |
| D46 | 0–2 | **D46 Handle masking fixes:** handles glued to words or other handles, and emails, now masked as `@user`; inserted words get spaces (`@<name>#tag` bug). |
| D47 | 0–2 | **D47 Hand check passed:** 150 train captions (100 YouTube, 50 Instagram), all OK → 0% over-removed, 0% under-removed (targets ≤ 2% / ≤ 10%). |
| D48 | 0–2 | **D48 Hashtag fixes (`8774e88`):** a tag must start with a letter or digit (keycap `#️⃣` no longer a tag) |
| D49 | 0–2 | **D49 `Links:` mini-section (≤ 8 tokens)** with distinct link types + "affiliate link"; template `query: {body} \/ Tags: … \/ Links: …`, empty sections omitted, fitted before body truncation (`8774e88`) |
| D50 | 0–2 | **D50 Generic hashtag stoplist (`8774e88`):** viralshort, shortfeed, instagramreels, reelsviral, youtubeindia, hindishorts, hindi → generic; `language_hashtag` flag feature for the language model; `#️⃣`, `मह` rejected (a |
| D51 | 0–2 | **D51 Ablation switches registered (`8774e88`):** keep chapter titles; keep legal lines; `</s>` separator. |
| D52 | 0–2 | **D52 [finding, for the team] Platform-stored Devanagari hashtags are truncated** at the first vowel sign (97.6% of stored Devanagari tags in train, often to one letter) by the platform adapters; production Output01 merg |
| D53 | 0–2 | **D53 Hand-check verdicts preserved** as `handcheck_v1_filled_2026-11-26.csv`; the sheet is not regenerated after the rebuild. |
| D54 | 0–2 | **D54 preprocess_v2 frozen** at code commit `8774e88` (freeze record `7266710`): manifest with hashes of `preprocess_v2.json`, `link_domains_v1.yaml`, `hashtag_stoplist_v1.json` and all feature/artifact files; test not p |
| D55 | 0–2 | **D55 Effect of the Links section:** YouTube affiliate signal in the model input 50.4/78.1/87.7% → **91.4/97.9/99.5%** at 128/256/512; brand-sponsored unchanged (YouTube 98.9%, Instagram 99.9% at 256) |
| D56 | 0–2 | **D56 Hashtag statistics after fixes:** 8,085 truncated stored fragments dropped (2,770 posts); generic tags per post YouTube 0.68, Instagram 0.30; content tags per post YouTube 8.95; 172 language hashtags learned from t |
| D57 | 0–2 | **D57 Metrics module is new** (`app/ml/evaluation/metrics.py` is an empty ranking placeholder) |
| D58 | 0–2 | **D58 Search budget = ≤ 20 trials per approach-variant × dimension** (e.g |
| D59 | 0–2 | **D59 Same input for all approaches** (`model_input_256`; A uses it too); language uses `language_input` |
| D60 | 0–2 | **D60 Early stopping** (MLP now, model C later) on a 10% creator-held-out slice of train; validation never used to stop training. |
| D61 | 0–2 | **D61 Weak-negative weight** for positives-only tags/formats tuned in {0.1, 0.3, 1.0}, inside the trial budget. |
| D62 | 0–2 | **D62 Encoder on Colab:** the staged pinned e5 folder is copied to the private Drive and its hashes verified there (no Hugging Face download) |
| D63 | 0–2 | **D63 Production reference** (Output01/02/03) run on Colab from bundles copied to the private Drive (local disk too small); bundles unchanged, a wrapper fixes their paths; not blocking the other baselines |
| D64 | 0–2 | **D64 Git holds** per-run `config.yaml` + `metrics.json` and the leaderboard; predictions, vectors and models stay on Drive/local. |
| D65 | 0–2 | **D65 Repo decision log** `docs/ml/content-understanding/DECISIONS.md` created from this log (D01–D56) and appended from Phase 3 on. |
| D66 | 3 | Trial budget: at most 20 trials per approach-variant × dimension (B-probe, B-kNN, B-MLP, B+ heads each count separately); the same rule for every approach; every trial is logged in `runs_index.parquet`, failed ones inclu |
| D67 | 3 | Every approach reads `model_input_256` from preprocess_v2; the language heads read `language_input` (cleaned body only). |
| D68 | 3 | Early stopping uses a 10% creator-held-out slice of train (stable hash of the pseudonymised creator id), never validation; the same slice is used for model C. |
| D69 | 3 | Tags and formats are trained positives-only on posts that have at least one tag (format); other labels on the same post are weak negatives whose weight is tuned in {0.1, 0.3, 1.0} inside the trial budget. |
| D70 | 3 | Production reference (Output01/02/03, "production today (possible overlap)") runs on Colab from bundles copied unchanged to the private Drive folder, through a path wrapper; it never blocks the other baselines |
| D71 | 3 | Frozen e5 vectors: the staged pinned encoder folder is copied to the private Drive and its hashes verified there; encoding calls the sentence-transformers model directly with `max_seq_length=256`, inputs that already sta |
| D72 | 3 | Git holds per-run `config.yaml` + `metrics.json` under `experiments/2026-11-26_content-understanding/results/` and the leaderboard under `docs/ml/content-understanding/`; predictions, vectors and models stay on Drive / l |
| D73 | 3 | Format macro-F1 is reported as a secondary metric (primary stays micro-F1 on posts with a format). |
| D74 | 3 | For tags and formats, a label absent from a labelled post counts as a negative when scoring, so precision (and F1) is a lower bound; recall@k is reported beside it. |
| D75 | 3 | Headline macro-F1 uses measurable labels only, from `support_policy_v1.json` (computed by the dataset card's verified rebuild, so the test file is never opened); low-support labels are reported separately per label. |
| D76 | 3 | Large artifacts (vectors, models, predictions beyond the local working set) live on Drive / Colab; local work stops and reports if free disk drops below 3 GB. |
| D77 | 3 | The 9 empty, gated posts whose preprocess_v2 input is exactly `query:` are embedded as they are; the embedding guard accepts `query:` as well as `query: …` (preprocess_v2 stays frozen). |
| D78 | 3 | The Phase 3 background job loaded its code at commit `3cbb573`; runs started after later commits record those later SHAs, but execute the code loaded at the start |
| D79 | 3 | Production reference maps production's final decisions onto our labels: Output01 top-3 category scores, its subcategory, listed tags / formats (threshold: listed), intent; Output02's final commercial decision (rules firs |
| D80 | 4 | Model C LoRA (C1) targets attention q, k, v, o: modules `query`, `key`, `value` and `attention.output.dense` of the BERT encoder (not the feed-forward `output.dense`); alpha = 2 × rank, dropout 0.1; recorded in each run' |
| D81 | 4 | Model C grids: C1 = rank {8, 16} × LoRA lr {1e-4, 2e-4, 4e-4} × weak-negative {0.1, 0.3}; C2 = encoder lr {1e-5, 2e-5, 4e-5} × head lr {5e-4, 1e-3} × weak-negative {0.1, 0.3}; then 4 variants on each best (focal BCE, asy |
| D82 | 4 | Model C training details: subcategory trained over the gold category's children only (label smoothing over those children), inference p(cat)·p(sub\/cat); early stopping on the mean primary metric across heads on the 10%  |
| D83 | 4 | **D83 Production reference runs locally** after A finishes (both pinned bundles and their Python 3.12.16 environments already exist locally; Colab's 3.12.13 may be refused; no extra disk) |
| D84 | 4 | **D84 Frozen-e5 vectors** cached on Drive (`vectors/frozen_e5_v1/`, 137 MB); Colab-vs-local parity cosine ≥ 0.9995. |
| D85 | 4 | **D85 Early observation:** keyword cues help zero-shot (tags macro-F1 0.334 vs 0.272 with names only). |
| D86 | 4 | **D86 GPU:** Colab Pro, **L4** as the default for all compared C trials (one GPU type for the whole grid, recorded in env.json); A100 only if L4 unavailable; T4 as fallback with resume |
| D87 | 4 | **D87 Budget:** ≤ 20 trials per variant (C1 LoRA, C2 top-4; C3 full only if budget allows, ≤ 6); proposed grids 16 + 16; then 3 seeds for the overall best |
| D88 | 4 | **D88 Early stopping:** mean primary metric across heads on the 10% creator-held-out slice of train; holdout-tuned thresholds used only for stopping; validation metrics use Phase 3 cross-fitting. |
| D89 | 4 | **D89 Hashtag dropout (p = 0.3):** training only, input re-rendered with the frozen preprocess_v2 `build_input` and pinned tokenizer, deterministic per seed and epoch; validation uses `model_input_256` unchanged. |
| D90 | 4 | **D90 LoRA targets:** attention q, k, v, o projections (record in config); base weights frozen and hash-checked at export; matching/search encoder never modified. |
| D91 | 4 | **D91 Runs and checkpoints on Drive** (`runs_p4/`, last + best only, atomic writes, resume from last complete epoch); git holds config + metrics + Phase 4 leaderboard only. |
| D92 | 4 | **D92 Code delivery to Colab:** script builds `repo_<sha>.tar.gz` from a clean commit and copies it to the private Drive folder with its SHA-256. |
| D93 | 3 | Docker Desktop is quit while Phase 3 runs locally; `bb-local-db` was stopped cleanly first (shutdown checkpoint) and stays down until the project owner says otherwise. |
| D94 | 3 | Locally, B+ kNN and B+ MLP finish; approach A is not run on the local machine |
| D95 | 3 | Approach A runs on a Colab CPU High-RAM runtime through `03_run_A.ipynb`, writing to its own Drive folder `runs_p3_A/` with its own `runs_index.parquet`; it is merged into the local Phase 3 index afterwards (`runs.merge_ |
| D96 | 3 | A's parallelism: joblib (loky, `n_jobs=-1`) across a dimension's single-label trials and across the one-vs-rest labels of tags / format; every fit runs with one BLAS thread, so results equal a serial run exactly (unit-te |
| D97 | 3 | Caches in `~/Library/Caches` are cleared only if free disk falls below 3 GB again after Docker is quit, and only after the list has been shown to the project owner. |
| D98 | 3 | A on Colab: the train / validation matrices are sliced once per dimension and shared by its trials; the number of parallel workers is set from free RAM and each fit's estimated memory (lbfgs keeps about 24 copies of the  |
| D99 | 3 | A's memory estimate is corrected after a second out-of-memory stop on a 54.8 GB High-RAM runtime: a subcategory fit needs about 9.5 GB (L-BFGS-B work array ≈ 28 × 37M coefficients, plus lbfgs' float64 copy of the trainin |
| D100 | 3 | `run_A` saves and prints each single-label trial as soon as its fit ends (joblib `return_as="generator_unordered"`, results tagged with their position), instead of after the whole dimension; results are unchanged (unit-t |
| D101 | 3 | Approach A is complete: 58 trials over the 7 dimensions, merged from Drive `runs_p3_A/` into the local index (`merge_runs`; no duplicate rows from the two concurrent sessions) |
| D102 | 3 | The production reference ran locally on CPU (not on Colab as planned in D70) from the local bundles and runtimes, unchanged, at commit `07e5d96`, writing to its own runs folder that was then merged |
| D103 | 3 | 109 runs carry `git_dirty = True`: 95 B and 7 B+ from the long background job (D78), and the 7 production-reference runs, whose working tree differed only in the run notebooks (Colab outputs, removed at commit by nbstrip |
| D104 | 3 | Structured features (B+ − B) are judged over the trained heads only (probe and MLP, as in model C): *helps* if one gains significantly (pooled creator-bootstrap CI excludes 0) and none loses, *hurts* in the mirror case,  |
| D105 | 3 | The Monastery snapshot quotes synthetic validation posts only; public posts are never quoted in a committed file. |
| D106 | 3 | Leaderboard: "best candidate" excludes the production reference (shown in its own column; it may have been trained on validation posts); the reference's tags / formats are rescored at its listed-label threshold (as in D7 |
| D107 | 4 | Deviation from D83: C1 runs on a T4 (no L4 or A100 was free) |
| D108 | 4 | Model C code is identical in the archives `ad10689`, `1dd1594` and `cb17674` (only approach A, `merge_runs`, A's encoder-free staging and a notebook warning text changed); a run's config hash does not include the commit, |
| D109 | 4 | Structured features in model C (from the Phase 3 B+ − B result, D104): ONE extra trial on the best text-only C configuration, with A's structured features concatenated only before the category and commercial-intent heads |
| D110 | 3 | Note on D104: excluding kNN from the B+ − B verdict was decided post hoc, after the results were seen |
| D111 | 4 | Replaces D109's keep rule and fixes its timing |
| D112 | 5 | Commercial rules (first match wins, `rule_name`): C1 disclosure → brand_sponsored, C2 affiliate → affiliate_marketplace, C3 self-selling → self_promotion; no organic rule; patterns in the pinned `config/commercial_rules_ |
| D113 | 5 | C1 uses the sponsorship disclosure patterns only; affiliate wording (`#affiliate`, "affiliate link(s)", "commission(s) earned") moves to C2 |
| D114 | 5 | Commercial modes (RQ3): M1 model only, M2 rules first and a model trained on non-firing posts for the rest, M3 rule flags as model features, M4 hybrid (M1 overridden where a kept rule fires); `decided_by` RULE / MODEL /  |
| D115 | 5 | The romanised-Hindi word list for the Latin-only language model is built from train only (log-odds Hinglish vs English), keeps a word only if it appears in ≥ 10 train creators, and is committed. |
| D116 | 5 | Intent `unclear` posts (422 in validation) have no stored Phase 3 predictions and models were not saved, so the best intent systems (A, best B, B+) are refit once from their stored configurations to score all intent post |
| D117 | 5 | C1 uses the sponsorship disclosure hashtags plus only the two sponsorship lines that reach 0.90 on train ("paid partnership" 105/105, "in collaboration with" 0.95); weaker sponsorship lines are left out ("sponsored by" 0 |
| D118 | 5 | Language: script-rule thresholds chosen on train (highest train precision per rule) and frozen in `language_rules_v1.yaml` |
| D119 | 5 | A's logistic regressions (lbfgs, tol 1e-3) are not bitwise reproducible across platforms: refitted on macOS ARM, the Colab (Linux x86) runs agree on 99.4% (commercial) and 97.6% (intent) of argmax decisions; the B / B+ M |
| D120 | 5 | Commercial M2 and M3 retrain each system once with its Phase 3 best parameters (inside the budget); M3 appends all three rules' match flags (C1–C3, kept or not) as standardised features, since rules used as features need |
| D121 | 5 | Temperature scaling keeps zero-probability classes at zero (softmax of log p / T with log 0 = −∞) |
| D122 | 4 | Resuming a model C trial on the GPU failed ("RNG state must be a torch.ByteTensor"): `torch.load(map_location="cuda")` moved the saved RNG ByteTensors to the GPU |
| D123 | 5 | Replaces D115's "is committed": the romanised-Hindi word list (1,081 words) is kept local (`data/content_understanding/phase5/`, git-ignored) and on the private Drive; git keeps only its SHA-256 (`config/romanised_hindi_ |
| D124 | 9 | Before the selection record, every finalist is refitted and scored on ONE recorded platform (Colab CPU high-RAM) with fixed thread counts and solver settings recorded per run; calibration and abstain thresholds are re-fi |
| D125 | 5 | Taxonomy v1.2 guideline question recorded in `taxonomy_v1_2_notes.md`: affiliate wording / links appear mostly on organic posts (~24% labelled affiliate on train; affiliate rule validation precision 0.345) — define `affi |
| D126 | 4 | Replaces D81's C2 grid, decided from C1's results: C2 fixes weak-negative weight 0.1 (C1: 0.1 ≥ 0.3 > 1.0 at every learning rate; weak-neg 1.0 variant 0.7294 vs 0.7386) and takes C1's best loss (asymmetric: 0.7447 vs foc |
| D127 | 4 | Protocol deviation from the Phase 4 design's 5-epoch limit ("3–5 epochs"): C2 trials and ONE extended C1 trial (C1's best single configuration: rank 16, lr 4e-4, weak-neg 0.1, uncertainty weighting) run up to 10 epochs w |
| D128 | 4 | Replaces D126's 7th C2 trial: the extra trial on the best C2 base trial is uncertainty head weighting (C1's best variant overall, 0.7495), not the asymmetric loss |
| D129 | 4 | Comparisons and selection use C's SINGLE best configuration (one multi-task model: the trial with the best validation mean primary over heads), not the best trial per head; the per-head maxima are reported only as an upp |
| D130 | 6 | Phase 6 input variants without touching preprocess_v2's frozen config: an optional extra-ablations input to `load_assets` (`config/preprocess_v2_phase6_ablations.json`) and an off-by-default `line_rules_off` switch in th |
| D131 | 6 | Phase 6 vectors are embedded on Colab CPU high-RAM (`04_embed_ablations.ipynb`) alongside C2, float32 compute stored as float16; the `default` input is re-embedded the same way and is the baseline of every ablation (neve |
| D132 | 4 | Two C2 trials ran on an older archive (5 epochs) before the restart on `b64813a`: `afb616c8` finished (encoder lr 1e-5, head lr 5e-4, 5 epochs; holdout 0.688) and `006367bd` was interrupted at its start |
| D133 | 6 | Replaces D131's device: the Phase 6 variants are embedded on a T4 GPU (fp16, as the Phase 3 vectors), not on CPU (the CPU `default` took 63 min on 8 threads, ~12 h for all 11) |
| D134 | 4 | GPU queue after C2: (1) the extended C1 trial (`tune` C1, D127); (2) the structured-features trial (`MODE = "structured"`, D109 / D111; mode added to `02_train_c`); (3) seeds, learning curve, multi- vs single-task, cost, |
| D135 | 4 | C2 result (9 finished trials: the 7 of D127 / D128 plus the 2 five-epoch trials of D132): the single best configuration is C2 encoder lr 4e-5, head lr 1e-3, weak-neg 0.1, BCE, uncertainty weighting, up to 10 epochs (vali |
| D136 | 4 | Best value on a grid boundary: C2's best base learning rates (encoder 4e-5, head 1e-3) were both at the edge of the D126 grid, so two edge-extension trials are added: encoder 8e-5 / head 1e-3 and encoder 4e-5 / head 2e-3 |
| D137 | 4 | Conditional uncertainty follow-up, automatic in `c2_edge`: if the better edge trial beats the best C2 base trial (equal weighting; trial 6, encoder 4e-5 / head 1e-3, validation mean primary 0.7589), ONE extra trial = tha |
| D138 | 6 | Phase 6 Part B ran on CPU: the best Phase 3 B head per dimension (MLP averaged over seeds 13–15, probe deterministic) on the `phase6_gpu` vectors (L4, all 11 variants; CPU-vs-GPU `default` cosine ≥ 0.9999995), language b |
| D139 | 6 | Multiple comparisons in Phase 6: every paired comparison reports a two-sided bootstrap p-value (+1 correction) beside its 1,000-resample CI; Holm (family-wise) and Benjamini–Hochberg (FDR) adjustments are applied per fam |
| D140 | 6 | The top 3 Phase 6 input ablations are confirmed on C (protocol section 7): Tags section off, boilerplate off and 512 tokens, each on C2's best text-only configuration with the same seed (`MODE = "c_ablations"`) |
| D141 | 6 | Decision rules for tags and formats |
| D142 | 4 | The extended C1 trial (best config, up to 10 epochs) reached validation mean 0.7699 (5 epochs: 0.7495) and again peaked at its last epoch, so ONE more C1 trial runs C1's best single configuration with up to 15 epochs, pa |
| D143 | 4 | Fixed BEFORE the 15-epoch C1 result: the C1 vs C2 choice compares the single best text-only configuration of each by validation mean primary (mean over the six heads) with a paired creator bootstrap (shared resamples, 1, |
| D144 | 4 | The structured trial's verdict (D111) applies to whichever variant is chosen: if it is kept, the final configuration is the chosen variant's best text-only configuration + structured features before the category and comm |
| D145 | 6 | Error sheet coded by the project owner (250 rows, one coder; counts in `phase6_error_codes.md`, the sheet stays on the private Drive) |
| D146 | 6 | Label-noise analysis of the coded sheet (analysis only, no label changes; `phase6_error_codes.md`) |
| D147 | 6 | Caveats attached to the error analysis and to every later result: single coder; the coder saw the model's prediction (anchoring can inflate G1); the 25-item self-recheck measures consistency, not this bias; the future go |
| D148 | 6 | Commercial intent is the first priority for the blind gold set and for guideline work (37 / 50 sampled errors coded gold-wrong; the affiliate_marketplace vs organic question in `taxonomy_v1_2_notes.md`), then language an |
| D149 | 7 | Phase 7 primary metric: the protocol names primary-niche top-1 / top-2 agreement as the creator-profile primary (section 4), so the protocol applies — top-1 niche agreement is primary, content-area Jaccard the key second |
| D150 | 7 | Recency half-life H ∈ {90, 180, 365, ∞} days is judged on public-only and synthetic-only profiles separately (most validation creators mix both: 181 / 240); H is kept only if it beats ∞ significantly on public posts, oth |
| D151 | 7 | Sponsored-heavy = sponsored share > 0.35, the production tolerance in `reciprocal.authenticity`; sponsored = brand_sponsored + affiliate_marketplace (third-party paid relationships; production's flag comes from Output02' |
| D152 | 7 | Phase 7 results (validation; C provisional = C2's single best until the C1 / C2 choice): M1 (production hard counts) is chosen for A, B, B+ and C — top-1 niche 0.965–0.978, in top-2 ≥ 0.987, content-area Jaccard 0.909–0. |
| D153 | 4 | Findings recorded (`phase4_c_findings.md`): (1) the structured trial's commercial gains per platform (+0.043 / +0.046) but not pooled (+0.008) come from macro-F1 weighting classes equally within each subset — the gains a |
| D154 | 4 | The multi-task vs single-task check (`mtl_vs_stl`, protocol section 7) is dropped from this experiment and moved to the follow-up experiment: removed from the GPU queue, the code (`run.mtl_vs_stl`) and the notebook modes |
| D155 | 6 | No relabelling or annotation changes in this experiment: the gold labels have known errors (error coding, D145–D146), but dataset_v1 stays frozen until this experiment's results are reported |
| D156 | 7 | Phase 7 reporting: the headline creator-profile numbers are on PUBLIC-majority creators (152; synthetic- and AI-finalised-majority creators sit at a ceiling, top-1 = 1.0): top-1 niche 0.954–0.967, content-area Jaccard 0. |
| D157 | 8 | Phase 8 design (approved): held-out labels restaurants_and_eating_out (subcategory; hidden → parent's `_other`), street_food (tag) and comparison (format) are hidden from training only (validation keeps gold); "without"  |
| D158 | 4 | C1 is the chosen variant (D143 tie rule): C2 − C1 = +0.0011, 95% CI [−0.0044, +0.0072]; final configuration = C1 rank 16, LoRA lr 4e-4, weak-neg 0.1, uncertainty weighting, up to 15 epochs, text-only (structured trial no |
| D159 | 8 | The "26 staged subject tags" rediscovery check is deferred: pending, rerun when the database is up (Phase 10) |
| D160 | 9 | Fixed before the Phase 9 selection record: the deployed model C is the seed-13 run (`6965d8b6`, C1 final configuration); its expected performance is the 3-seed mean ± SD on validation (seeds 13, 14, 15) |
| D161 | 10 | Results are reviewed with the team BEFORE any merge or PR |
| D162 | 9 | Correction to D160 (and to D142's reading): the C1 seed-13 run `6965d8b6` (max 15 epochs) did NOT run all 15 epochs — early stopping (patience 2) ended it after 10 epochs, best epoch 8 (holdout 0.7558) |
| D163 | 8 | Phase 8 B results and discovery (validation; `phase8_report.md`, snapshot v5) |
| D164 | 8 | Phase 8 C results: the C-p8 run (`017eae36`, C1 final configuration with the three labels hidden; validation mean 0.7623 vs 0.7703 with all labels) and its pooled vectors |
| D165 | 4 | The optional "Tags section off" spot check on C1 (D158) is skipped: the input ablations stay on C2's best only (labelled as such) |
| D166 | 9 | Phase 9 approved |
| D167 | 8 (addendum) | Balanced head update for the held-out subcategory (D166 addendum, CPU, validation): sqrt-inverse-frequency class weights, then the k new rows rescaled so the new class's total weight equals the average class's; same exam |
| D168 | 9 | Throughput measurement correction: the first Phase 9 throughput run fed C1 batches of 64 in post-id order (short posts padded to the longest in the batch; 13.2 posts/s), unlike `predict()` and the sentence-transformers e |
| D169 | 9 | Protocol deviation (§9): the D166 throughput budget (≥ 25 posts/s, an ad-hoc figure not derived from a production requirement) is replaced by a requirement-derived budget: a full re-score of all 155,607 posts within 4 ho |
| D170 | 9 | The Phase 5 char n-gram language model scores 0.7405 macro-F1 on the Colab refit platform vs 0.7466 earlier (and 0.7466 when refitted on the local Mac the same day): a D119-type platform effect |
| D171 | 9 | Protocol deviation (§9), decided before the test: the throughput budget is **≥ 5 posts/s for the whole pipeline on one 6-thread CPU worker**, replacing D166's 25 posts/s (an ad-hoc figure not derived from a production re |
| D172 | 9 | Selection record v1 approved (`config/phase9_selection_record_v1.json`, SHA-256 `4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487`): families **A + C** — category A; subcategory, subject tags, editorial f |
| D173 | 9 | Production-reference script fix after the test run (`07932ae`): `test_reference.py` merged only three preprocess columns into the test frame, so the commercial M4 rule (typed-link counts, affiliate flag) failed after pro |
| D174 | 9 | Record v1 stands — no re-selection after the test (protocol §8) |
| D175 | 9 | A vs C1 for category and commercial intent is not settled on this test set: it is passed to the follow-up experiment, to be settled on a fresh labelled test set (the 15,896 not-yet-annotated test posts), not on this one. |
| D176 | 9 | The category `unclear` gate becomes abstain-based in the follow-up experiment (the rule gate caught 1 of the 162 `unclear` test posts, while the chosen category system A abstains on 108 of them, 66.7%, against 12.8% of l |
| D177 | 9 | Phase 9 test report (`phase9_test_report.md`), Monastery snapshot v6 and decisions D173–D176 approved and committed |
| D178 | 10 | Phase 10 design approved and split to reach the team review sooner |
| D179 | 10 | Monastery isolation rule: only new files (`frontend/src/features/monastery/`, `frontend/monastery.html`, its own Vite config); no changes to the app router, navigation, shared components or dependencies; `package.json` g |
| D180 | 10 | Commercial intent uses A + the disclosure rule (M4 hybrid, code id `C1_disclosure`) although M4 is −0.006 [−0.013, −0.001] vs A alone on validation (Phase 5): a deliberate trade-off fixed in the Phase 9 design before the |
| D181 | 10 | Final results report (`final_report.md`, figures in `final_report/`), Monastery snapshot v7 (all phases, privacy-checked), the filled decision log (D01–D65 and D83–D92 from the project log; D01–D180 complete) and the viv |
| D182 | 10 | Exception to frontend rule 5 for Monastery: its user-facing strings live in `frontend/src/features/monastery/strings.ts` (typed keys, the same `$name` interpolation as `trans`), not in the shared `src/i18n/en.ts` |
| D183 | 10 | Local frontend toolchain: Node 22 LTS (Homebrew `node@22`, keg-only) instead of the requested `node@20`, which Homebrew disabled on 2026-10-28 (end of upstream support); `npm ci` rebuilt `node_modules` from the unchanged |
| D184 | 6 (addendum) | Intra-rater agreement of the error coding: the 25-item self-recheck (same coder, after a gap, shuffled with new ids) matched to the first coding through the local key |

</details>

## 14. Follow-up experiments

- **Relabelling and a blind gold set** (D155): two annotators, model output hidden, adjudicated;
  priority commercial intent, then language, then subcategory.
- **A vs C1 for category and commercial intent** on the 15,896 not-yet-annotated test posts (D175).
- **An abstain-based `unclear` gate** replacing the rule gate (D176).
- **Multi-task vs single-task model C** (D154).
- **Staged subject-tag rediscovery check** when the database is up (D159).

### Inputs for taxonomy v1.2

- **8 discovery clusters** that meet the lifecycle threshold (≥ 15 posts from ≥ 5 creators; 8 of
  30), mostly editorial-format and subject-tag candidates ([phase8_report.md](phase8_report.md)).
- **Affiliate definition** (D125): when is a post `affiliate_marketplace` rather than `organic`
  with boilerplate affiliate links.
- **Language:** English mixed with regional languages (code-mixing beyond Hinglish).
- **Two subject tags that repeat a subcategory** (858 posts): `family_and_relationships` and
  `religion_and_devotion` ([taxonomy_v1_2_notes.md](taxonomy_v1_2_notes.md)).

### Recommendations

- Raise content-policy v2 `sufficient_support` from 10 to about 20 posts per creator (top-1
  agreement with 20 posts: 0.985 random / 0.966 most recent; RQ4).
- Recommendation: until commercial labels are re-annotated, use the sponsored share as a soft
  signal in matching (authenticity), not as a hard filter. (The sponsored-heavy flag is the
  weakest profile output: κ 0.41–0.66 on validation, 0.50 on test.)

### Integration items (after the team review)

- A composite Output01 bundle serving A + C1.
- Map commercial intent to production's band / `sponsored_candidate` fields.
- Intent: 6 trained labels + abstain (instead of a trained `unclear`).
- Keep the language script / ISO fields alongside the new language groups.
- Bump the result schema version.
- A full re-score (new `input_hash`).
- Re-check the matching thresholds that read these outputs (R4 language share, authenticity
  0.35 sponsored share).

## 15. Reproducibility

- Selection record SHA-256 `4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487`; dataset, preprocessing and vector hashes in the record's `inputs`.
- Code: `backend/app/ml/training/content_understanding/` (experiments per phase); notebooks are thin runners committed without outputs; data, models and runs stay local or on the private Drive.
- Monastery snapshots in the repo: v1, v3, v4, v5, v6, v7, v8. Snapshot v2 was never written; the viewer tolerates gaps.
