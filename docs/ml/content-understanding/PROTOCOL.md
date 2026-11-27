# Content understanding — experiment protocol v1

Status: **locked** before the first experiment. Any later change goes into the deviation log
(section 9). Sources: [PLAN.md](PLAN.md), the [dataset card](dataset_v1_card.md) and the
[experiment plan](https://claude.ai/artifact/QkfmtxSFxnzTeS3NSB5E4V). Research only: production
(worker, API, Output01/02/03, `model_versions`, Supabase) is not changed by any phase before 10.

## 1. Research questions and hypotheses

Hypotheses are fixed here, before results. A rejected hypothesis is reported as a finding.

| | Question | Hypothesis | Tested by |
|---|---|---|---|
| RQ1 | Which approach best understands captions on each dimension? | C (fine-tuned) > B (frozen e5) > A (classical); the largest gains are on subcategory, tags and format | B0, Z, A, B, B+, C on validation, then test once (Phase 9) |
| RQ2 | How should a caption be prepared? | Cleaning, a reserved hashtag budget and typed links help, mostly on long YouTube captions | Input ablations (Phase 6) |
| RQ3 | Where do simple rules help a learned model? | Rules + model beat model alone on commercial intent and language | Model-only vs hybrid on those two dimensions (Phase 5) |
| RQ4 | Do post predictions give a correct creator profile? | Confidence-weighted aggregation recovers the main niche for most creators from ~20 posts | Predicted vs annotated profiles on validation creators; stability curve (Phase 7) |
| RQ5 | Can a new label be added without rebuilding? | ~20 examples with a prototype or head update get close to a full retrain; a definition alone is a usable start | Three held-out labels added back with k = 0–100 (Phase 8) |

## 2. Data

- **Dataset:** `dataset_v1` (exported 2026-11-26, re-exported with one added column; labels
  verified unchanged), manifest commit `8f91a59`, taxonomy `brandbridge_taxonomy_v1_1_draft_defs_d1.json`
  (sha256 `ae44cc73…915f831b`).

  | File | Rows | sha256 |
  |---|---:|---|
  | `dataset_v1_trainval.parquet` | 91,317 | `78edfc1ed2be8abee1b5bda5754eaca4362eea05fea7e6ebf847f652063f177f` |
  | `dataset_v1_test.parquet` (sealed) | 7,060 | `7e1a43d56f8bcc0cb72aeb2a8adee070b8a93d60e6628deb153c732efeb658c7` |

  Every run checks these hashes before reading. Any data change is a new version
  (`dataset_v1.1`, train and validation only) with a new hash and a deviation-log entry.
- **Split:** the creator-level profile split `creator_profiles.ml_split`: train 75,007 posts
  (1,127 creators with posts), validation 16,310 (240), test 7,060 (234 of 247 test creators).
- **Masks (`field_state_v1`):** a `not_annotated` field is left out of training and scoring
  for that dimension only (intent 9,611; subcategory 1,762; commercial intent 923; tags and
  formats never reviewed or pending). `reviewed_empty` tags/formats are kept but never used
  as negatives.
- **Positives-only tags and formats:** trained and scored only on posts with at least one
  tag (format). A label's absence is not a confirmed negative; other labels on the same post
  are weak, down-weighted negatives. At inference they are ranked candidates with a threshold.
- **Prose weights:** `sample_weight` = 1/n within (prose group, split) in every loss and
  metric average. The prose group is never a model input. Cross-split prose (1,758 groups,
  15,451 posts) is flagged, not moved, and excluded from the prose-unseen slice.
- **Label sources** count equally (weight 1.0): imported and AI-finalised.
  `label_source_pre_freeze` is used for the label-source slice.
- **Support policy:** trainable = ≥ 50 train posts from ≥ 10 creators; measurable = ≥ 20 posts
  from ≥ 5 creators in validation **and** test. Every label in v1 is trainable. Trainable but
  not measurable labels are trained, reported separately as low support, and left out of
  headline macro-F1: **23 subcategories, 34 subject tags and 1 format (`haul_and_try_on`)**,
  listed in the [dataset card](dataset_v1_card.md#labels-below-the-policy-posts--creators-per-split).
- **Platform ≈ provenance:** YouTube is 100% public; Instagram is mostly synthetic (real
  Instagram: 2,156 train, 371 validation, 258 test posts). Every result states this; real
  Instagram is reported as its own slice.
- **Held-out labels (Phase 8):** `food_and_cooking__restaurants_and_eating_out` (subcategory),
  `street_food` (tag), `comparison` (format). They take part in Phases 3–7 as normal labels
  and are hidden only in Phase 8.
- **`unclear`:** category `unclear` is the rule-gate output (caption with no letters after
  cleanup), not a head class: 14 trained categories. It exists only in test (162 posts), so the
  gate is a fixed deterministic rule; on validation only its firing rate is reported, and its
  precision and recall are measured once in Phase 9. Intent `unclear` (2,254 / 422 / 220) is
  left out of intent head training (6 trained classes) and used to evaluate abstain: report the
  abstain rate on `unclear` intent posts and the false abstain rate on all other intent posts.
  Language `unclear` is a normal class.

## 3. Approaches

| Id | Approach | Notes |
|---|---|---|
| B0 | Majority / class prior | Floor; empty for tags and formats |
| Z | Zero-shot from definitions | e5 vector of name (+ definition, + keyword cues); nearest label; subcategory among the predicted category's children; tag/format thresholds tuned on validation |
| A | Classical | Word 1–2-gram + char 2–5-gram TF-IDF + structured features → logistic regression; one-vs-rest with per-label thresholds for tags/formats; CPU |
| B | Frozen e5-small (`fd1525a9`) | `query:` prefix, mean pooling, L2, max_length from Phase 2 (default 256); heads: linear probe, kNN, MLP |
| B+ | Frozen e5 + structured features | B's vector joined with A's features, same heads |
| C | Fine-tuned multi-task e5-small | Shared encoder, one head per dimension (no language head). **C1** LoRA (r 8/16, base frozen) vs **C2** top-4 layers unfrozen; C3 full fine-tune only if budget allows |
| Rules | Commercial intent (disclosure, affiliate, self-selling; no organic rule) and language (script rules; Latin-only → char n-gram model vs frozen-e5 probe) | A rule is kept only with validation precision ≥ 0.90 |
| Ref | Production today (possible overlap): Output01/02/03 | Read-only reference, run unchanged. They may have been trained on posts now in our validation or test, so their scores may be optimistic and are labelled "production today (possible overlap)". Scored only on the dimensions they cover, mapped through the existing crosswalk. Never tuned, never a selection candidate |

All approaches use the same dataset, split, `preprocess_v2` output, weights and metrics.

## 4. Metrics

| Dimension | Primary | Also reported |
|---|---|---|
| Category (14) | macro-F1 | top-3 accuracy, ECE |
| Subcategory | macro-F1 | hierarchy consistency, top-3 accuracy |
| Subject tags | macro-F1 over measurable tags, on tagged posts | recall@3, micro-F1, mAP |
| Editorial format | micro-F1 (≤ 2 labels), on posts with a format | recall@2, macro-F1 |
| Intent (6) | macro-F1 | confusion with format; abstain rate on intent `unclear`, false abstain rate on other intent posts |
| Commercial intent | macro-F1 | sponsored precision/recall, PR-AUC; rule precision |
| Language | macro-F1 | Hinglish F1 |
| Creator profile | primary-niche top-1 / top-2 agreement | share error (MAE, Jensen–Shannon), matching-decision agreement |

Every table reports **Instagram, YouTube and combined**, combined both **pooled** and as the
**platform mean**. Calibration: **ECE** (15 bins) with reliability diagrams. Abstention:
**coverage** and risk–coverage curves. The **headline** is combined validation (Phases 3–8)
and combined test (Phase 9), over measurable labels only.

## 5. Statistics and tuning

- **Intervals:** 95% bootstrap, resampling **creators**: 1,000 resamples for validation,
  2,000 for the one-time test-run numbers.
- **Comparisons:** paired bootstrap of the difference by creator; an effect counts only if its
  interval excludes 0.
- **Seeds:** 3 seeds for each final configuration, reported as mean ± SD.
- **Budget:** at most 20 tuning trials per approach (C1 and C2 tuned on one seed; 3 seeds for
  the winner only).
- **Tuning on validation only.** Calibration (temperature per single-label head), tag/format
  thresholds and abstain thresholds use **2-fold creator cross-fitting** on validation: fit on
  one half of the validation creators, score the other, swap. Selection uses the cross-fitted
  numbers.
- **Logging:** every run is a folder with config, environment, metrics and validation
  predictions, indexed in `runs_index` (failed runs stay, marked failed).

## 6. Selection rule (applied in Phase 9, per dimension)

1. Candidates: the final calibrated systems from A, best B (incl. B+) and best C, with rules
   where they apply. B0, Z and the production reference are references only.
2. Pick the **best primary metric on combined validation** (cross-fitted).
3. Hard limits: **no platform regression > 3 F1 points** against the runner-up on Instagram or
   YouTube; **ECE ≤ 0.05**; throughput and size within the production budget. The budget must
   be set before the selection record; if it is still unset then, this limit is skipped and
   the skip is logged in section 9.
4. **Ties** (paired interval of the difference includes 0): the simpler system wins,
   **A < B < C**.
5. Mixing per dimension is allowed, with **at most 2 model families** in production.
6. Before testing, a **selection record** (chosen system per dimension, configs, rules,
   thresholds, calibration and abstain parameters, bundle and dataset hashes) is written,
   hashed and committed. Nothing changes after it.

## 7. Ablations and slices

Start from the best calibrated system of Phase 5 and change one thing at a time; input
ablations run on B, the 2–3 most important are confirmed on C.

| Group | Ablation |
|---|---|
| Input | max_length 128 / 256 / 512 / chunk-and-pool |
| Input | boilerplate cleaning on / off |
| Input | hashtags off / raw / segmented; reserved hashtag budget on / off |
| Input | link phrases on / off; B vs B+ |
| Input | hashtag prior on / off |
| Training | 1/n prose weighting on / off |
| Training | class weights on / off |
| Training | hashtag dropout on / off (C) |
| Training | multi-task vs single-task (category, format) |
| Data (analysis only) | synthetic excluded from training, scored on public posts |
| Data (analysis only) | imported labels only vs all labels (`label_source_pre_freeze`) |

Also: learning curve for C (10 / 25 / 50 / 100% of train). **Slices** for every final system:
platform; public vs synthetic; real Instagram; prose seen vs unseen; truncated vs full;
`has_title` (0 in v1; app-synced posts later); language group; caption-length bucket; label
source; creator size.

## 8. Test rule

- `dataset_v1_test.parquet` is sealed. `load_dataset` refuses it unless called with
  `allow_test=True`, and only the **Phase 9 test script** may do that, **once**, after the
  selection record is committed.
- The run scores the finalists and the key baselines (B0, Z, A, B, C) and writes
  `predictions_test.parquet` and metrics. No re-tuning or re-selection afterwards.
- **One re-run** is allowed only for a **pipeline bug** (wrong file, broken preprocessing),
  logged in section 9 with the cause and both results.
- Test labels are partly AI-finalised: test numbers measure agreement with the labels; a gold
  set (later) measures accuracy. Results go to the Monastery (`/monastery`,
  `monastery_snapshot_vN.json`).

## 9. Deviation log

| Date | Change | Reason | Effect |
|---|---|---|---|
| 2026-11-26 | preprocess_v2 typed-link coverage is 87.2%, below the 90% target; accepted | The committed `link_domains_v1.yaml` lists only domains used by ≥ 5 train creators plus public platforms; creator-owned domains stay private (local file only) and are typed by URL patterns or left `other` | ~13% of links (mostly creator-owned sites) carry the generic `(link)` phrase; the untyped remainder is reported by URL shape in the preprocess_v2 report |
| 2026-11-26 | No pre-change `pg_dump` was taken before the `freeze_prep_2026-11-26` annotation steps | The planned step-7 backup file is not present in `~/brandbridge_backups` | The restore point is the post-freeze backup `bb-local-db_brandbridge_20261126T031120Z_post_freeze_dataset_v1.dump`; the pre-change state of the changed rows is kept as annotation history (new versions only) and in the C041 writer's `_before.jsonl` |
| 2026-11-26 | Model C tuning (C1) runs on a T4 GPU instead of an L4 (D107) | No L4 or A100 capacity on Colab | GPU type recorded per run; accuracy comparable across GPU types (fp16 differences ≪ seed variance); the final 3 seeds of the selected configuration use one GPU type; timing / cost compared only within one GPU type |
| 2026-11-26 | Model C gains one structured-features trial: A's structured features before the category and commercial-intent heads only, on the best text-only configuration (D109) | Phase 3 B+ − B: structured features helped only those two dimensions with trained heads | One trial inside the existing budget; eligible for selection only with a significant paired gain on those two heads |
| 2026-11-26 | Keep rule of the structured-features trial updated (D111, replaces the rule in the entry above) | Project owner's instruction: Phase 3 verdict shape | Runs once after C1 and C2; kept only if category or commercial intent gains significantly and no head (those two or any other) loses significantly |
| 2026-11-27 | Model C: up to 10 epochs with early stopping (patience 2) on the creator holdout for C2 and one extended C1 trial, instead of the design's 3–5 epochs (D127); comparisons and selection use C's single best configuration (D129) | Every C1 trial peaked at its last epoch on the holdout (decided from holdout curves, not validation); one model serves all heads | C1 budget 17 ≤ 20; C2 7 trials; per-head maxima reported only as an upper bound |
| 2026-11-27 | The multi-task vs single-task ablation (category, format; section 7) is dropped from this experiment and moved to the follow-up experiment (D154) | Time; the GPU budget goes to the seeds, the Phase 8 retrain, the learning curve, cost and export | Multi-task model C is presented as a design choice, not as a tested one; no claim is made that multi-task beats single-task |
| 2026-11-28 | Throughput budget (section 6, hard limit 3) replaced: D166's ≥ 25 posts/s → **≥ 11 posts/s** for the whole pipeline on one 6-thread CPU worker (D169) | The 25 posts/s figure was ad hoc; the requirement is a full re-score of all 155,607 posts within 4 hours by the background worker that scores posts after sync (not live). Decided after the first throughput results (A 115.2, B 22.4, C1 13.2 posts/s) but before the selection record and any test run | The selection record and report show the selection under both budgets (25 posts/s → A everywhere) as a sensitivity analysis; C1's timing uses length-sorted batches (measurement correction, D168) |
| 2026-11-28 | Throughput budget set again: **≥ 5 posts/s** for the whole pipeline on one 6-thread CPU worker (D171), replacing D166's 25 posts/s and the entry above (≥ 11 posts/s, D169) | Background worker after sync, not live: a full re-score of 155,607 posts takes ≈ 8.6 h at 5 posts/s (overnight backfill), a new creator with 500 posts ≈ 100 s. Decided before the selection record and any test run, with the throughput results known | C1's length-sorted re-timing (D168) is skipped; 13.2 posts/s (unsorted) is a conservative lower bound. The selection is shown under both budgets (25 posts/s → A everywhere; 5 posts/s) |

## Open items

- Production throughput and size budget (selection limit 3): set before the Phase 9 selection
  record, once the worker's hardware is known; otherwise the limit is skipped and logged.
