# Matching v2 — Content-Aware Matching: pre-registration

Locked 1 Dec 2026, before any Matching v2 label, signal or arm is computed. Source: `MATCHING_V2_PLAN_SPEC.md` v1.1
(SHA-256 `9e935ea46ee7644500d866632501fb74230e91aa8d72151ab54977ef6ab9ec3b`); where the two differ, the spec wins.
This file is never edited; every later change is a dated decision in `DECISIONS_matching_v2.md` (N-numbers).
Its SHA-256 is recorded in N01.

Standing rules: local database read-only; no Supabase; no production, frontend or migration edits (production code
is reused, never edited); derived fields, signals, labels and runs in private run folders; aggregates only in git.

## 1. Purpose and scope

Test whether matching ranks creators better when the campaign and the creator are described in the same content
taxonomy (taxonomy v1.1-draft, definitions d1, SHA-256 `ae44cc73…`) and compared dimension by dimension, measured
on content-aware labels whose raters saw real posts.

| | Status |
|---|---|
| RQ1–RQ5, including V3 | in scope |
| RQ6 slates | optional at the end if time allows, otherwise deferred to Matching v3 |

**Cut order** if time runs short: RQ6 → V2b → C → RQ5 → V2a. **Never cut:** RQ1, RQ2, RQ3, V3.

**Deferred to Matching v3:** RQ7 brief parsing (rule reader vs LLM parser); RQ6 slates if not done here; fine-tuned
C1 vectors; taxonomy v1.2 (from the unmapped terms); brand confirmation of derived fields on D08 (frontend).

## 2. Research questions

| # | Question | Hypothesis | Deciding evidence |
|---|---|---|---|
| RQ1 | How accurately are the six campaign dimensions derived from briefs? | subcategory, tags, language F1 ≥ 0.8; format, intent lower | per-dimension agreement of Claude's annotation (guide v2.1) with Mohit's 50 blind gold briefs (section 9) |
| RQ2 | Do raters who see posts rate differently, and does the judge agree with the human on such cards? | ratings shift for creators whose posts differ from their profile; judge–Mohit kappa ≥ v1 human–human | the same pairs rated on v1 cards vs v2 cards (label change); judge–Mohit kappa on the 100 train check pairs |
| RQ3 | Do per-dimension signals improve ranking on content-aware labels, and which matter? | V1 > B0; subcategory and format matter most | mutual NDCG@5 under the selection rule; the pre-registered ablations (section 6) |
| RQ4 | Does a structured campaign vector (C) beat the raw-brief vector; do subcategory clusters (V2a), label-free sub-clusters (V2b) and best-post matching beat category centroids? | C > raw; V2a / V2b > category centroids, mostly for specialists in broad categories | selection rule; positive–negative separation per similarity signal |
| RQ5 | How much better is matching with human (gold) campaign fields than with derived ones? | small gap if RQ1 agreement is high | arm G vs the same arm with derived fields, paired, on the gold-brief campaigns |
| RQ6 (optional) | Do slates of 3–4 creators chosen for fit + coverage + total budget beat the top 4 by score? | yes, without lowering mean individual quality | slate preference rate with 95 % CI (judge on 30 validation campaigns, Mohit on 10) |

Descriptive, never selecting: RQ1, RQ2, RQ5, the ablations and RQ6.

## 3. Inputs

