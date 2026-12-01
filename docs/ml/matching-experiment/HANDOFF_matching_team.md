# Matching experiment: handoff to the matching team

What the matching experiment means for production matching. It contains aggregates only. Details and
evidence are in `final_report.md`, the decision log `DECISIONS_matching.md` (M-numbers below) and
`monastery_matching_snapshot_v1.json`. The experiment changed no production file.

## 1. Result in one line

Keep the current scoring. On the one-time human test, E5b-brand (scoring-v2) scores mutual NDCG@5 **0.654**
[0.580, 0.722], against random 0.477. On the single-rater scale it scores 0.545, against the human-vs-human
noise ceiling of 0.555. No alternative that looked better on AI labels did better on human labels (M60, M61).

## 2. The selection record

`config/matching_selection_record_v1.json`, SHA-256 `9ec032d30ed031e66bf01d4d4eedb89e17f27d3b5d32048200362c4aeca8c83c`,
committed in `6499909`, before the test.

It lists:
- the selected configuration (M51 = E5b-brand), with the scoring config `scoring-v2.yaml` (SHA-256
  `9f2c8675…`);
- four descriptive candidates (LambdaMART v4 and v4 + v5, learned creator weights v4 and v4 + v5), each with
  its file hash, settings and training-data hash.

The candidates were scored once, and none changes the selection (M59).

## 3. Recommended weights: unchanged

