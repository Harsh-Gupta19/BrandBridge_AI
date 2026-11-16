# Model report (working draft)

The document that every experiment appends to. Final version is part of the project
submission: what was tried, what was chosen, the numbers, the charts and the inference.

## 1. Question

Which representation, retrieval and ranking methods find the right creators for a campaign
(Direction A) and the right campaigns for a creator (Direction B), on the frozen research data,
and which one goes to production on Supabase?

## 2. Data and splits

- Freeze `brandbridge-freeze:v2` (T1 2026-11-16; v1 was T0 2026-11-06), 14 data tables,
  239,874 rows, the same split as v1 (`splits_v1.json`, sha `6a159db8…`), so v1 and v2 runs are
  comparable; dump sha `080d82a2…`. v2 adds caption categories in
  `creator_content_items.metrics_json` (104,706 of 155,607 captions) and 1,781 pair labels in
  `eval/pair_labels_v2.json`, all on test campaigns. Work database (port 5436) = writable
  restore of the v2 dump, migration 0015, vectors rebuilt from the frozen text. Runs before
  the evening of 16 Nov used the v1 restore; the splits and rows are identical.
- Brand-grouped split `brandbridge-split-v2`: 397 / 87 / 164 campaigns (train / validation /
  test); 1,475 pool creators may carry labels, 173 test-only creators never do.
- Rules: train on train, tune on validation, open test **once** at the end. Human pair labels
  (v2: 1,192 team ratings `pairs-v1-human`, 82 adjudicated positives `pairs-v2-human-adj`, 507
  unreviewed rubric negatives `pairs-v2-rubric`; test campaigns only) judge the final pick and
  never train or tune anything. The final run reports the human sets apart from the rubric set.

## 3. Labels

| Rubric | What it is | Used for |
|---|---|---|
| `weak-v1` | Structured fit from confirmed requirements: category overlap and a rate card on a required platform and a language in common; grade 1..3 by overlap. Never reads text or vectors | Train and validation runs, every comparison table |
| `pair-rubric-v1` (human) | Two-sided 0..3 ratings by teammates, test campaigns only | Final test numbers |

Caveat stated up front: `weak-v1` rewards structured fit, so the structured baseline is near
its ceiling by construction; the interesting number is how close a text-only retriever gets to
it without seeing the structure, and what the ranker gains from combining both.

## 4. Metrics

P@5, R@5, NDCG@5 (graded), hit@5, MAP@75, R@75 (did the right creators enter the candidate pool
at all), averaged over campaigns; `skipped` counts campaigns with no relevant creator. Later:
mutual NDCG for Direction B, exposure share and Gini for fairness, factual consistency for
explanations, recall and refusal for RAG, latency.

## 5. Runs

Retrieval runs: `retrieval_runs.md` (appended automatically by `scripts/run_experiment.py` and
`scripts/compare_encoders.py`). Each row is also an `experiment_runs` row on the work database:

```sql
SELECT created_at, run_name, variant, model_version, metrics FROM experiment_runs ORDER BY created_at;
```

Planned sections, filled as the runs land:

1. Baselines: random, structured (category overlap + platform + language + followers).
2. Encoders: `multilingual-e5-small` (production), `multilingual-e5-base`, `bge-m3`,
   fine-tuned `e5-small`.
3. Category classifiers for the probe: kNN vote (current), centroid, logistic regression on
   embeddings, TF-IDF baseline.
4. Rankers E1 to E6 on `feat-v1`: rules only, logistic regression, random forest, XGBoost,
   with and without semantic and cluster features; calibration.
5. Ablations: content clusters on/off, hashtag topics vs encoder topics, brand masking on/off.
6. Final: one test-split run of the chosen configuration against the human labels.

## 6. Charts

Added when `matplotlib` is in `requirements-ml.txt`: P@5 / NDCG@5 per variant, R@75 per encoder,
calibration curve, feature importance, per-category NDCG.

## 7. Decision (16 Nov 2026, after the one-time test run, section 11)