- **Campaign fields:** the 529 in-scope campaigns annotated under guide v2.1 (private run). Declared categories
  (`preferred_categories`, read through production's category resolver) say whom the brand targets; derived
  subcategories say what the content is about.
- **Creator predictions:** NEW bundle v1.1 (A + C1) per post over all 155,607 posts (v1 run
  `new_bundles_20261129T150021Z_2b1b3364`). P2 first verifies which of the seven dimensions the bundle predicts per
  post; a dimension with no per-post prediction gets no signal (recorded as an N-number).
- **Vectors:** the pinned base-e5 post vectors and the full-coverage campaign / creator search vectors from v1 (M34).
  No new encoder.
- **Splits:** identical to v1: the same campaigns per split and the same 173 held-out creators (`splits_v1.json`,
  SHA-256 `6a159db8…`).

## 4. Signals (all brand-side)

For campaign c and creator k:
- `W_d(c)`: the campaign's values in dimension d with confidence ≥ 0.5; a commercial value whose evidence is
  `inferred_from_deal_type` is dropped. `W_d(c)` empty or `not_stated` → the signal is **missing**.
- `P_d(k)`: k's completed, non-gated posts with a prediction in dimension d; `q_p` the prediction's confidence;
  `n = |P_d(k)|`.
- **Confidence-weighted share:** `share_d(k, W) = Σ_{p∈P_d(k)} q_p · 1[pred_p ∈ W] / Σ_{p∈P_d(k)} q_p`; for
  multi-label dimensions (subject tags) `1[any pred_p ∈ W]`.
- **Evidence scaling (shrink to neutral):** `e(n) = min(1, n / 10)`; `signal = e(n) · raw + (1 − e(n)) · 0.5`;
  n = 0 → missing. Applied once, inside each of S1–S6 and S10, before the 0.5 fallback.
- **Within-pool percentile:** the pool of c is every creator scored for c in the harness cache (ELIGIBLE and REVIEW,
  as v1). `pct(x) = (#pool creators with value < x + 0.5 · #with value = x, excluding the creator itself) /
  (N_valid − 1)` over creators whose value is not missing; N_valid < 5 → missing.
- **Missing → 0.5** (production's prior). No missing-value indicator is ever fed to a model (v1, M55).

| # | Signal | Raw value |
|---|---|---|
| S1 | subcategory share | `share_subcategory(k, W_subcategory)` |
| S2 | tag overlap | `share_tag(k, W_tags)` (multi-label) |
| S3 | format match | formats ranked f1, f2, f3 with weights 1.0, 0.7, 0.5: `min(1, Σ_i w_i · share_format(k, {f_i}))` |
| S4 | intent match | `share_intent(k, W_intent)` |
| S5 | commercial style | denominator restricted to k's posts whose commercial intent ≠ organic; `share_commercial(k, W_commercial)`; n counts only those posts (none → missing) |
| S6 | language share | `share_language(k, W_language)`; `unclear` posts excluded from the denominator; campaign groups are already in the creator vocabulary (the M36 mapping only reads required ISO codes) |
| S7 | relevant engagement | mean engagement rate of k's posts whose subcategory ∈ W_subcategory (≥ 3 such posts, else missing) → `pct` within pool |
| S8 | best-post similarity | mean of the 3 highest cosines between k's post vectors and the campaign vector (≥ 3 posts) → `pct` within pool |
| S9 | cluster similarity | max cosine between k's cluster centres and the campaign vector → `pct` within pool; clusters per arm (section 5) |
| S10 | recency | among k's posts in the 90 days before the snapshot date (≥ 3 posts, else missing): `share_subcategory(k_90d, W_subcategory)` |

**R4 (language rule)** runs in every content arm with the approved M36 ISO-to-group mapping (v1 option 2), so the
v1 key mismatch (M37) never hides eligible creators.

## 5. Arms and comparison order

| Arm | Definition |
|---|---|
| B0 | E5b-brand, content off (the v1 selection, M51) |
| B1 | v1 content on with NEW, scoring-v2 weights (reference) |
| V1 | B0 with content signals S1–S7, S9 on v1 category clusters, S10 (nine signals; no S8) |
| C | the winner so far, with the campaign vector built from the derived fields as a structured text instead of the raw brief: `"{platforms} {deliverable formats} about {subcategory names}{, topics: tag names}; style: {editorial format names}; purpose: {intent names}; {commercial phrasing}; language: {language group names}."` (`not_stated` fields omitted; taxonomy names), encoded as a `passage:` with the v1 search encoder recipe |
| V2a | the winner so far + S8; S9 on subcategory clusters (A + C1 subcategory; < 5 posts → the category cluster; centre = mean of base-e5 vectors weighted by prediction confidence × recency weight `0.5^(age_days/180)`) |
| V2b | as V2a with S9 on label-free clusters: within each category with ≥ 10 posts, k-means on the post vectors, `k = min(4, floor(n / 10))`, seed 13; clusters < 5 posts merged into the nearest; centre weighted by recency only |
| V3 | the winning arm's signals with brand weights learned by logistic regression (the v1 trainer, non-negative, L2 chosen on validation) on content-aware train labels; per objective where ≥ 150 labels |
| G | the winning arm with Mohit's gold campaign fields instead of Claude's, on the gold-brief campaigns (RQ5; descriptive) |

**Order:** V1 vs B0 → C vs the winner → V2a vs the winner → V2b vs the winner → V3 vs the winner; then G
(descriptive) and the ablations. Ten-signal arms are those that add S8 (V2a, V2b and anything built on them).

## 6. Weights and ablations

- **V1 hand weights, fixed now, per objective:** `content_fit` and `cluster_engagement` leave the brand side
  (replaced by the signals). The content signals together get **0.35**, split evenly (V1: 0.35 / 9 each;
  ten-signal arms: 0.035 each). The remaining brand features (category_fit, reach_fit, engagement, authenticity,
  budget_fit) keep their scoring-v2 proportions, rescaled to sum to **0.65**. LAUNCH and CONTENT (no labels) follow
  the same rule on their scoring-v2 hand weights. All content signals are brand-side.
- **Creator side and combination:** unchanged from v1 (hand creator weights, harmonic, creator gate 0.5).
- **Ablations** (on the final winning arm, validation, descriptive): each signal alone set to missing (0.5); groups
  {S1–S6, S10} (label shares) and {S7, S8, S9} (similarity / engagement); Δ mutual NDCG@5 with its CI.

## 7. Labels

- **Content-aware card (circularity guard):** campaign = the raw brief + confirmed logistics; creator = the v1
  profile fields + her **6 most recent captions chosen by date only**, each with its platform and format word.
  **No** A + C1 outputs, derived fields, signals, scores or arms on any card.
- **Judge:** inside Claude Code (no API), one fixed prompt file with a neutral rubric — brand side "would this brand
  want this creator?", creator side "would she accept?", 0–3 each, no emphasis on specific facts — and worked
  examples; preferably one main session; about 5 % of pairs re-rated in a different batch to measure drift; model
  and prompt SHA-256 recorded.
- **Sets:** judge check set = 100 train pairs (Mohit + judge); train = the 1,776 v1 usable train pairs (judge;
  needed for V3); validation = the 701 v1 usable validation pairs + 5 pool pairs per validation campaign drawn by
  seed from the eligible pool, stratified by B0 score (2 top tercile, 2 middle, 1 bottom) (judge); test = 25 of the
  50 v1 test campaigns (seeded, stratified by vertical) × 10 pairs drawn by seed from their v1 human-labelled pairs
  (Mohit, blind, read once) = 250 pairs.
- **Mohit is the only human rater**, rating blind: randomised order, no scores, no arm, no model output.

## 8. Metrics, views and selection

- **Main metric:** mutual NDCG@5 (mutual = the lower of the two side ratings). Also brand and creator NDCG@5 and
  mismatch@5.
- **Every comparison reports:** per source (v4, v5, pool), source-stratified, the within- / cross-source
  decomposition (M48); views all / in-sample / clean; consensus pairs; per rater where there is more than one;
  campaign bootstrap (1,000 resamples on validation, 2,000 on test). The v1 noise ceiling (0.555) is context only.
- **Selection rule (v1):** a change is adopted only if the paired 95 % CI of mutual NDCG@5 on combined validation is
  above 0, the point estimate is not lower on any source, and no side's NDCG@5 drops significantly; otherwise, and
  on ties, the simpler choice stays.
- **One-time test:** the 250 test pairs are rated by Mohit and scored once, by a script locked to the hash of the
  selection record (Gate 3), against B0; no re-selection afterwards.

## 9. Gold briefs (RQ1, RQ5)

- **Annotator:** Mohit, blind (never sees Claude's annotations), with guide v2.1 and the same inputs Claude had
  (brief, declared categories, required languages, stored deal type).
- **Sample:** 50 campaigns, seed 20261201, stratified by split (20 train, 15 validation, 15 test) × brief style
  (formal, bullets / casual, Hinglish, minimal) as evenly as the strata allow; drawn at P0 (N01); ids kept private.
- **Agreement per dimension:** set-valued F1 (micro over campaigns; `not_stated` = the empty set) and top-1 match
  where values are ranked.

## 10. Gates

| Gate | When | Passes if | If it fails |
|---|---|---|---|
| Gate 1 | after P1 (gold briefs) | a dimension's F1 vs gold ≥ 0.6 | that dimension's signal is dropped from all arms (recorded); no re-annotation after seeing gold |
| Gate 2 | P3, before any judge label is used | judge–Mohit kappa on the 100-pair check set ≥ v1 human–human (0.17 brand, 0.29 creator) | judge labels are not used; validation shrinks to what Mohit can rate |
| Gate 3 | before P8 | the selection record (winning arm, weights, every input hash, the strongest rejected arm for descriptive reporting) is committed with its SHA-256 | the test script refuses to run |

## 11. Phases

P0 pre-registration and gold draw · P1 gold briefs, RQ1, Gate 1 · P2 creator profiles, clusters, best-post index,
structured campaign texts · P3 cards, judge prompt, check set, Gate 2, judge labels · P4 signals in the harness (B0
must reproduce v1 exactly) · P5 V1 → C → V2a → V2b → V3, ablations, RQ2 · P6 slates (optional) · P7 arm G · P8
selection record (Gate 3), blind test, one-time scoring · P9 report, `monastery_matching_snapshot_v2.json`, handoff.
