# Matching v3: content-first matching — plan spec (v1.1, 1 Dec 2026)

This file is the exact spec for Claude Code. Where it and any other note differ, this file wins. Readable plan for people: https://claude.ai/artifact/ENmgK16WLJya91U6MkismQ

Repo location: `docs/ml/matching-v3/MATCHING_V3_PLAN_SPEC.md`. Code: `backend/app/ml/training/matching_v3/`. Decision log: `docs/ml/matching-v3/DECISIONS_matching_v3.md`, with R-numbers (R01, R02 …). Private run folders: `.local/evidence/matching_v3/`.

## 1. Question

When the campaign's content requirements are known (all 7 taxonomy dimensions), does a creator's **content** (her posts) rank her better than today's scorer B0?
- Budget becomes a hard filter, plus a small tie-breaker.
- On the creator side, budget becomes "deal attractiveness".
- Nothing is learned from labels: all weights are hand-set and frozen in P0.

## 2. Standing rules (every phase)

- **Data access:**
  - Local DB is read-only.
  - No Supabase.
  - No production, frontend or migration edits. Experiment code lives in `matching_v3/` and may import production code but never change it.
- **Outputs:**
  - Briefs, captions, ids and ratings go only to private run folders, each with a manifest and SHA256SUMS.
  - Only aggregates go into git.
- **Git:**
  - Commit only after Mohit approves the file list.
  - Push only when Mohit says "push".
- **Other:**
  - No ANTHROPIC_API_KEY set globally.
  - No new data provider without asking Harsh.
- **Rule H:** every human task uses a standalone HTML page (see the prompts file).

## 3. Scope

| RQ | In this run | Question |
|---|---|---|
| RQ1 | yes | Does content-first (CF1) beat B0 on content fit, without losing on overall? |
| RQ2 | yes | Do format and intent add value? Ablation: CF1 without format and intent |
| RQ3 | yes | Budget: CF2 (filter only) vs CF1 (filter + tie-breaker), creator side |
| RQ4 | yes | Cold profile: is CF1's gain over B0 at least doubled? |
| RQ5 | **deferred** | Real creators |
| RQ6 | **deferred** | Slates |
| RQ7 | **deferred** | LLM parser vs rule reader |
| RQ8 | yes | Do the two judges agree on content fit? Gate 3 |

Also: a gold-requirements check, and a human mini set (100 pairs, comparison only).

## 4. Campaigns and requirements

- **Source:** the 7-dimension campaign fields Claude Code derived on 1 Dec for all 529 campaigns (guide v2.1), and Mohit's 50 gold campaigns from v2 P1. Locate both in the v2 run folders and record their paths and SHA-256 values.
- **Sample:** 100 campaigns, seed 20261202.
  - All 50 gold campaigns are included.
  - The other 50 come from the remaining 479, stratified by declared category (proportional; at least 1 per category if possible).
  - Exclude any campaign with an eligible pool under 15 after filters (section 5). Replace it with the next one by seed and log it.
- **Split:** 40 validation / 60 test, stratified by gold flag (20/30) and by category. The split is frozen in P0. Test labels are not read before P7.
- **Requirement fields per campaign:**

  | Field | Dimension |
  |---|---|
  | categories | declared, and used as is |
  | subcategories | 0–3 |
  | subject_tags | 0–5 |
  | formats_wanted | 0–3 |
  | formats_not_wanted | 0–3; empty if not derived |
  | intents | 1–2 |
  | commercial_intents | 1–2 |
  | language_groups | 1–4 |

  - "not stated" = an empty set.
  - Primary = derived. For gold campaigns, also keep gold as `requirements_gold`.
- **Requirement text** for the best-post similarity: a structured text built from the fields, using the arm C template from v2 spec section 6 with all 7 dimensions. Encode it with the v1 search encoder recipe (E5, "query: " prefix).
- **File:** `<run>/campaign_requirements.json`, with keys campaign_id → {derived, gold?, text, text_vector_ref, split}.
- **Gate 1:** every sampled campaign has at least one category and one subcategory in `derived`. A campaign failing this is replaced and logged.

## 5. Eligibility (all arms, both conditions)