| Component | Decision | Why |
|---|---|---|
| Encoder | `intfloat/multilingual-e5-small`, recipes `src-v2` / `camp-r1` / `prod-r1`, stays | On the weak labels e5-base is better (P@5 0.822 vs 0.719 on validation) but needs new 768-dim tables and a full rebuild; on the human labels text alone is the weakest signal (NDCG@5 0.45, AUC 0.65), so a better encoder is not where the next point comes from. The fine-tuned e5-small (section 11) gains on the weak labels (NDCG@5 0.472 to 0.872 on validation) but mostly learns the category rubric; not adopted |
| Features | `feat-v1` (24 features) stays | Every scorer below reads it; nothing in the test run asked for a new feature |
| Ranker | `rules-v1` (E1) stays **active**; no trained model activated | E1 is the best scorer against the human labels (NDCG@5 0.582, AUC 0.762, MAP 0.615) and the best rubric-blind scorer on the weak test labels (0.899 / 0.878). The learners trained on the rubric's weak labels do not beat it on people's judgments: the full-feature E2 / E4 reach 0.534 / 0.535 NDCG and 0.71 / 0.69 AUC, the rubric-blind ones 0.46 and 0.64 to 0.68, below plain category overlap (0.561 / 0.703). `logistic-full-20261115` stays registered inactive |
| Reciprocal and re-rank | Sr (harmonic Sb · Sc) and MMR stay as designed, with the known cost | On the human labels E5 scores 0.498 and E6 0.410 against E4's 0.466 / 0.535: Sc is nearly constant on the research data (seeded preferences), so it dilutes, and diversity costs relevance. Both are product decisions, kept and reported, not tuned to the labels |
| Rules | eligibility-v4 stays, with one finding to act on | 64 of the 118 pairs people called relevant would be excluded by the rules (mostly budget and language), and 59 pairs are flagged for review. The rules are stricter than the raters; loosening R4 / R5 or showing a "near miss" lane is the clearest next improvement, and it is a human decision |

Latency: discovery for one campaign on the work database runs in about 8 s (eligibility 2 s,
retrieval under 100 ms, features and scores 5 s); Direction B for one creator about 3.5 s.
Neither decision above changes that.

## 8. First findings (16 Nov 2026, validation split, 27 campaigns, 1,523 candidate pairs)

Rows in `retrieval_runs.md` and `ranker_runs.md`; this is the reading of them.

**Retrieval.** The text-only retriever (`multilingual-e5-small`, camp-r1 query against the
creator vectors) reaches P@5 0.72 and hit@5 0.96 against structured labels it never saw;
random gives 0.21 / 0.63. The in-memory encoder comparison reproduces the stored-vector number
exactly (0.719), which validates the harness; e5-base and bge-m3 rows land as they finish.

**Ranker ladder, full feature set.** E2 to E4 reach AUC 1.00 and MAP 1.00. This is not a
result, it is the rubric being re-learned: `category_overlap` carries 70 to 86 percent of the
importance in every model, and the label is defined from the same facts. The honest rows are
the ones that cannot see those facts:

| Rung | What it shows |
|---|---|
| E1 rules-v1 | NDCG@5 0.93, AUC 0.85 with hand weights: the baseline a trained model must beat |
| semantic-only | NDCG@5 0.71, AUC 0.77: text alone recovers most of structured fit |
| `rubric_blind` E2 to E4 | the comparison that matters; appended when the run finishes |
| E5 reciprocal (E2 inside Sb) | NDCG@5 0.85: lower than E2 alone because Sc is nearly constant on the research data (uniform seeded preferences), so it dilutes rather than re-orders; expect this to change on real creators |
| E6 + MMR | NDCG@5 0.80: the relevance cost of diversity, the number the manual asks to report alongside the gain |

**Decision so far.** No trained model is activated. `logistic-full-20261115` is saved and
registered inactive. The pick waits for the rubric-blind rows, the encoder table, and the
one-time test run against the human labels.

## 9. Rubric-blind ladder, category classifiers and charts (16 Nov 2026)

**Rubric-blind ladder** (`ranker_runs.md`, feature set `rubric_blind`: the five rubric
features removed from the learners; E1 keeps them because it is the production baseline).

| Rung | NDCG@5 | AUC | Reading |
|---|---|---|---|
| E1 rules-v1 | 0.931 | 0.845 | sees the rubric features, so it is an upper reference here |
| semantic-only | 0.710 | 0.766 | text alone |
| E2 logistic, blind | 0.812 | 0.796 | +0.10 NDCG over text from performance, trust and budget features |
| E3 forest, blind | 0.800 | 0.796 | |
| E4 XGBoost, blind | 0.805 | 0.815 | best AUC of the blind learners |
| E5 reciprocal (E2 blind) | 0.676 | | Sc dilution, as in §8 |
| E6 + MMR | 0.615 | | diversity's relevance cost |

The blind learners beat text alone by about a tenth of NDCG without seeing the fields the
labels are made from, and the gap to E1 is the value of those fields. This is the honest
version of "the model learned something". Importance in the blind XGBoost is spread over
followers, engagement, budget headroom and completeness (chart below), not one feature.

**Category classifiers** (`category_runs.md`, 1,648 creators, declared categories as labels):

