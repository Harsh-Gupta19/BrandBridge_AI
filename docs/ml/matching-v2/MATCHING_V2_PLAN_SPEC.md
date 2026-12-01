# Matching v2 — Content-Aware Matching: plan and pre-registration specification

Status: final plan, 1 Dec 2026 (Mohit). Version 1.1 (1 Dec 2026): section 4 names the private campaign-annotation run folder instead of a local path; nothing else changed. Source of truth for `PREREGISTRATION_v2.md` and `DECISIONS_matching_v2.md` (N01 onwards).
Human-readable plan: "Matching v2 — Content-Aware Matching: Experiment Plan" (Claude doc). Where this file is more precise, this file wins.

Standing rules (unchanged from v1): local DB read-only; no Supabase; no production, frontend or migration edits; production code reused, never edited; derived fields, signals, labels in private run folders; aggregates only in git; commit only after approval; push only on "push".

---

## 1. Purpose

Test whether matching ranks creators better when the campaign and the creator are described in the same content taxonomy (taxonomy v1.1, `brandbridge_taxonomy_v1_1_draft_defs_d1.json`, SHA `ae44cc73…`) and compared dimension by dimension, measured on content-aware labels whose raters saw real posts.

## 2. Scope

| | Status |
|---|---|
| RQ1–RQ5, including V3 | in scope |
| RQ6 slates | optional at the end if time allows, else deferred to Matching v3 |
| RQ7 brief parsing (rule reader vs LLM parser) | deferred to Matching v3 (list under "deferred", not as a question here) |

Cut order if time runs short: RQ6 → V2b → C → RQ5 → V2a. Never cut: RQ1, RQ2, RQ3, V3.

## 3. Research questions and hypotheses

| # | Question | Hypothesis | Deciding evidence |
|---|---|---|---|
| RQ1 | How accurately are the six campaign dimensions derived from briefs? | subcategory, tags, language F1 ≥ 0.8; format, intent lower | per-dimension agreement, Claude (guide v2.1) vs Mohit's 50 blind gold briefs (section 9) |
| RQ2 | Do raters who see posts rate differently, and does the judge agree with the human on such cards? | ratings shift for creators whose posts differ from their profile; judge–Mohit kappa ≥ v1 human–human | same pairs rated on v1 cards vs v2 cards (label change); kappa judge vs Mohit on 100 train pairs |
| RQ3 | Do per-dimension signals improve ranking on content-aware labels; which matter? | V1 > B0; subcategory and format matter most | mutual NDCG@5 under the selection rule; ablations (section 7) |
| RQ4 | Does a structured campaign vector (C) beat the raw-brief vector; do subcategory clusters (V2a), label-free sub-clusters (V2b) and best-post matching beat category centroids? | C > raw; V2a/V2b > category centroids, mostly for specialists in broad categories | selection rule; positive–negative separation per similarity signal |
| RQ5 | How much better is matching with human (gold) campaign fields than with derived ones? | small gap if RQ1 agreement is high | arm G vs the same arm with derived fields, paired, on the gold-brief campaigns |
| RQ6 (optional) | Do slates of 3–4 creators chosen for fit + coverage + total budget beat the top 4 by score? | yes, without lowering mean individual quality | slate preference rate with 95% CI (judge on 30 validation campaigns, Mohit on 10) |

## 4. Inputs