Use **`scoring-v2.yaml` as it is**. The brand side is logistic regression on v4 (the team's E5b-brand fit), the
creator side keeps the hand weights, the combination is harmonic and the creator gate is 0.5. Content signals
stay off until the label work in section 7 makes their effect measurable.

| Brand side (scoring-v2) | content_fit | category_fit | reach_fit | engagement | cluster_engagement | authenticity | budget_fit |
|---|---|---|---|---|---|---|---|
| AWARENESS | 0.0501 | 0.2903 | 0.0 | 0.085 | 0.0001 | 0.0001 | 0.5744 |
| SALES | 0.1445 | 0.1735 | 0.0 | 0.033 | 0.0 | 0.0 | 0.649 |
| LAUNCH (hand, no labels) | 0.35 | 0.10 | 0.15 | 0.12 | 0.08 | 0.05 | 0.15 |
| CONTENT (hand, no labels) | 0.45 | 0.10 | 0.0 | 0.05 | 0.05 | 0.10 | 0.25 |

| Creator side (hand) | category_pref | pay_fit | deal_model_fit | rules_fit | values_fit | workload_fit | brand_pref |
|---|---|---|---|---|---|---|---|
| weight | 0.30 | 0.30 | 0.15 | 0.05 | 0.05 | 0.10 | 0.05 |

Do not adopt these, even though they looked better on validation:
- **Learned creator weights.** They shift mass to deal_model_fit / pay_fit.
- **LambdaMART.** It leaned on the "no budget per creator" missing flag (gain share 0.24).

Both gains came from ordering pairs across the two AI label sources, and both were at or below E5b-brand on
human labels (M46, M48, M50, M61). Do not feed missing-value indicators to a ranker until their association is
checked on human labels (M55).

## 4. Threshold re-checks before activating the content models

| Setting | Today | What the experiment found | Re-check when content is switched on |
|---|---|---|---|
| R4 language share (`output03_min_post_share` 0.10) | dormant | With content on, the key mismatch (D1) sends 96 % of pairs and about 97 % of ELIGIBLE pairs to REVIEW. With the ISO-to-group mapping, 4 of 1,800 ELIGIBLE pairs change (M56). | Fix D1 first, then re-check 0.10 on real summaries. The language model has one group for all regional languages, so R4 cannot check a specific regional language (M37). |
| Authenticity tolerance 0.35 | inactive (content off) | 0.25 / 0.50 change 20–95 pairs' authenticity but no ranking, since its weight is ≤ 0.0001 for AWARENESS / SALES (M53). | Re-check with LAUNCH / CONTENT campaigns (weights 0.05 / 0.10), which have no labels yet. |
| Creator gate 0.5 | badge / demote only | Hides 0 % of creator positives but lets 90 % of creator negatives through. At 0.55: 73 % of negatives pass, 0.7 % of positives are hidden, and NDCG changes by −0.001 (M47, M53). | Keep 0.5 unless the gate becomes a filter; then weigh 0.55. |
| Cosine rescale 0.70–0.92 | in use | Observed cosines sit in 0.83–0.91. Percentile ranges (0.838–0.887, 0.829–0.893) do no better (−0.004, −0.008; M39, M53). | Keep. Re-check if the vectors change (fine-tuned vectors). |

## 5. Defects (fix in production)

| Id | Defect | Effect | Suggested fix | M |
|---|---|---|---|---|
| **D1** | R4 compares campaign ISO language codes (`en`, `hi`) with content-summary keys that are Output03 language groups (`english`, `hindi`, `hinglish`, …). | Dormant today. With content models on, 1,743 of 1,800 ELIGIBLE validation pairs (about 97 %) become REVIEW, and Discover stores ELIGIBLE pairs only, so most eligible creators would disappear from Discover. | Map ISO codes to groups (as the approved mapping: `en` → english + hinglish, `hi` → hindi + hinglish, regional codes → other Indian languages), or key the summary by ISO code. Add a test with real stored values. | M37, M56 |
| **D2** | `creator_hard_boundary_cap: 0.2` is set in scoring-v1/v2 and validated, but no code reads it. | Sc has no cap. A blocked brand is already a CREATOR_BLOCK FAIL, but pay below the creator's minimum rate (pay_fit 0) lowers Sc only through pay_fit's weight (0.30). The only 0.2 cap is a literal in the unused `reciprocal.creator_side`. | Apply the cap in `PairEngine` (if intended) or remove the setting. | M62 |
| **D3** | The committed `deal-model-remap-v1` does not reproduce the shared database's bulk remap of BARTER_PLUS_FEE. | It agrees for only 368 of 820 creators. The local copy was synchronised by importing `preferred_models` instead. | Align the committed remap with what was applied, or retire it. | M03 |

## 6. Gaps (improvements)

| Id | Gap | Evidence | M |
|---|---|---|---|
| **G1** | CONTENT_TYPE is a hard FAIL. | On its own it removes about 10–11 % of the AI raters' mutual positives (v4 train 47 of 421, v4 validation 8 of 77). Consider REVIEW when the creator lacks the main deliverable's format. | M54 |
| **G2** | Subcategory is stored but unused in matching. Editorial format (also subject tags and the commercial-intent label) is not summarised into creator profiles. | The content models produce these, but matching reads only category, intent, sponsored share and base-e5 vectors. | M44 |
| **G3** | The LLM brief parser is unused. | `campaign_parser_v1` exists but no frontend calls it. The live parser is rule-based (`brief-rules-0.3`), and target audience / key messages are stored nowhere. | M44 |
| **G4** | Brief fields unused in matching. | budget_min, target ages, extraction confidence and subject tags from the brief. `category` and `attendance_city` are always empty from the reader. | M44 |
| **G5** | Campaigns without a per-creator budget. | budget_fit and pay_fit are missing for 19–30 % of labelled pairs. The AI raters rate those pairs positive far less often (v4 validation 7.8 % vs 38.8 %). Prompt brands for a per-creator budget, or treat its absence explicitly. | M55 |

## 7. Deferred experiments

In dependency order:
1. **Content-aware labels.** Cards that show posts or content summaries. Without them, content effects stay
   not measurable (M44).
2. **Campaign side in the content taxonomy** through the LLM parser (G3).
3. **Per-dimension features** (subcategory, editorial format, intent) instead of one blended content_fit (G2).
4. **Sharper similarity.** Fine-tuned (C1) vectors; base-e5 separates positives by only about 0.01 (M39).

Independent of that chain:
- CONTENT_TYPE as a soft rule (G1).
- 30 captions per creator document, as a pre-registered study (+0.004 descriptive, M57).
- An LLM teacher-student cascade.
- Real outcomes (accepted invitations, completed collaborations) as labels.

Deferred by the pre-registration: diversity re-ranking, shortlist analysis, fine-fit features, cold start,
rationale mining and Sr calibration.