| Method | P@1 | Recall@3 |
|---|---|---|
| majority class | 0.260 | |
| kNN vote, k = 15 (the probe) | 0.977 | 0.914 |
| centroid | 0.976 | 0.917 |
| logistic regression on the vector | 0.988 | 0.943 |
| TF-IDF + logistic regression | 0.981 | 0.956 |

All four are near the ceiling because the stored text lists the declared categories; the
difference that matters is on new text, where the earlier caption-only measurement gave the
kNN probe 72.5 % P@1 from one caption and 84.8 % from five. A learned head on the vector is
worth carrying into that measurement next.

**Charts** (`charts/`, drawn by `scripts/report_charts.py` from `experiment_runs`):
`retrieval_validation_p5.png`, `retrieval_validation_ndcg5.png`, `ranker_full_ndcg5.png`,
`ranker_rubric_blind_ndcg5.png`, `ranker_rubric_blind_auc.png`,
`ranker_rubric_blind_importance.png`, `category_p1.png`.

## 10. Encoder comparison (16 Nov 2026, validation split, in memory)

| Encoder | dims | P@5 | NDCG@5 | hit@5 | R@75 | encode time |
|---|---|---|---|---|---|---|
| `multilingual-e5-small` (production) | 384 | 0.719 | 0.472 | 0.963 | 0.174 | 31 min |
| `multilingual-e5-base` | 768 | 0.822 | 0.557 | 1.000 | 0.186 | about 2 h |
| `bge-m3` | 1024 | not completed: the run was stopped before it finished; re-run with `scripts/compare_encoders.py --model BAAI/bge-m3` | | | | |

e5-base lifts P@5 by a tenth and NDCG@5 by 0.085 over e5-small on the same campaigns and the
same labels, at roughly four times the encoding cost and twice the vector size (the tables
are `Vector(384)`, so adopting it means a new migration and a full rebuild of every vector).
That trade-off is recorded in section 7; bge-m3 never finished on this machine.

## 11. The one-time test run (16 Nov 2026, freeze v2, split unchanged from v1)

Everything below was run once, after every model choice had been made on validation. The
work database was restored from freeze v2 (same rows and split as v1, dump `080d82a2…`).

**Weak labels on the test split** (`retrieval_runs.md`, 46 published test campaigns with a
vector and confirmed requirements):