- The 13 production eligibility rules, as in v2, with:
  - **D1 fix:** R4 language through the M36 mapping (en → english + hinglish; hi → hindi + hinglish; regional codes → other_indian_languages_and_dialects).
  - **Budget filter:** drop the creator if her floor (min_rate_inr preference) is above the offer (the campaign's max_rate_inr, else budget_max), with no stretch. If min_rate_inr is missing, she passes. This is the D2-style pay cap. (v1.1: the floor, not the rate-card ask, so that DA still varies after the filter.)
- **Creator pool:** all creators with a profile, with no split restriction (v3 splits campaigns, not creators, and learns nothing). v2 parity uses v2's own pools.
- The rules are implemented in experiment code only. Production is not edited.

## 6. Content alignment score CA(creator, campaign)

**Inputs:** the per-post predictions of the A+C1 NEW bundle (the same run used in v2).

**Shrinkage:**
- n = number of the creator's posts with a prediction in that dimension.
- e(n) = min(1, n/10).
- shrink(x) = e(n)·x + (1 − e(n))·0.5. If n = 0, the component is missing.

**Components** (each in [0, 1]; computed only if the campaign's field is non-empty, otherwise left out):

| Key | Weight | Definition |
|---|---|---|
| sub | 0.30 | shrink(confidence-weighted share of posts whose top subcategory ∈ campaign subcategories) |
| best_post | 0.25 | max cosine between the campaign requirement vector and the creator's post vectors (v2 S8 recipe), as a within-pool percentile for that campaign |
| format | 0.15 | shrink(clip(share_wanted − share_not_wanted, 0, 1)); shares are confidence-weighted over posts' top format |
| intent | 0.10 | shrink(confidence-weighted share of posts whose intent ∈ campaign intents) |
| commercial | 0.10 | shrink(confidence-weighted share of posts whose commercial intent ∈ campaign commercial intents) |
| tags | 0.10 | shrink(share of posts with ≥ 1 subject tag ∈ campaign tags) |

**Combination:** CA = Σ wᵢ·cᵢ / Σ wᵢ over the components present. If none is present, CA = 0.5.

**Notes:**
- Language and category are not part of CA. Language is a filter; category is handled by category_fit.
- **Ablation CF1−FI:** format and intent are removed and the rest renormalise.

## 7. Arms

All arms use Sr = harmonic mean(Sb, Sc), the gate at 0.5 as in production, and the same eligible pool.

| Arm | Sb (brand side) | Sc (creator side) |
|---|---|---|
| **B0** | Production scoring-v2 brand weights per objective, unchanged (e.g. AWARENESS budget_fit 0.57, category_fit 0.29; E5b-brand, content off) | Production creator weights, unchanged (category_pref 0.30, pay_fit 0.30, deal_model_fit 0.15, workload_fit 0.10, rules/values/brand_pref 0.05 each) |
| **CF1** | 0.65·CA + 0.15·category_fit + 0.10·RQ + 0.10·budget_fit | 0.45·DA + 0.35·AFF + 0.20·OTHER |
| **CF2** | 0.75·CA + 0.15·category_fit + 0.10·RQ | as CF1 |
| **HY** | 0.65 × (B0 brand weights, rescaled to sum 1) + 0.35·CA | as B0 |

Definitions:
- Features that are constant for every pair (with content off: authenticity, values_fit, brand_pref) are left out of these averages.
- **RQ** = mean(reach_fit, engagement). cluster_engagement is left out (content-derived; overlaps CA).
- **DA** = min(1, offered ÷ ask). Offered = max_rate_inr, else budget_max (no planned-creator-count field exists). Ask = production price_check (rate-card price for the campaign's deliverables). Either missing -> DA = 0.5. Report DA's distribution in P2; flag if >80% of pairs are exactly 1.
- **AFF** = category_pref.
- **OTHER** = mean(deal_model_fit, rules_fit, workload_fit).
- CF arms use one Sb formula for every objective; B0 and HY keep production's per-objective weights.
- Missing feature values become 0.5 (v2 rule).

## 8. Cold-profile condition (RQ4)

- A copy of the creator pool where the profile's category and subcategory fields (and anything derived only from them, e.g. category_fit's profile input) are set to missing. Posts are unchanged.
- category_fit therefore falls back to 0.5 for every arm. CA is unchanged by design.
- Every arm is scored in both conditions.
- Labels do not depend on the condition (section 9): the truth about a pair is the same.

## 9. Labels

**Candidate pool per campaign:**
- the union of the top-10 from each arm (B0, CF1, CF2, HY) in both conditions, deduplicated;
- plus random eligible fill (seed 20261202) up to 20;
- cap 25 per campaign (if the union is larger, keep the top-10 of B0 and CF1, then the rest in round-robin order by seed).
- Expect about 40 × 20 = 800 validation pairs and 60 × 20 = 1,200 test pairs.

**Cards (circularity guard, as in v2):**
- **Campaign:** the raw brief, plus a "Brand's requirements" box listing the requirement fields in words (derived), plus confirmed logistics.
- **Creator:** v1 profile fields, plus the 6 most recent captions chosen by date only, with platform and format word.
- No A+C1 outputs, CA, scores, ranks or arm names. Unit test this.

**Three ratings per pair, each 1–5 with a one-line reason:**
1. **content_fit:** "Looking only at her posts and the brand's requirements, how well does her content match what the brand wants?" The judge sees a reduced card: no budget, rates, follower counts or location.
2. **brand_overall:** "Would this brand want to work with her?" Full card.
3. **creator_accept:** "Would she likely accept this campaign?" Full card.

The judge prompt file is `docs/ml/matching-v3/JUDGE_PROMPT_v3.md`. Record its hash. It has 6 worked examples from campaigns outside the sample.

**Judges:**
- **Judge A:** Claude (`claude-opus-5-5`) in Claude Code. Batches of about 100; 5% of pairs repeated in another batch for drift.
- **Judge B:** ChatGPT, run by Mohit. Claude Code exports the batches as JSONL plus a prompt text file. Mohit runs them and saves a JSON result. Claude Code imports, validates and reports.

**Check set:**
- 100 pairs from the validation pool (seeded, stratified by B0 rank band).
- Rated by Judge A (sealed before anything else), Judge B, and optionally Mohit (Rule H page, same three questions).

**Gate 3 (RQ8):**
- Pass: quadratic-weighted kappa between Judge A and Judge B on content_fit is ≥ 0.6.
- If it fails: revise the prompt once (record it), rerun the check set, and recompute.
- If it still fails: continue, and label every content_fit result "exploratory".

**Gold check:** for the 20 gold validation campaigns, CA is also computed with `requirements_gold`. Report the CF1 ranking difference.

## 10. Evaluation

**Main metric:** NDCG@10 per campaign over its labelled pool, with gain = rating − 1. It is computed for:
- content_fit
- brand_overall
- creator_accept

**Secondary metrics:**
- P@5 (share of the top 5 rated ≥ 4)
- mean rating of the top 3
- rank of the best-rated creator

**Confidence intervals:**
- Paired bootstrap over campaigns, 2,000 resamples, seed 20261202, 95% CI.
- Report per source (v4, v5, pool, as in v2) and per condition.

All validation and test results are also reported by campaign objective (descriptive; not part of the selection rule).

**Selection rule (validation; each arm X vs B0, normal condition):**
1. The content_fit NDCG gain has a CI lower bound > 0.
2. brand_overall and creator_accept gains each have a CI upper bound > 0 (not significantly worse).
3. No source has a drop > 0.01 whose CI excludes 0.
4. Rules 1–3 hold for Judge A and for Judge B separately.
5. Rule 1 also holds in the cold-profile condition, or the cold gain is larger than the normal gain.

If several arms pass:
- the largest content_fit gain (Judge A) wins;
- a tie (difference < 0.005) goes to the simpler arm, in the order CF2 > CF1 > HY.

If none pass, the "selected" arm is B0 (no change). In that case, CF1 vs B0 is still run on test as **descriptive only**.

**Test (P7), once:**
- Selected arm (or CF1 if none) vs B0, in both conditions, with both judges.
- Replicated = rules 1 and 2 hold on test for Judge A.

**Also reported:**

| RQ | What is reported |
|---|---|
| RQ2 | CF1 vs CF1−FI, all metrics |
| RQ3 | CF2 vs CF1, creator_accept and brand_overall |
| RQ4 | gain(CF1 − B0) in cold vs normal |
| RQ8 | kappa per question, with CIs |
| Human mini set | Mohit vs each judge (comparison only, no gate) |

## 11. Outputs

- **Pre-registration:**
  - `config/matching_v3_preregistration.json`, with its SHA in the decision log;
  - `docs/ml/matching-v3/PREREGISTRATION_v3.md`.
- **Selection record:** `config/matching_v3_selection_record.json` (with SHA), written before test labels are read.
- **Final docs:**
  - `docs/ml/matching-v3/final_report.md`;
  - `HANDOFF_matching_v3.md`;
  - `monastery_matching_snapshot_v3.json` (aggregates only);
  - `docs/ml/matching-v3/OUTCOME_LOGGING_SPEC.md`.

## 12. Outcome logging spec (written in P8; design only)

Events, each linked to `match_score` by id:

| Event | Fields |
|---|---|
| impression | campaign_id, creator_id, rank, arm, match_score_id, ts |
| profile_view | + dwell time |
| shortlist | — |
| invite | + offered pay |
| accept / decline | + reason from a fixed list: pay, timing, content fit, other |
| completion | on time: yes/no |
| brand rating | 1–5 |

Rollout:
1. Log only, with B0 live, for 4–8 weeks.
2. Then interleaving of B0 and the winner.
3. Later, A/B testing, with outcome labels replacing AI labels.

Store ids and aggregates, never message text. No production code in v3.
