# Matching v2: handoff for the matching team

Short version of `final_report.md`. All v2 results are validated against AI judges (Claude + a second model
family), not humans.

## 1. Keep B0 in production

No content arm beat B0 under the pre-registered rule, and the strongest one (V2a) did not replicate on the one-time
test. Keep: content off, profile category_fit, the scoring-v2 brand weights (M51), hand creator weights, harmonic
combination, creator gate 0.5 (N14, N20).

## 2. Fix in production (from v1, still open)

| Id | What | Why |
|---|---|---|
| D1 | R4 compares campaign ISO language codes with content-summary language groups | With content on, ~97 % of eligible pairs would go to REVIEW. Map ISO codes to groups (`en` → english + hinglish, `hi` → hindi + hinglish, regional codes → other Indian languages), as v2 did for every content arm (N13). |
| G1 | CONTENT_TYPE is a hard FAIL | Soften to REVIEW when the creator lacks the main deliverable's format. |
| D2 | `creator_hard_boundary_cap` is configured but never applied | Apply the pay cap in `PairEngine` (or remove the setting). |
| G5 | Campaigns without a per-creator budget | budget_fit / pay_fit go missing for 19–30 % of pairs; ask brands for a per-creator budget. budget_fit earns its weight: removing it costs −0.020 overall and −0.029 where it is present, through the creator side (N22; v1 M53 −0.022). |

## 3. Start outcome logging now

Log per pair: shortlist, invite, accept, collaboration rating. Matching v3 needs real outcomes; v2 could only use AI
judges.

## 4. Leading candidate: post similarity (V2a-style)

The best-post similarity (S8) and the subcategory-cluster similarity (S9) separate good from poor pairs best (AUC
~0.71) and carry V2a's validation gain (removing both costs −0.029). Use them now for **explanations** ("posts like
this campaign's brief"); consider them for **ranking** only after outcome data confirm them (they did not replicate on
the test). Learned weights (V3) hurt the creator side; keep hand weights if they are tried.

## 5. Campaign fields

Derived campaign fields are good enough for ranking: matching with Mohit's gold fields gave the same quality (RQ5,
N16). Brand confirmation of these fields on D08 is optional, for trust rather than accuracy. Subject tags, editorial
formats and intent were too ambiguous to derive from briefs (RQ1, Gate 1).

## 6. Taxonomy v1.2 proposals (from the annotation's unmapped terms)

341 of 529 annotated campaigns used a phrase the taxonomy has no term for (428 phrases, 102 distinct). Most frequent:
giveaway (37), UGC (21), fan club membership (15), wellness consultation (14), outfit of the day (13), look-book (12),
herbal oils (11), study-with-me (11), wash test (11), myth vs fact (11), tech course (10), lip-sync trend (8), taste
test (8), process showcase (8), gift reveal (8), room tour (7), what's-in-my-bag (7), durability check (6),
get-ready-with-me (6). Formats such as UGC, giveaway, GRWM, OOTD, room tour and taste / wear / wash tests are candidate
editorial formats; course, membership and consultation products suggest service subcategories.

## 7. Files

`DECISIONS_matching_v2.md` (N01–N23), `final_report.md`, `monastery_matching_snapshot_v2.json`,
`config/matching_v2_selection_record.json`, code in `backend/app/ml/training/matching_v2/` and
`backend/scripts/matching_v2.py`. Private run folders hold every per-pair file.