| Retriever | P@5 | NDCG@5 | hit@5 | R@75 |
|---|---|---|---|---|
| random | 0.183 | 0.113 | 0.630 | 0.049 |
| semantic (e5-small, camp-r1) | 0.739 | 0.576 | 0.957 | 0.207 |
| category overlap (the rubric's own fields) | 0.991 | 0.995 | 1.000 | 0.345 |

The semantic numbers match validation (0.719 / 0.472) within the noise of 27 vs 46 campaigns.

**Ranker ladder on the test split** (`ranker_runs.md`, 8,718 train pairs, 2,946 test pairs,
42 % positive):

| Rung | rubric-blind NDCG@5 | rubric-blind AUC | full NDCG@5 | full AUC |
|---|---|---|---|---|
| E1 rules-v1 | 0.899 | 0.878 | 0.899 | 0.878 |
| semantic-only | 0.611 | 0.784 | 0.611 | 0.784 |
| E2 logistic | 0.682 | 0.802 | 0.999 | 1.000 |
| E3 forest | 0.677 | 0.807 | 0.906 | 1.000 |
| E4 XGBoost | 0.717 | 0.817 | 0.898 | 1.000 |
| E5 reciprocal (best) | 0.644 | | 0.915 | |
| E6 + MMR | 0.510 | | 0.866 | |

The full-feature AUC of 1.0 is the rubric being re-learned (section 8); the rubric-blind rows
repeat the validation picture (+0.10 NDCG over text, below E1).

**Human labels** (`human_eval.md`, `eval/pair_labels_v2.json`): 1,781 labels on 50 test
campaigns resolve to 596 pairs (adjudication wins, then the human majority); 118 pairs are
mutually relevant; every rubric-only pair also had a human rating, so the `human+rubric` group
adds nothing and the `human` rows are the result. Every scorer ranks the same labelled
creators per campaign; learners were trained on `train` only.

| Scorer | P@5 | NDCG@5 | hit@5 | MAP | AUC |
|---|---|---|---|---|---|
| random | 0.327 | 0.433 | 0.818 | 0.474 | |
| category overlap | 0.418 | 0.561 | 0.909 | 0.582 | 0.703 |
| semantic-only | 0.364 | 0.452 | 0.848 | 0.494 | 0.654 |
| **E1 rules-v1** | **0.424** | **0.582** | 0.879 | **0.615** | **0.762** |
| E2 logistic, full | 0.412 | 0.534 | 0.879 | 0.564 | 0.708 |
| E2 logistic, rubric-blind | 0.376 | 0.464 | 0.909 | 0.497 | 0.679 |
| E4 XGBoost, full | 0.418 | 0.535 | 0.909 | 0.558 | 0.694 |
| E4 XGBoost, rubric-blind | 0.370 | 0.466 | 0.848 | 0.510 | 0.637 |
| E5 reciprocal (E4 blind) | 0.394 | 0.498 | 0.818 | 0.540 | |
| E6 + MMR (E4 blind) | 0.309 | 0.410 | 0.818 | 0.465 | |

Reading: people agree most with the hand-weighted rules, then with category overlap; the
models trained on the weak rubric transfer only partly to human judgment, and text alone is
the weakest single signal here (it is still what makes retrieval possible at all: category
overlap cannot rank within a category). The strongest finding is about the rules themselves:
64 of the 118 relevant pairs would never reach a brand because R4 / R5 exclude them. Charts:
`charts/human_test_ndcg5.png`, `charts/human_test_auc.png`, `charts/retrieval_test_p5.png`,
`charts/ranker_test_rubric_blind_ndcg5.png`.

**Content clusters (step 17)** (`cluster_runs.md`, `experiment_runs` row `content-clusters`,
version `clusters-v1`). `scripts/build_clusters.py` was run on the work database (freeze v2
data) for every discoverable creator: 1,378 creators, 1,365 built, 13 skipped (no captions or
no representation), 174 empty `content_topics` filled, 11,799 s on the CPU (about 8.6 s per
creator, almost all of it encoding captions one by one). That gave 6,815 clusters, about five
per creator and twenty posts per cluster. 5,591 labels (82 %) are taxonomy categories, 1,040
(15 %) are the group's top hashtag and 184 (3 %) fell back to "topic-N".

The evaluation asks whether the category labels say what the creator actually posts. The
truth for one creator is the set of categories that cover at least a tenth of their captions
in the team's v2 caption labels (`metrics_json.content_categories`, `content-cat-v2-strong`);
the prediction is the set of cluster labels that are categories (hashtag and "topic-N" labels
are not scored). Precision, recall and F1 are computed per creator and averaged over the
1,200 creators who have both clusters and labelled captions.

| Version | Creators | Precision | Recall | F1 |
|---|---|---|---|---|
| clusters-v1 | 1,200 | 0.562 | 0.564 | 0.536 |

Reading: a little over half of the categories the clusters name are ones the creator really
posts in, and they find a little over half of those. The truth is itself a weak label, so
this measures agreement with another labeller rather than accuracy; it is good enough to
show a brand "what they actually make" (E04) and to fill topics a creator left empty, while
the cluster rows are not read by the ranker. The same script was then run on the local app database (`brandbridge-postgres`, 1,380 discoverable creators): 1,367 creators got clusters (6,827 clusters), 13 were skipped for the same reasons, so the app shows them on E04. Supabase was not touched.

The **fine-tuned encoder** (`e5-small-ft-v1`, step 9). `intfloat/multilingual-e5-small` was
fine-tuned for one epoch on 1,895 (campaign, relevant creator) pairs from 87 train campaigns
(weak labels `weak-v1`, in-batch negatives), 10,766 s on the CPU, final training loss 1.094.
Validation and test campaigns, `test_only` creators and the human pair labels were not used.
The model is saved to `backend/models/encoder/e5-small-ft-v1` (not in git). Both encoders were
then scored on the same 27 validation campaigns that have a relevant creator, over the 1,475
pool creators:

| Encoder | P@5 | R@5 | NDCG@5 | hit@5 | MAP@75 | R@75 |
|---|---:|---:|---:|---:|---:|---:|
| e5-small (production) | 0.719 | 0.011 | 0.472 | 0.963 | 0.135 | 0.174 |
| e5-small-ft-v1 | 0.956 | 0.017 | 0.872 | 1.000 | 0.235 | 0.249 |
| (category overlap, for reference) | 1.000 | 0.018 | 1.000 | 1.000 | 0.267 | 0.268 |

Reading: on the weak labels the fine-tune is a large gain (NDCG@5 0.472 to 0.872, also above
e5-base at 0.557). But `weak-v1` is built from the structured requirements, and category
overlap alone already scores 1.000 on it; the fine-tuned encoder has mostly learnt that
labeller, so the gain says little about relevance as people judge it. Text similarity was the
weakest signal on the human labels (NDCG@5 0.45, AUC 0.65; section 11). Decision: production keeps e5-small; switching
would mean re-embedding every creator and campaign, and it should first be checked once on the
human labels as part of a future test run. The test split was not used for this run.