- **Campaign fields:** 529 in-scope campaigns, annotated under guide v2.1 (the private campaign-annotation run folder). Declared categories (`preferred_categories`, read through production's category resolver) = whom the brand targets; derived subcategories = what the content is about.
- **Creator predictions:** NEW bundle v1.1 (A+C1) per post over all 155,607 posts (v1 run `new_bundles_20261129T150021Z_2b1b3364`). P2 first verifies which of the seven dimensions the bundle predicts per post; a dimension with no per-post prediction gets no signal (recorded).
- **Vectors:** the pinned base-e5 post vectors and the full-coverage campaign/creator search vectors from v1 (M34). No new encoder.
- **Splits:** identical to v1 (same campaigns per split, same 173 held-out creators, `splits_v1.json` SHA `6a159db8…`).

## 5. Signals (all brand-side)

Notation for a campaign c and creator k:
- `W_d(c)`: the set of campaign values for dimension d, keeping only values with confidence ≥ 0.5. A commercial value whose evidence is `inferred_from_deal_type` is dropped. If `W_d(c)` is empty or `not_stated` → the signal is **missing**.
- `P_d(k)`: creator k's completed, non-gated posts that have a prediction in dimension d; `q_p` = the prediction's confidence; `n = |P_d(k)|`.
- **Confidence-weighted share:** `share_d(k, W) = Σ_{p∈P_d(k)} q_p · 1[pred_p ∈ W] / Σ_{p∈P_d(k)} q_p` (multi-label dimensions such as subject tags: `1[any pred_p ∈ W]`).
- **Evidence scaling (shrink to neutral):** `e(n) = min(1, n / 10)`; `signal = e(n) · raw + (1 − e(n)) · 0.5`. If n = 0 → missing.
- **Within-pool percentile:** for campaign c, the pool = every creator scored for c in the harness cache (ELIGIBLE and REVIEW, as v1). `pct(x) = (number of pool creators with value < x + 0.5 · number with value = x, excluding the creator itself) / (N_valid − 1)`, computed over creators whose value is not missing; N_valid < 5 → missing.
- **Missing → 0.5** (production's prior). No missing-value indicator is ever fed to a model (v1 lesson, M55).

| # | Signal | raw value |
|---|---|---|
| S1 | subcategory share | `share_subcategory(k, W_subcategory)` |
| S2 | tag overlap | `share_tag(k, W_tags)` (multi-label) |
| S3 | format match | formats ranked f1, f2, f3 with weights 1.0, 0.7, 0.5: `min(1, Σ_i w_i · share_format(k, {f_i}))` |
| S4 | intent match | `share_intent(k, W_intent)` |
| S5 | commercial style | denominator restricted to k's posts with commercial intent ≠ organic; `share_commercial(k, W_commercial)`; n counts only those posts (none → missing) |
| S6 | language share | `share_language(k, W_language)`; `unclear` posts excluded from the denominator; campaign groups already in the creator vocabulary (M36 mapping used only to read required ISO codes) |
| S7 | relevant engagement | mean engagement rate of k's posts whose subcategory ∈ W_subcategory (≥ 3 such posts, else missing) → `pct` within pool |
| S8 | best-post similarity | mean of the 3 highest cosines between k's post vectors and the campaign vector (≥ 3 posts) → `pct` within pool |
| S9 | cluster similarity | max cosine between k's cluster centres and the campaign vector → `pct` within pool. Clusters: V1/C = v1 category clusters; V2a = subcategory clusters; V2b = k-means sub-clusters (section 6) |
| S10 | recency | among k's posts in the last 90 days before the snapshot date (≥ 3 posts, else missing): `share_subcategory(k_90d, W_subcategory)` |

S1–S6 and S10 do not use evidence scaling twice: e(n) is applied once, inside each signal, before the 0.5 fallback.

## 6. Arms

| Arm | Definition |
|---|---|
| B0 | E5b-brand, content off (v1 selection M51) |
| B1 | v1 content on with NEW, scoring-v2 weights (reference) |
| V1 | B0 with content signals S1–S7, S9 (category clusters), S10 (nine signals; no S8) |
| C | the winner so far, with the campaign vector built from the derived fields as a short structured text (template below) instead of the raw brief |
| V2a | the winner so far + S8; S9 on subcategory clusters (A+C1 subcategory; < 5 posts → fall back to the category cluster; centre = mean of base-e5 vectors weighted by prediction confidence × recency weight `0.5^(age_days/180)`) |
| V2b | as V2a but S9 on label-free clusters: within each category with ≥ 10 posts, k-means on the post vectors, `k = min(4, floor(n / 10))`, seed 13; clusters < 5 posts merged into the nearest; centre weighted by recency only |
| V3 | the winning arm's signals with brand weights learned by logistic regression (the v1 trainer, non-negative, L2 chosen on validation) on content-aware train labels; per objective where ≥ 150 labels |
| G | the winning arm with Mohit's gold campaign fields instead of Claude's, on the gold-brief campaigns (RQ5) |

Structured campaign text for arm C (fields with `not_stated` omitted; names from the taxonomy):
`"{platforms} {deliverable formats} about {subcategory names}{, topics: tag names}; style: {editorial format names}; purpose: {intent names}; {commercial phrasing}; language: {language group names}."` encoded as a `passage:` with the v1 search encoder recipe.

Comparison order: V1 vs B0 → C vs winner → V2a vs winner → V2b vs winner → V3 vs winner. Then G (descriptive) and ablations.

## 7. Weights

- **V1 hand weights (fixed now, per objective):** remove `content_fit` and `cluster_engagement` from the brand side (replaced by the signals). The content signals together get **0.35**, split evenly (V1: 0.35/9 each; arms with ten signals: 0.035 each). The remaining brand features (category_fit, reach_fit, engagement, authenticity, budget_fit) keep their scoring-v2 proportions, rescaled to sum to **0.65**. For LAUNCH and CONTENT (no labels) the same rule applies to their scoring-v2 hand weights.
- **Creator side and combination:** unchanged from v1 (hand creator weights, harmonic, gate 0.5).
- **Ablations (pre-registered, on the final winning arm, validation):** each signal alone set to missing (0.5); group ablations {S1–S6, S10} (label shares) and {S7, S8, S9} (similarity/engagement); report Δ mutual NDCG@5 with CI. Descriptive.

## 8. Labels

- **Card (circularity guard):** campaign = raw brief + confirmed logistics; creator = v1 profile fields + her **6 most recent captions chosen by date only**, each with platform and format word. **No** A+C1 outputs, derived fields, scores or arms.
- **Judge:** inside Claude Code (no API), one fixed prompt file (neutral rubric: brand side "would this brand want this creator?", creator side "would she accept?", 0–3 each; no emphasis on specific facts), worked examples, preferably one main session; ~5% of pairs re-rated in a different batch to measure drift; model and prompt hash recorded.
- **Sets:** judge check set = 100 train pairs (Mohit + judge); train = the 1,776 v1 train pairs (judge; needed for V3); validation = the 701 v1 validation pairs + 5 pool pairs per validation campaign drawn by seed from the eligible pool stratified by B0 score (2 top tercile, 2 middle, 1 bottom) (judge); test = 25 of the 50 test campaigns (seeded, stratified by vertical) × 10 pairs drawn by seed from their v1 human-labelled pairs (Mohit, blind, read once).
- **Mohit is the only human rater.** Blind rating sheet: randomised order, no scores, no arm, no model outputs.

## 9. Gold briefs (RQ1, RQ5)

- **Annotator:** Mohit, blind (never sees Claude's annotations), using guide v2.1 and the same inputs Claude had (brief, declared categories, required languages, stored deal type).
- **Sample:** 50 campaigns, seed 20261201, stratified by split (20 train, 15 validation, 15 test) × brief style (formal, bullets/casual, Hinglish, minimal; from the stored generation style if available, else from the brief) as evenly as the strata allow. Exclude the 5 pilot campaigns shown as examples in chat. Ids kept private.
- **Agreement metric per dimension:** set-valued F1 (micro over campaigns, treating `not_stated` as the empty set) and top-1 match where values are ranked.

## 10. Evaluation and selection

- Main metric: mutual NDCG@5; also brand, creator NDCG@5 and mismatch@5. For every comparison: per source (v4, v5, pool), source-stratified, within/cross-source decomposition (M48); views all / in-sample / clean; consensus pairs; campaign bootstrap (1,000 validation, 2,000 test).
- **Selection rule (v1):** adopt only if the paired 95% CI of mutual NDCG@5 on combined validation is above 0, not lower on any source, no side drops significantly; ties → simpler.
- Descriptive: RQ1, RQ2, RQ5, ablations, RQ6.

## 11. Gates

| Gate | When | Passes if | If it fails |
|---|---|---|---|
| Gate 1 | after P1 (gold briefs) | a dimension's F1 vs gold ≥ 0.6 | that dimension's signal is dropped from all arms (recorded); no re-annotation after seeing gold |
| Gate 2 | P3, before any judge label is used | judge–Mohit kappa on the 100-pair check set ≥ v1 human–human (0.17 brand, 0.29 creator) | judge labels are not used; validation shrinks to what Mohit can rate |
| Gate 3 | before P8 | selection record (winning arm, weights, every input hash, the strongest rejected arm for descriptive reporting) committed with its SHA-256 | the test script refuses to run |

## 12. Phases (estimates)

| Phase | Work | Build | Mohit |
|---|---|---|---|
| P0 | pre-registration, N01, gold sample draw | 3 h | — |
| P1 | annotation (done, v2.1 fix) + gold briefs + RQ1 + Gate 1 | 4 h | 3 h |
| P2 | creator profiles and clusters (V2a, V2b), best-post index, structured campaign texts | 6 h | — |
| P3 | cards, judge prompt, check set, Gate 2, judge labels train + validation | 7 h | 2.5 h |
| P4 | signals in the harness, caches for every arm; B0 reproduces v1 exactly | 5 h | — |
| P5 | V1 → C → V2a → V2b → V3; ablations; RQ2 | 6 h | — |
| P6 | slates (optional) | 4 h | 1 h |
| P7 | arm G (RQ5) | 1.5 h | — |
| P8 | selection record (Gate 3), blind test, one-time scoring | 3 h | 6 h |
| P9 | report, `monastery_matching_snapshot_v2.json` (v1 format), handoff | 5 h | — |

Total ≈ 40 h build (44 with slates) + ≈ 11.5 h Mohit (12.5 with slates); about 5–7 working days.

## 13. Deferred to Matching v3

RQ7 brief parsing; RQ6 slates if not done here; fine-tuned C1 vectors; taxonomy v1.2 (from unmapped terms); brand confirmation of derived fields on D08 (postscript, frontend).
