# Matching v3: pre-registration

Machine-readable record: `config/matching_v3_preregistration.json`, version 2 (SHA-256 in R03; version 1 in R01).
Plan: `MATCHING_V3_PLAN_SPEC.md` v1.1 (SHA-256 `a21bdcf7…faa9`), which wins where this summary differs, except for the
R03 amendment below. Fixed on 2 Dec 2026, before any v3 label exists.

**Amendment R03 (2 Dec 2026, before any label):** best_post follows the v2 S8 recipe (mean of the top-3 post cosines,
at least 3 posts), not "max cosine", which contradicted the spec's own "v2 S8 recipe"; a descriptive ablation CF1−NC
(CF1 without the commercial component) is added outside the selection rule; the cold condition is stated exactly.
Nothing is learned from labels: every weight below is hand-set and frozen here.

## Scope

RQ1 (content-first CF1 vs B0), RQ2 (format and intent: CF1 vs CF1−FI), RQ3 (budget: CF2 vs CF1), RQ4 (cold profile),
RQ8 (judge agreement, Gate 3); a gold-requirements check; a 100-pair human mini set (comparison only). Deferred: RQ5
(real creators), RQ6 (slates), RQ7 (LLM parser).

## Campaigns, eligibility, sample

- **Pool:** all 1,648 creators with a profile, no split restriction. Eligible = ELIGIBLE or REVIEW under the 13
  production rules (content-on statuses, R4 through the M36 mapping, the D1 fix), then the budget filter: drop when
  her floor (min_rate_inr) is above the offer (max_rate_inr, else budget_max), no stretch; a missing floor passes.
- **Sample:** 100 campaigns, seed 20261202: the gold campaigns plus 50+ drawn by declared category; a campaign with an
  eligible pool under 15 or failing Gate 1 is replaced by the next by seed and logged. Result: **47 gold** (3 gold
  replaced, R01), 53 non-gold; **validation 40 (20 gold) / test 60 (27 gold)**, stratified by gold flag and category.
  The split is frozen; test labels are not read before P7.
- **Requirements:** derived fields (guide v2.1, as annotated), gold kept alongside for gold campaigns; a structured
  requirement text with all 7 dimensions, encoded with the v1 search recipe (query role).

## Content alignment (CA)

Components, each shrunk toward 0.5 by e(n) = min(1, n/10): sub 0.30, best_post 0.25 (within-pool percentile of the
mean of the creator's top-3 post cosines, v2 S8 recipe; R03), format 0.15, intent 0.10, commercial 0.10, tags 0.10; CA = weighted mean of the components present
(0.5 when none). Language and category are not in CA. Ablations: CF1−FI (format and intent removed); CF1−NC
(commercial removed; descriptive only, not part of the selection rule).

## Arms (Sr = harmonic(Sb, Sc), gate 0.5, same pool)

| Arm | Sb | Sc |
|---|---|---|
| B0 | production scoring-v2 per objective | production creator weights |
| CF1 | 0.65 CA + 0.15 category_fit + 0.10 RQ + 0.10 budget_fit | 0.45 DA + 0.35 AFF + 0.20 OTHER |
| CF2 | 0.75 CA + 0.15 category_fit + 0.10 RQ | as CF1 |
| HY | 0.65 × B0 brand (rescaled) + 0.35 CA | as B0 |

**Feature mapping (frozen):** RQ = mean(reach_fit, engagement); AFF = category_pref; OTHER = mean(deal_model_fit,
rules_fit, workload_fit); constants left out (authenticity, values_fit, brand_pref); cluster_engagement left out
(content-derived). DA = min(1, offered ÷ ask), offered = max_rate_inr else budget_max (no planned-creator-count field),
ask = production price_check; missing → 0.5. CF arms use one Sb formula for every objective.

**Cold profile:** profile category / subcategory fields set to missing (category_fit → 0.5); CA unchanged; every arm in
both conditions. Implemented as `creator_profiles.categories` blanked; the profile / bio search vector (content_fit) is
kept (R03).

## Labels and judges

Candidate pool per campaign: union of each arm's top 10 in both conditions, random eligible fill to 20, cap 25. Cards
follow v2's circularity guard. Three 1–5 ratings: content_fit (reduced card), brand_overall, creator_accept. Judge A =
Claude (`claude-opus-5-5`), Judge B = ChatGPT run by Mohit. Check set: 100 validation pairs, Judge A sealed first.
**Gate 3:** content_fit kappa (A vs B) ≥ 0.6; one prompt revision allowed; otherwise content_fit is exploratory.

## Evaluation and selection

NDCG@10 per campaign (gain = rating − 1) for each rating; P@5, mean top-3 rating, rank of the best-rated creator;
paired campaign bootstrap, 2,000 resamples, seed 20261202; per source, per condition and per campaign objective
(descriptive). **Selection (validation, X vs B0):** content_fit gain CI > 0; brand_overall and creator_accept not
significantly worse; no source dropping > 0.01 significantly; for both judges; rule 1 also in the cold condition (or a
larger cold gain). Ties → CF2 > CF1 > HY; none → B0 stays and CF1 vs B0 is descriptive on test. Test once (P7).
