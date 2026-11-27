# BrandBridge AI — Matching, Search, Opportunities and Discovery: Architecture v3.1

*24 Nov 2026 (revision 5) · replaces v2 and v3 · `main` at `3317982`, Alembic head `0017_rag_documents` · **one migration: `0018_matching_inputs`** · demo 5 Dec 2026 · companion: Build Manual v2.0 (Part 7 F7–F9, Part 10)*

**Status.** Matching v1 and v2 were never implemented; nothing in this document is on `main` yet except where it says **Exists**. v3.1 checks every statement against the repository at `3317982`:
- main has RAG v1 (PR #46, Manjusha): migration `0017_rag_documents`, already on Supabase. Matching's migration therefore follows it, as `0018_matching_inputs`.
- main already has `eligibility-v3` (R1–R9 with the follower floor and the budget stretch).
- The collaboration vocabulary is exactly `PAID`, `AFFILIATE`, `BARTER` and `GIFTING`. `BARTER_PLUS_FEE` is **not supported**: the legacy value in creator preferences is remapped from the creators' own posts, and every campaign gets a supported deal type (§9.1).
- **Supabase is the target.** Work and tests run on a local copy of Supabase. The Docker freeze image is not used as a database; only its split file `splits_v1.json` is (§12).
- `ck_brand_vertical` only allows the 12 legacy verticals.

All schema work is **one** revision, `0018_matching_inputs`, delivered as a tested patch in `BrandBridge_0018_matching_inputs.zip`.

**Revision 5 changes (24 Nov):**
- **`pair_labels.ml_split`** (new column in 0018): every label carries its split, train / validation / test, equal to its campaign's brand split. The labels made earlier in Data Studio, and the 507 rubric labels, are all on test campaigns and are marked `test` (§9, §12).
- **No human labelling for train / validation.** Claude Code rates every train / validation pair blind with the same 0–3 rubric the people used (protocol `ai-label-v1`). The labels are stored as `pairs-v4-ai-train` / `pairs-v4-ai-val`; the test labels stay human (§6.3, §12).

**Revision 4 changes (24 Nov):**
- **Creator split = v1/v2.** `creator_profiles.ml_split` (the 0016 column already in Supabase) is revised to match v2: the 1,648 v2 creators split 70 / 15 / 15 train / validation / test, with all 173 held-out creators in test. Users added after v2 → NULL. Brands and campaigns keep the v2 split (§12).
- *(Superseded by revision 5)* Train / validation labelled by people in Data Studio.
- **Synthetic deal types.** Every campaign gets PAID / BARTER / AFFILIATE / GIFTING. Unknown unpaid campaigns get a seeded synthetic GIFTING (35 %) or BARTER. No BARTER_PLUS_FEE (§9.1).

**Revision 3 changes (24 Nov):**
- **Supabase-first.** The freeze split is carried into Supabase from the file `splits_v1.json`: brands, their campaigns, and the 173 held-out creators (creator split `test`). Leakage guards block the write. Claude Code works on a local copy of Supabase, not on the freeze image (§12).
- **Deal models.** `BARTER_PLUS_FEE` is not supported. Creators are remapped to BARTER / AFFILIATE / GIFTING from their posts (PAID kept); campaigns that had it become BARTER / AFFILIATE / GIFTING; every campaign without a deal type gets one from its brief and budget (§9.1).
- **Rollout.** A first PR (0018 inputs) is merged and applied to Supabase before the matching code is built (PR 2).

**Revision 2 changes (24 Nov):**
- **Migration.** Renumbered from 0017 to 0018, after RAG.
- **Brand split.** The train / validation / test split is **the data freeze split** (`splits_v1`, Docker freeze images v1 and v2) instead of a split by label volume.
- **Test labels.** The existing human labels stay the final test labels.
- **Train and validation labels.** These pairs are labelled by the pair-rubric-v2 engine (§12).

## 0. What changed from v2

| Topic | v2 said | v3 (now) | Why |
|---|---|---|---|
| New tables | `match_runs` + `campaign_terms` | **No new tables.** `match_scores`, `match_evidence`, `eligibility_exclusions` and `experiment_runs` (all designed for this in the Build Manual, migration 0007) carry the runs. Campaign terms become 3 columns on `campaign_requirements` | Appendix B: the existing tables already hold scores, components, versions, evidence and exclusions |
| Table changes | 4 extended, 2 new | **One migration, `0018_matching_inputs`** (after RAG's `0017_rag_documents`): 10 columns on 6 tables (all nullable or defaulted) + `ck_brand_vertical` widened to the taxonomy ids | Only what a rule, a screen or traceability needs |
| Audience | R14 off, `audience_fit` weight 0 | **Removed** from rules, features and screens | Nothing stores audience demographics |
| Taxonomy | invented "groups" (taxonomy 1.2) | **the shared `brandbridge_taxonomy.json` (1.1-draft)** used as-is for creators, campaigns and brand vertical; legacy values normalised on read through a crosswalk built from the file's own `source_categories` | One reference; no invented ids; no lossy data migration |
| Brand split | labelled brands → train; others 50/50 | **The data freeze split** (`splits_v1`, freeze images v1 and v2): 231 / 51 / 44 brands, 397 / 87 / 164 campaigns. The human labels stay the test labels; train and validation pairs get rubric-v2 labels | Results stay comparable with the freeze; the test set stays untouched |
| API names | new `/match-runs`, `/matches` | **The Build Manual §6.4 contract**: `…/recommendations/generate`, `…/recommendations`, `/matches/{campaign}/{creator}`, `…/exclusions`, plus the built `/creators/me/opportunities` | No second vocabulary for the same thing |

**Legend.** **Exists** = on `main` · **New** = this design · **Later** = after the demo · *hypothesis* = a number to tune on validation labels.

---

## 1. Principles

1. **One pair function.** `PairEngine.score(PairFacts, config)` gives a pair the same eligibility, features, Sb, Sc and Sr from Discover, Opportunities and evaluation.
2. **Rules filter, scores rank, people decide.**
3. **Use the tables we already have.** A new table or column needs a rule, a screen or traceability that cannot be met otherwise (Appendix B).
4. **Nothing important is a bare constant.** Thresholds, policies, weights and gates live in versioned YAML; the config hash is stored with every score.
5. **Every shown number is stored first.** Persist, then respond (Build Manual principle 2).
6. **Governed content signals.** Output01/02/03 signals enter scoring only through `ContentSignalsService.matching_summary()`, which returns them only when **every** model is active.
7. **Deterministic first.** LLM pre-fill sits behind a flag and is never the decision.
8. **AGENTS.md.** Routes → services (own the transaction) → repositories (SQL, never commit) → schemas; Alembic with a working downgrade; `compare_metadata` = 0.

---

## 2. Target flow

### 2.1 Discover — campaign → creators (E01–E05, Build Manual F7)

```
D08 brand confirms requirements (+ collaboration model, deliverables, strict budget)
        │ campaign_requirements.confirmed_at
        ▼
POST /campaigns/{id}/recommendations/generate      (auto after confirm; "Refresh" on E01)
        │  services/discovery.py :: generate_for_campaign()
        │  S0 candidates → S1 eligibility (all rules) → S2 profile similarity → S3 features
        │  → S4 Sb/Sc → S5 Sr + gate → S6 persist (one transaction, replaces this campaign's set)
        ▼
match_scores (direction BRAND_TO_CREATOR) · match_evidence · eligibility_exclusions
        ▼
E01  GET /campaigns/{id}/recommendations?status=&limit=&offset=
E02  GET /matches/{campaign_id}/{creator_id}             (role-shaped: brand view)
E03  GET /campaigns/{id}/exclusions                      (per-rule counts + recovery suggestion)
E05  POST /campaigns/{id}/shortlist/check                (shortlist TOTAL vs campaigns.budget_max)
```

### 2.2 Opportunities — creator → campaigns (B11, B12, B16, Build Manual F8)

```
GET  /creators/me/opportunities             (exists; now served from the pair engine)
POST /creators/me/opportunities/refresh     (on demand; also after profile change / new publication)
   for every published, discoverable, confirmed, live campaign:
     the same PairEngine → match_scores (direction CREATOR_TO_BRAND) + evidence + exclusions
   sections: Recommended · Worth a look (below the creator gate) · Not shown (counts per rule)
B12  GET /matches/{campaign_id}/{creator_id}             (role-shaped: creator view; terms, earnings, clashes)
B16  GET /brands/{brand_id}/public
```

The two directions store separate rows (the unique key includes `direction`), and the scores are equal because the inputs and config are the same. That equality is a test.

### 2.3 Global search (A05)

Search stays relevance only. Two changes:
- The page shows the API's `reason` and a "See fit in Discover / Opportunities" link.
- An entity with no current vector falls back to keyword-only, so one stale row never causes a global 503.

---

## 3. Pipeline, and which tables each stage uses

| Stage | What happens | Reads | Writes |
|---|---|---|---|
| S0 Candidates | Discover: published, discoverable, not paused creators. Opportunities: published, discoverable campaigns with confirmed requirements, live on the date | `creator_profiles`, `creator_preferences`, `campaigns`, `campaign_requirements`, `brand_profiles` | — |
| S1 Eligibility `eligibility-v4` | all 13 rules (§4) | `campaign_requirements`, `rate_card_items`, `rate_card_bundles`, `social_accounts`, `social_metric_snapshots`, `creator_availability`, `creator_preferences`, `creator_content_items`, `competitor_registry`, `campaign_competitor_policies`, `collaborations`, `proposals`, `campaigns` | `eligibility_exclusions` (FAIL + REVIEW rows, with `outcome`) |
| S2 Profile similarity | calibrated cosine of the creator's current passage vector with the campaign vector | `creator_representations`, `campaign_representations` | — |
| S3 Features `feat-v2` | detailed features; content signals only from **active** models | `creator_content_clusters` (+ `engagement`), `creator_profiles.content_analysis['output01']` (built from `content_item_predictions`), `social_metric_snapshots`, `creator_preferences`, `brand_profiles`, `brand_products`, `model_versions` | — |
| S4 Scoring | Sb and Sc with weights from `scoring-v1` (hand) or `scoring-v2` (learned) | config, `model_versions` (task `match_ranker`) | — |
| S5 Combine and gate | harmonic Sr; creator gate | `gate.yaml` | — |
| S6 Persist | replace this campaign's (or creator's) set in one transaction | — | `match_scores` (components + versions), `match_evidence` (with `source_table` / `source_id`) |
| S7 Explain | E02 / B12 from stored rows; neighbour deltas | `match_scores`, `match_evidence`, `content_item_predictions` + `creator_content_items` (example posts only) | — |
| Evaluation | same engine, labelled pairs | `pair_labels`, `brand_profiles.ml_split`, creator `ml_split` (0016) | `experiment_runs`, `model_versions` (learned weights) |
| Proposals (existing F10) | an invite or an application links its score | `match_scores` | `proposals.match_score_id` (exists) |

**Tables matching never reads:**
- `wall_*`: Build Manual rule — the Wall never enters ranking.
- `documents` and `document_chunks`: RAG only.
- `ai_execution_logs`: only if LLM pre-fill is switched on.
- `content_item_embeddings`: per-post vectors are already averaged into the clusters.
- `content_item_human_labels`: already applied inside the summary.

---

## 4. Eligibility `eligibility-v4`

The rules live in `core/matching/config/eligibility-v4.yaml`, which the bundle provides as a draft.

**Starting point.** `main` runs `eligibility-v3` (`app/services/eligibility.py`): R1, R2, R3, R8, R4, R5, R6, R7, R9, in that order, using the budget stretch and the follower floor from `stretch_policy.py`. The first FAIL ends the evaluation. v4 keeps those rules and their policies, and changes four things:
- it evaluates every rule instead of stopping at the first FAIL;
- R2 and R3 gain REVIEW outcomes;
- it adds R10–R13;
- it writes `outcome` on every exclusion row.

**Evaluation.** **All** rules are evaluated; the engine no longer stops at the first FAIL. The pair status is:
- **EXCLUDED** if any hard rule FAILs;
- **REVIEW** if any rule returns REVIEW;
- **ELIGIBLE** otherwise.

A requirement that is not set gives SKIPPED.

**Definitions used by the rules:**
- **Active rate:** a `rate_card_items` row with `active` = true, inside its effective dates, for the given `platform` and `content_type`.
- **Verified account:** a `social_accounts` row with `profile_kind` = CREATOR and `verified_by_oauth` = true, still syncing (`sync_status` = OK, token not expired).

| Rule | Code | FAIL (hard) | REVIEW (soft) | Data |
|---|---|---|---|---|
| R1 Geography | `GEOGRAPHY` | placed outside every target | unknown or unresolvable location 0.5; partial overlap 0.6; target city ≠ creator city in the same state 0.8 | creator country/state/city, `places.py`; `geographies` |
| R2 Platform | `PLATFORM` | neither an active rate nor any account on a required platform | active rate without a verified account; verified account without an active rate (price unknown) | `rate_card_items`, `social_accounts` |
| R3 Content type | `CONTENT_TYPE` | offers none of the required deliverables | offers some but not all | `content_types`, new `deliverables`; active rates |
| R4 Language | `LANGUAGE` | no overlap with a *required* language | only preferred-language overlap; < 10 % of posts in the required language (Output03, active models only) | `languages`; summary `language_shares` |
| R5 Budget | `BUDGET` | ask > limit (`budget_stretch_v2`) | B < ask ≤ limit | §5 |
| R6 Creator block | `CREATOR_BLOCK` | paused; brand blocked; campaign or product category in her excluded categories | — | `creator_preferences`; taxonomy ids |
| R7 Availability | `AVAILABILITY` | blocked over the whole window | partial overlap | `creator_availability`; `campaigns.starts_on` / `ends_on` |
| R8 Followers | `FOLLOWERS` | below the floor (`follower_floor_v1`) | between floor and minimum; count unknown | `social_metric_snapshots` |
| R9 Competitor | `COMPETITOR` | `action = EXCLUDE` and a verified paid post inside `lookback_days` | any other match | Appendix A.4 |
| R10 Deal model | `DEAL_MODEL` | — | the campaign's model is not in her `preferred_models` | `campaign_requirements.collaboration_model` (new; PAID / AFFILIATE / BARTER / GIFTING) |
| R11 Content rules | `CONTENT_RULES` | — | the brand's `mandatory_constraints` demand something her `content_restrictions` rule out | both exist |
| R12 Exclusivity | `EXCLUSIVITY` | a **signed** earlier deal's exclusivity window covers this campaign's category or brand and dates | a proposal **in negotiation** would clash | `collaborations` → their `campaigns` + `campaign_requirements.exclusivity_days` / `exclusivity_scope` |
| R13 Workload | `WORKLOAD` | — | she is at or above `max_campaigns_month` in the posting month | `collaborations`, `creator_preferences` |

R14 Audience is **removed**.

**R6, R11 and R12 are different rules:**
- **R6:** her permanent blocks.
- **R11:** content she refuses to make vs what the brand demands.
- **R12:** a time-limited contract with another brand.

**E03 recovery suggestion.** For each hard rule, count the creators excluded *only* by that rule whose shadow Sr would put them in the top 20. Show the threshold change that recovers the most of them. Shadow scores are computed in memory only and are not stored.

---

## 5. Budget — `budget_stretch_v2` (unchanged formula)

The formula is `app/services/stretch_policy.py` exactly as on main; a copy is in the bundle under `reference/`.

```
u(X) = 4·(X/1,000)^−p,  p = ln 8 / ln 100 = 0.4515449934959717
limit = B·(1 + u(B)) rounded UP to ₹100 (raw ≤ 5,000) or ₹1,000, at most 5·B
ask   = max(package price, creator min_rate_inr)
PASS ask ≤ B · REVIEW B < ask ≤ limit · FAIL ask > limit
budget_fit: 1.0 at ≤ B → 0.5 at the limit → 0 beyond
followers (follower_floor_v1): floor = M/(1 + u(M)) rounded DOWN to 100 (raw ≤ 50,000) or 1,000, never below M/5
```

| B | ₹1,000 | ₹2,000 | ₹5,000 | ₹10,000 | ₹20,000 | ₹50,000 | ₹1,00,000 | ₹5,00,000 | ₹10,00,000 |
|---|---|---|---|---|---|---|---|---|---|
| limit | 5,000 | 8,000 | 15,000 | 25,000 | 41,000 | 85,000 | 1,50,000 | 6,21,000 | 11,77,000 |

| M | 1,000 | 10,000 | 25,000 | 50,000 | 1,00,000 | 5,00,000 |
|---|---|---|---|---|---|---|
| floor | 200 | 4,100 | 12,900 | 29,600 | 66,000 | 4,02,000 |

**What v3 adds around the formula** (`reference/budget_extensions.py`, 46 reference tests pass):

1. **Package price.** The price is Σ count × her active rate for each required deliverable, using `campaign_requirements.deliverables`, which is new. A complete-cover bundle counts if it is cheaper. With no deliverables listed, today's cheapest matching rate is used.
2. **Unknown and missing values.** Any required deliverable without an active rate makes the price **unknown**. Those pairs form a separate group and are never called affordable. A missing B (`max_rate_inr` NULL) means R5 is **SKIPPED**; it never becomes 0. Booleans, NaN, infinite, zero or negative budgets are rejected.
3. **Strict mode.** `campaign_requirements.strict_budget` (new) sets the limit to B.
4. **Whole-campaign scope.** On E05, the **sum** of the shortlisted asks is checked against `campaigns.budget_max` with the same policy. An unknown ask makes the total unknown.
5. **Display.** Show B, the limit with its %, the ask, the band and the overrun in ₹ and %. The wording is *"suggested stretch — a recommendation allowance, not permission to spend"*.
6. **Counts and pagination.** Filtering runs over the full candidate set before paging.

---

## 6. Scoring

### 6.1 Objectives

The existing enum is used end to end: `LAUNCH · SALES · AWARENESS · CONTENT`. The Build Manual names map onto it as NICHE_CREDIBILITY → LAUNCH, DIRECT_RESPONSE → SALES and UGC → CONTENT.

### 6.2 Features `feat-v2`

Every feature is in 0–1, with its raw value, a confidence and its evidence. Audience is **not** a feature.

**Brand side**

| Feature | Definition | Source |
|---|---|---|
| `profile_sim` | calibrated cosine (rescale 0.70–0.92, recalibrated on validation) | `creator_representations` ↔ `campaign_representations` |
| `content_fit` | models active: 0.60 × best-cluster cosine (damped by share) + 0.25 × `profile_sim` + 0.15 × category share. Otherwise `profile_sim` | clusters + summary |
| `category_fit` | campaign category / preferred categories vs creator categories, as **taxonomy ids**: same category 1.0, same subcategory 1.0, a related subcategory under the same category 0.7 | taxonomy (§11) |
| `reach_fit` | percentile of her followers on the campaign platforms within the eligible pool, shaped by objective | `social_metric_snapshots` |
| `engagement` | percentile of her median engagement rate within her follower band | `social_metric_snapshots` |
| `cluster_engagement` | best cluster's median engagement relative to her own median (lift), squashed (1.0 → 0.5, 2.0 → about 0.8); null when fewer than 3 posts have counts | `creator_content_clusters.engagement` (new), active models only |
| `authenticity` | `reciprocal.authenticity(sponsored_share)` | Output02 summary, active only |
| `budget_fit` | §5 | budget policy |

**Creator side**

| Feature | Definition |
|---|---|
| `category_pref` | graded overlap with her accepted categories, as taxonomy ids |
| `pay_fit` | the same policy, from her side |
| `deal_model_fit` | 1 if the campaign's model is in her preferences, 0.5 if she gave none, 0 if not |
| `rules_fit` | share of the brand's mandatory constraints that match her own content restrictions; 0 if they conflict |
| `values_fit` | calibrated cosine of her `values_statement` with brand + product text |
| `workload_fit` | `1 − active / max_campaigns_month` |
| `brand_pref` | — |

### 6.3 Weights — learned from labels, hand weights only as the cold start

**`scoring-v1` (hand weights).** These are in `reference/config/scoring-v1.yaml`; each objective sums to 1.

| Brand side | AWARENESS | LAUNCH | SALES | CONTENT |
|---|---|---|---|---|
| content_fit | 0.30 | 0.35 | 0.30 | 0.45 |
| category_fit | 0.10 | 0.10 | 0.10 | 0.10 |
| reach_fit | 0.25 | 0.15 | 0.05 | 0.00 |
| engagement | 0.10 | 0.12 | 0.15 | 0.05 |
| cluster_engagement | 0.05 | 0.08 | 0.10 | 0.05 |
| authenticity | 0.05 | 0.05 | 0.10 | 0.10 |
| budget_fit | 0.15 | 0.15 | 0.20 | 0.25 |

Creator side: category_pref 0.30 · pay_fit 0.30 · deal_model_fit 0.15 · rules_fit 0.05 · values_fit 0.05 · workload_fit 0.10 · brand_pref 0.05.

**`scoring-v2` (learned).** How the weights are learned:
1. **Training data:** the TRAIN split, the AI labels `pairs-v4-ai-train` (one rating per pair by Claude Code, rubric `pair-rubric-v1`; §12). Test labels are never used for training. Targets: y_b = 1[brand_rating ≥ 2] and y_c = 1[creator_rating ≥ 2].
2. **Model:** non-negative logistic regression with L2 and `missing_<feature>` indicators. If there are fewer than about 150 labels per objective, fit one model with objective interactions for reach and budget only.
3. **Weights:** w_i = β_i / Σβ, so Sb stays a weighted sum, the contributions still add up and E02 is unchanged.
4. **Tuning:** on VALIDATION (`pairs-v4-ai-val`) only. Validation therefore measures agreement with the AI rater; the human test labels are the only check against people.
5. **Adoption:** only if NDCG@5 beats `scoring-v1` with a bootstrap CI above 0. The new weights are registered in `model_versions` (task `match_ranker`, candidate → active after approval), and the config is written to `scoring-v2.yaml`.

**What is learned and what is fixed.** The R5 rule itself is never learned. Only how much `budget_fit` matters is.

### 6.4 Missing signals

The weights are never re-scaled. A missing feature takes a neutral prior (0.5, or the pool median for reach and engagement) with confidence 0. Each side then gets an evidence coverage = Σ weight × confidence. Coverage is shown next to the score and used as the tie-breaker.

### 6.5 Engagement per content cluster

Each cluster gets engagement figures, computed in `ContentClusterService.rebuild` from its member posts (`creator_content_items.view_count`, `like_count`, `comment_count`, `share_count`).

- **Per post, per platform:**
  - views available: ER = (likes + comments + shares) / views;
  - Instagram without views: ER = (likes + comments) / followers at the snapshot.
- **Stored** in `creator_content_clusters.engagement`: `posts_with_counts`, `median_views`, `median_er`, `creator_median_er`, `lift`, `per_platform` and `computed_at`.
- **Medians only.** Null when fewer than 3 posts have counts.

### 6.6 Combine and gate

Sr = harmonic mean of Sb and Sc. The gate is 0.5 (*hypothesis*):
- **Opportunities:** a pair below the gate is **demoted** into "Worth a look".
- **Discover:** it gets the badge **"unlikely to accept"**.

---

## 7. Creator vectors first, then clusters and predictions

1. **Stage S2 (every eligible or review pair).** `profile_sim` is the cosine from `creator_representations` (current, passage, encoder pinned at `fd1525a9`). While the content models are candidates, this is the only content signal.
2. **Stage S3 (the same pairs; top-K = 200 is *Later*).** When all models are active, three things are added:
   - **`creator_content_clusters`:** the cosine of each cluster centroid with the campaign vector, giving the best area, its share, its engagement and its exemplar posts;
   - **the summary in `content_analysis['output01']`** (built from `content_item_predictions`): category shares, language shares (R4) and sponsored share (authenticity);
   - **`content_item_predictions` + `creator_content_items`:** read directly **only** to show example posts and the post counts behind a share.

   Otherwise E02 shows "content evidence not used yet".

---

## 8. What is stored (no new tables)

**`match_scores` (exists; no column change).**
- `brand_side_score`, `creator_side_score`, `reciprocal_score`, `semantic_score`, `eligibility_status`, `final_rank`, `direction`, `feature_version` (`feat-v2`), `model_version` (`scoring-v1` or the learned id), `representation_version` and `scoring_profile` (objective).
- `components` JSONB follows this contract:

```json
{
  "versions": {"rule": "eligibility-v4", "rule_config_sha256": "…", "budget": "budget_stretch_v2",
               "followers": "follower_floor_v1", "scoring_config_sha256": "…", "taxonomy": "1.1-draft",
               "encoder": "intfloat/multilingual-e5-small@fd1525a9", "campaign_representation_version": "…",
               "content_model_ids": [], "run_id": "uuid4 shared by every row of this generate/refresh"},
  "brand":   [{"name": "content_fit", "raw": 0.86, "value": 0.73, "weight": 0.35, "contribution": 0.2555,
               "confidence": 1, "evidence_ids": ["…"]}],
  "creator": [{"name": "pay_fit", "raw": 25000, "value": 0.88, "weight": 0.30, "contribution": 0.264, "confidence": 1}],
  "coverage": {"brand": 0.85, "creator": 1.0},
  "gate": {"threshold": 0.5, "state": "PASS"},
  "price": {"band": "ABOVE_BUDGET", "ask": 25000, "budget": 20000, "limit": 41000, "overrun_inr": 5000,
            "overrun_pct": 25.0, "strict": false},
  "rules": {"PASS": ["GEOGRAPHY", "PLATFORM"], "REVIEW": ["BUDGET"], "SKIPPED": ["FOLLOWERS"]},
  "content": {"used": false, "reason": "models not active"}
}
```

- **Refresh policy.** `generate` (or `refresh`) **replaces** that campaign's (or creator's) rows for the direction inside one transaction: delete, then insert. `final_rank` is set over the full set.
- **Staleness.** A set is flagged stale ("refresh available") when any of the following is newer than its `computed_at`: the requirements, the creator's profile, preferences or rates, the representations, or the config hash.
- **History** of earlier rankings is not kept for the demo (see Appendix B.1). Evaluation runs are kept in `experiment_runs`.

**Other tables:**
- **`match_evidence` (exists, + `source_table`, `source_id`):** one row per shown fact. The kinds are SEMANTIC, CLUSTER, PRICE, REACH, ENGAGEMENT, PREFERENCE, COMPETITOR, EXCLUSIVITY, RULE_PASS, RULE_REVIEW, MISSING and WARNING.
- **`eligibility_exclusions` (exists, + `outcome`):** FAIL and REVIEW rows for the current set, with `detail` holding the threshold snapshot (≤ 240 characters). Rows from before 0018 have `outcome` NULL, are treated as legacy and are ignored by E03.

---

## 9. Migration — one revision, `0018_matching_inputs`

The migration is tested and ready as a patch (`BrandBridge_0018_matching_inputs.zip`, Phase 1). It follows `0017_rag_documents` (RAG) and needs no new tables.

| Table | Change | Why |
|---|---|---|
| `brand_profiles` | `ml_split VARCHAR(16)`, `ml_split_assigned_at TIMESTAMPTZ`; `ck_brand_ml_split`, `ck_brand_ml_split_assigned`, partial index `ix_brand_ml_split` (same shape as the creator split of 0016) | brand-level evaluation split |
| `brand_profiles` | `ck_brand_vertical` now accepts the 12 legacy verticals **and** the 14 taxonomy category ids | new writes store taxonomy ids (§11) |
| `campaign_requirements` | `collaboration_model VARCHAR(16)` (PAID / AFFILIATE / BARTER / GIFTING; no BARTER_PLUS_FEE); `deliverables JSONB NOT NULL DEFAULT '[]'` (`[{"content_type": "INSTAGRAM_REEL", "count": 1}]`, CHECK array); `strict_budget BOOLEAN NOT NULL DEFAULT false` | R10; R5 package price and R3 partial; strict mode |
| `eligibility_exclusions` | `outcome VARCHAR(8)` (FAIL / REVIEW, NULL = before 0018) + `ix_excl_campaign_outcome` | E03, B11 counts |
| `match_evidence` | `source_table VARCHAR(48)`, `source_id UUID` | traceability |
| `creator_content_clusters` | `engagement JSONB` | engagement per content area |
| `pair_labels` | `ml_split VARCHAR(16)` (train / validation / test; `ck_pair_label_ml_split`; partial index `ix_pair_label_ml_split (ml_split, label_source)`) | the split of each label; existing labels → `test` (`scripts/pair_label_splits.py`) |

**Downgrade** is refused while any of these columns holds data, or while a brand vertical uses a taxonomy id. In that case, export or clear the data first.

**Supabase** uses the guarded `docs/matching/sql/0018_upgrade.sql`, `0018_verify.sql` (12 checks) and `0018_rollback.sql`. These were tested on PostgreSQL 16 with existing rows: the schema produced is identical to Alembic's.

There is no data migration for the taxonomy (§11).

---

### 9.1 Deal models: no `BARTER_PLUS_FEE`, no unknown deal type (data step, no schema change)

Supported deal models are exactly `CollaborationType`: **PAID, AFFILIATE, BARTER, GIFTING**. `BARTER_PLUS_FEE` ("product + a fee") came from the synthetic commercial-data generator, which added it at random by creator size: SMALL 55 %, MEDIUM 60 %, LARGE 30 %. It is removed everywhere by `deal-model-remap-v1` (`scripts/deal_models.py`, rules in `app/ml/deal_models.py`), using data that Supabase holds.

**Creators** whose `preferred_models` contain it keep `PAID`, which covers the fee, and get one model from their own posts. First match wins:

| Model | Evidence |
|---|---|
| AFFILIATE | ≥ 3 posts **and** ≥ 2 % of posts with a discount / promo code or an affiliate link |
| GIFTING | ≥ 2 gifted / PR-package posts, **or** reach < 10,000 with no sponsored post |
| BARTER | everyone else (product for agreed content) |

**Campaigns:** `campaign_requirements.collaboration_model` (0018) is filled where it is NULL, so that no campaign is left with an unknown deal type. A brand's own D08 choice is never changed.

| What is known | Result |
|---|---|
| a supported type in the campaign pipeline outputs (`reference/campaign_deal_sources.json`, 450 seeded campaigns) | kept |
| `BARTER_PLUS_FEE` there (79 campaigns) | AFFILIATE (commission, promo code, or a code / per-sale / tracked-link brief), else GIFTING (gifting brief), else BARTER. On the seed data: 58 BARTER, 21 AFFILIATE |
| nothing (Supabase has no deal type) | **synthetic**, from the brief and budget: AFFILIATE (commission / per-sale / tracked links), else GIFTING (gifting words), else BARTER (barter / no-fee words); with no budget and no rate a **seeded synthetic draw**: GIFTING 35 %, BARTER 65 %; else PAID (a budget or rate is stated). `--no-paid-for-unknown` → BARTER instead of PAID |

On the 371 seeded campaigns with a known supported type, the brief-only inference agrees 85 %. `analyze` reports:
- the same agreement on the live data;
- per-model counts, cross-tabs and threshold sensitivity.

`apply` needs a typed confirmation and writes a manifest; `revert` undoes it exactly. The API rejects `BARTER_PLUS_FEE` with a 422 (Phase 4).

## 10. API (Build Manual §6.4 names)

| Method · path | Who | Status |
|---|---|---|
| POST `/campaigns/{id}/recommendations/generate` | brand owner | New: runs S0–S6, returns pipeline counts + first page |
| GET `/campaigns/{id}/recommendations?status=eligible\|review\|all&limit&offset` | brand owner | New: E01, totals from the full set |
| GET `/campaigns/{id}/exclusions` | brand owner | New: E03, per-rule FAIL / REVIEW counts, recovery suggestion, page |
| GET `/matches/{campaign_id}/{creator_id}` | brand owner or that creator | New: E02 / B12, role-shaped; components, evidence, rules, content or `not_used_yet`, neighbours (rank ± 1) |
| POST `/campaigns/{id}/shortlist/check` | brand owner | New: total vs `campaigns.budget_max` |
| GET `/creators/me/opportunities` | creator | **Changed**: from the engine; sections + `not_shown` counts |
| POST `/creators/me/opportunities/refresh` | creator | New |
| GET `/brands/{brand_id}/public` | signed in | New: B16 |
| GET `/taxonomy` | signed in | Exists (0015); serves the shared file |
| GET `/search` | signed in | Changed: keyword fallback per entity; frontend shows `reason` |

The flags `MATCHING_V2_ENABLED` and `VITE_MATCHING_V2_ENABLED` are off by default.

---

## 11. Taxonomy — one reference for creators, campaigns and brands

**The reference** is `brandbridge_taxonomy.json` (1.1-draft): 14 selectable categories + `unclear`, 74 subcategories, 90 subject tags, 16 editorial formats and 7 intents. This is the same file the content models use.

**Writes.** New writes store **taxonomy ids**:
- creator categories (B04 picker);
- campaign `category`, `preferred_categories` and `creator_categories` (D08 picker; finer targeting can use subcategory ids such as `food_and_cooking__recipes`);
- `brand_profiles.vertical` (D03).

All pickers read `GET /taxonomy`.

**What the repository has today:**
- **Creators and campaigns** use the 12 app categories: food, fitness, health, beauty, fashion, travel, parenting, tech, finance, gaming, education and lifestyle. The content models map taxonomy → app categories in `app/ml/content/output01_crosswalk.json`. Matching goes the other way (legacy → taxonomy) through the crosswalk below, so both keep working.
- **Brand vertical.** The 0013 check allowed only its 12 legacy values; 0018 widens it to the taxonomy ids as well.

**Reads.** Existing legacy strings are **normalised on read** through `taxonomy_legacy_crosswalk.json`, which is generated from the file's own `rules.source_categories`. For example:
- `fitness`, `health`, `yoga`, `nutrition` → `health_and_wellness`;
- `kids`, `parenting` → `kids_and_parenting`;
- `gaming` → `other` / `other__gaming`;
- `auto` → `other` / `other__auto_and_vehicles`;
- `entertainment` → `film_and_tv`, **flagged for team confirmation**.

Because of this there is no lossy data migration. An optional backfill script (`--dry-run`, CSV of old → new) can convert stored values later.

**Validators** accept taxonomy ids for new writes, and legacy strings only on read. The **brief reader** maps words to ids using the term names, subcategory names and the subject-tag regexes in the same file.

**Matching** compares ids only: R6, `category_fit`, `category_pref`, and R12 scope (the text is shown as a fallback).

---

## 12. Evaluation and splits

**The split is the data freeze split, carried into Supabase.** The Docker freeze images v1 and v2 made one train / validation / test split, `splits/splits_v1.json`. Only that **file** is used; the freeze image is not a working database. `scripts/brand_splits.py` writes it to Supabase (and first to a local copy of Supabase):

| | train | validation | test | Where it goes |
|---|---|---|---|---|
| Brands | 231 | 51 | 44 | `brand_profiles.ml_split` (0018) |
| Campaigns | 397 | 87 | 164 | follow their brand; every campaign is checked against the file |
| v2 creators (1,648) | ≈ 1,154 | ≈ 247 | ≈ 247, incl. all 173 held-out | `creator_profiles.ml_split` (0016 column, **revised** to 70 / 15 / 15; pool stratified by size band, deterministic) |
| Users added after v2 | | | | NULL |

**Leakage guards.** Any one blocks the whole write:
- the file's SHA-256 is not `6a159db8…44e8`;
- an id is in two splits;
- a campaign's brand in Supabase disagrees with the file;
- a held-out creator already has a `train` / `validation` creator split.

Brands created after the freeze stay NULL. The brand split is frozen once written, and a downgrade is refused while it exists.

**Pair split** = the split of the campaign's brand. Held-out creators appear only in test pairs.

**Creator split.** The earlier 0016 creator split is replaced by the v2-aligned one above. `assign` writes a manifest of every changed creator, and `restore-creators` brings the earlier values back. The pair split stays the brand split: held-out creators appear only in test pairs, and pool creators may appear in pairs of any split, as in v2. The creator split is used for creator-level model work and creator-direction metrics.

**Labels per split.** The split of every label is stored in **`pair_labels.ml_split`** (0018) and always equals its campaign's brand split.

| Split | Labels | Rated by | Use |
|---|---|---|---|
| **test** (164 campaigns) | the existing labels: `pairs-v1-human` (averaged per pair across raters), `pairs-v2-human-adj`; plus `pairs-v2-rubric` | people in Data Studio (rubric engine for the 507) | **Final metrics, run once.** All 1,781 existing labels sit on test campaigns and are marked `ml_split = 'test'` by `scripts/pair_label_splits.py`. |
| **train** (397) | `pairs-v4-ai-train` | **Claude Code** (AI), rubric `pair-rubric-v1` | learning the weights (§6.3) |
| **validation** (87) | `pairs-v4-ai-val` | Claude Code (AI), the same way | tuning and adoption decisions |

**Marking the existing labels.** `pair_label_splits analyze | apply --apply | show | reset` sets `ml_split` from the brand split, writing only NULL values. An existing label outside test, a label with no brand split, or a label already marked differently blocks the whole write.

**How the train and validation labels are made** (protocol `ai-label-v1`, `AI_LABELLING.md`):
1. **Sample.** `scripts/label_pairs_rubric.py plan --quota fit=2,near_rate=1,far=1` picks 4 creators per campaign (2 fit, 1 near-rate, 1 far): half plausible, like the test set. That is about 1,770 pairs for the train and validation campaigns that have requirements. The rubric v2 ratings only choose the pairs.
2. **Build the cards.** `scripts/pair_cards.py build` writes them in the exact card format of pair set v2/v3 (`pair_set` `v4-train` / `v4-val`), with the Phase 1a deal types. It adds a seeded 10 % of repeats.
3. **Rate (Claude Code).** Batches of 25 via `next-batch` → rate → `record`. The rating is blind: card fields only, no rubric v2 rating, no eligibility hint, no other rating, no human label. Each rating has a one-line reason and an `unsure` flag.
4. **Check and freeze.** `agreement` reports self-agreement on the repeats (within-1 must be ≥ 90 % or accepted by Harsh); `freeze` writes the label file with a SHA-256. An optional calibration on up to 120 test cards reports weighted kappa against the human labels; it is never stored.
5. **Load.** `scripts/pair_labels_file.py` loads the frozen files (`pairs-v4-ai-train` / `-val`, `rater_id` `claude-code:<model id>`), setting `ml_split`.

What the loader enforces:
- a label's campaign must be in its set's split, and `ml_split` is set to that split;
- held-out creators never appear in train or validation labels;
- AI or rubric ratings are never stored under a human label set, and human ratings never under an AI set;
- a file must match the SHA-256 in its manifest;
- a person confirms each write (`--apply` asks for a typed confirmation in an interactive terminal; an agent's shell is refused).

**What this means for the results.** Train and validation are AI labels and test is human, all on the same rubric. Validation numbers measure agreement with the AI rater, and only the test numbers measure agreement with people. Reports say so next to every validation number.

**Harness.** `scripts/evaluate_matching.py` runs the same `PairEngine` and logs to `experiment_runs` (with `split_strategy` = `splits_v1` and `dataset_version` = the label-set hashes). It reports, each with a bootstrap 95 % CI:
- NDCG@5 for each side and mutual NDCG@5;
- one-sided mismatch @5;
- false-exclusion rate;
- exposure by follower band;
- coverage.

The test split is run **once**.

**Ablations.**
- E1 popularity · E2 rules + popularity · E3 profile cosine · E4 Sb (hand) · E5 Sr (hand) · E5b Sr (learned) · E5c + clusters and cluster engagement (only with active models) · E6 re-rank (*Later*, `campaign_discovery_policy`).
- Single-factor: without budget_fit; raw vs calibrated cosine; gate on vs off.

---

## 13. Decisions (defaults)

| # | Decision | Default |
|---|---|---|
| 1 | Budget | `budget_stretch_v2` + package price, unknown, strict, shortlist total |
| 2 | Objectives | LAUNCH / SALES / AWARENESS / CONTENT |
| 3 | Rules | R1–R13 as in §4; no audience rule |
| 4 | Creator gate | demote (Opportunities) / badge (Discover), 0.5 from config |
| 5 | Campaign terms | 3 columns on `campaign_requirements`; total budget = `campaigns.budget_max`; window = `starts_on` / `ends_on`; payment terms = `brand_profiles.default_payment_terms_days`; usage rights and approvals *Later* |
| 6 | Taxonomy | the shared 1.1-draft file; ids on write; crosswalk on read |
| 7 | Search fit | relevance only, plus a link |
| 8 | Content signals | only from active models |
| 9 | Weights | learned non-negative LR, adopted if it wins on validation |
| 10 | Encoder / index | pin `fd1525a9`; keyword fallback; dirty-flag re-index *Later* |
| 11 | Splits | the v1/v2 split from `splits_v1.json`, carried into Supabase: brands and campaigns as v2; v2 creators 70 / 15 / 15 with all held-out creators in test; later users NULL |
| 11b | Labels | test = the existing human labels; train / validation = AI labels by Claude Code (`pairs-v4-ai-*`, protocol `ai-label-v1`); every label's split in `pair_labels.ml_split` |
| 13 | Deal models | exactly PAID / AFFILIATE / BARTER / GIFTING; BARTER_PLUS_FEE remapped; every campaign has a deal type (§9.1) |
| 14 | Working database | a local copy of Supabase; the freeze image is not used |
| 12 | New tables | none (Appendix B) |

---

## Appendix A — Answers to the team's questions

**A.1 R2: verified account vs rate card.** A *rate card* is her price list (`rate_card_items`). A *verified account* is one she connected by signing in (`verified_by_oauth`) that is still syncing. For an Instagram campaign:

| Rate | Account | R2 |
|---|---|---|
| yes | verified | PASS |
| yes | typed handle only | REVIEW: numbers unverified |
| no | verified | REVIEW: price unknown |
| no | none | FAIL: not on the platform |

**A.2 R3: content type.** For 1 Reel + 2 Stories:
- an active Reel and Story rate → PASS;
- Reel only → REVIEW;
- YouTube only → FAIL.

**A.3 Budget and the trained model.** The R5 rule stays the fixed formula. The *importance* of `budget_fit` in the score is learned (§6.3).

**A.4 R9: competitor policy.**
- **Setup.** The brand lists competitors (`competitor_registry`: brand, aliases, handles). For each one, a `campaign_competitor_policies` row sets:
  - `association_type`: PAID_ONLY (default) or ANY_MENTION;
  - `lookback_days`: default 180;
  - `action`: EXCLUDE or REVIEW.
- **The check.** The engine reads her posts inside the window, counted back from the campaign's confirmation date. A post matches when `brand_entity`, a caption @handle or an alias matches; for PAID_ONLY it must also be SPONSORED.
- **The outcome.** FAIL only when the action is EXCLUDE and the match is a **verified** paid post (a platform paid-partnership tag, or detection confidence ≥ 0.8). Everything else that matches is REVIEW.

Example, with Aurum listing Sattva as PAID_ONLY, 180 days, EXCLUDE:

| Creator | Her post | Result |
|---|---|---|
| Priya | paid Sattva reel 67 days ago | FAIL |
| Meera | organic mention | PASS |
| Arjun | sponsored post 200 days ago | PASS (outside the window) |
| Kabir | paid post, confidence 0.4 | REVIEW |

**A.5 R12: exclusivity clash.** Priya signed Sattva with `exclusivity_days` = 30 and scope "millet snacks". The deal ended 10 Mar, so she is locked until 9 Apr. Aurum's millet campaign runs 1–15 Apr:
- the Sattva deal is signed → FAIL;
- Aurum starts on 12 Apr or later → PASS;
- the Sattva deal is still a proposal → REVIEW.

**A.6 R6 vs R11 vs R12.** These are different rules; see §4.

**A.7 Audience.** It is removed from the design: no rule, no feature, no screen. The column `creator_profiles.audience_summary` **stays** in the database because the gender work (0012) stores `gender_source` provenance there. Dropping it would be an unrelated schema change. If the team still wants it gone, do that as a separate migration after the demo.

**A.8 Engagement per cluster.** It is added (§6.5): views, likes, comments and shares of each cluster's posts, stored on the cluster.

**A.9 Campaign taxonomy from the creator reference.** Yes, the same file (§11).

**A.10 Brand split.** It is the data freeze split, the same as freeze images v1 and v2 (§12). Train and validation get rubric-v2 labels; the human labels stay the test labels.

**A.11 Creator vectors, then clusters and predictions.** Yes (§7).

**A.12 Old budget formula.** It is kept unchanged (§5).

---

## Appendix B — Do we really need the tables proposed in v1/v2?

v1/v2 proposed **2 new tables** (`match_runs`, `campaign_terms`) and **extensions to 3–4 existing tables** (`match_scores`, `match_evidence`, `eligibility_exclusions`, later `creator_content_clusters`). Each is checked below against what the Build Manual's tables (migration 0007) already store.

**B.1 `match_runs` (new table): not needed → dropped.**
- *What it was for:*
  - one row per generate or refresh, holding every version;
  - full-set counts for paging and E03;
  - a "current" pointer;
  - history of earlier rankings.
- *What already covers it:*
  - **Versions:** `match_scores` already has `feature_version`, `model_version`, `representation_version`, `scoring_profile` and `computed_at`. The remaining versions (rule, config hashes, budget and follower policies, encoder, taxonomy, content models) fit in `components.versions`, together with a `run_id` (a uuid shared by the rows of one generate).
  - **Counts:** `COUNT(*)` over this campaign's `match_scores` and `eligibility_exclusions` rows by status or outcome, all indexed.
  - **"Current":** the set is replaced in one transaction, so whatever is stored *is* current.
  - **Evaluation runs:** `experiment_runs` already has `run_name`, `variant`, `dataset_version`, `split_strategy` and `metrics`.
- *What we give up:* the history of earlier product rankings ("why was she first last week"). This is not needed for the demo. Add the table later if the product needs that audit trail; the components already carry `run_id`, so the change would be small.

**B.2 `campaign_terms` (new table): not needed → 3 columns on `campaign_requirements`.**
- *What it was for:* collaboration model, deliverables with counts, total budget, creators wanted, strict budget, payment terms, usage rights, whitelisting, approval rounds, posting window, field sources and confirmation.
- *What already covers it:*

| Term | Where it lives |
|---|---|
| total budget | `campaigns.budget_max` / `budget_min` |
| posting window | `campaigns.starts_on` / `ends_on` |
| payment terms | `brand_profiles.default_payment_terms_days` |
| exclusivity | `campaign_requirements.exclusivity_days` / `exclusivity_scope` |
| formats | `campaign_requirements.content_types` |
| extraction confidence and human confirmation | `campaign_requirements.extraction_confidence`, `confirmed_by_user_id`, `confirmed_at`, already set on D08 |

- *What is truly missing for a rule:*
  - `collaboration_model` (R10);
  - deliverable **counts** (R5 package price, R3 partial);
  - `strict_budget`.

  These become **3 columns on `campaign_requirements`**, confirmed on D08 by the same flow.
- *Deferred (display-only on B12):* usage rights, whitelisting and approval rounds. They can be added later as columns in the same place.

**B.3 `match_scores` extensions: not needed.** The price block, gate, coverage and all versions go into the existing `components` JSONB (§8), and every displayed score already has a column. The unique key (campaign, creator, direction, model, feature) still fits.

**B.4 `match_evidence` + `source_table`, `source_id`: needed (2 nullable columns).**
- *Why:* the problem statement's X4 requires every explained number to be traceable to a stored row (a snapshot, rate card item, post, collaboration or competitor policy). The existing `provenance` column says *what kind* of source; these two columns say *which row*.
- *Alternative:* encode `table:id` into `value_text`. That would work but is fragile, so it is not recommended.

**B.5 `eligibility_exclusions` + `outcome`: needed (1 nullable column).**
- *Why:* the online flow stores both FAIL and REVIEW rows, and E03 and B11 must count them separately. Today the difference is only implied by `confidence`, and some REVIEW confidences (0.6, 0.8) can't be told apart from a FAIL convention.
- *Alternative:* store only FAIL rows and put REVIEW flags in `match_scores.components`. That would work, but E03 "who was flagged and why" would then need two sources. One column is simpler.

**B.6 `creator_content_clusters.engagement`: needed (1 nullable column).**
- *Why:* engagement per content area is computed once when clusters are built. Otherwise every Discover run would re-join about 155k posts with their predictions.
- *Alternative:* compute it during scoring and store it only in `match_evidence`. That is slower, and it is recomputed per campaign.

**B.7 `brand_profiles.ml_split` + `ml_split_assigned_at`: needed (team decision).** They mirror `0016_creator_ml_split`.

**B.9 `pair_labels.ml_split`: needed (team decision, revision 5; 1 nullable column).**
- *Why:* every label carries its split, so train / validation / test labels are selected directly and the leakage checks compare it with the brand split. The existing labels are marked `test`; AI train / validation labels get it from the loader.
- *Alternative:* derive it at query time through campaign → brand. That works too; storing it was the team's choice, and it keeps a check that each label is used in the split it was made for.

**B.8 `ck_brand_vertical` widened: needed.** The 0013 check allows only the 12 legacy verticals, so storing a taxonomy id would fail. The check now accepts both.

**Result:**
- **0 new tables.**
- **10 new columns** across 6 tables and one widened check, in **one** additive migration, `0018_matching_inputs`.
- **No taxonomy data migration.**

---

## Appendix C — Every existing table and its role in matching

The tables are grouped as in Build Manual Figure 3, plus the tables added since (45 tables at head 0016).

| Group | Table | Role in matching v3 | Change |
|---|---|---|---|
| Identity | `users`, `user_roles` | owner checks | — |
| Identity | `creator_profiles` | S0 candidates; categories (taxonomy via crosswalk); location (R1); languages (R4); `content_analysis['output01']` summary (S3); `audience_summary` **not used** | — |
| Creator evidence | `creator_preferences` | R6, R10, R11, R13; creator-side features | — |
| Creator evidence | `rate_card_items`, `rate_card_bundles` | R2, R3, R5 package price | — |
| Creator evidence | `creator_availability` | R7 | — |
| Creator evidence | `social_accounts` | R2 verified account | — |
| Creator evidence | `social_connections` | — (connection flow only) | — |
| Creator evidence | `social_metric_snapshots` | R8 followers; reach and engagement features | — |
| Creator evidence | `creator_content_items` | R9 (`brand_entity`, `organic_or_sponsored`); cluster engagement counts; example posts | — |
| Creator evidence | `creator_representations` | S2 profile similarity | — |
| Brand & campaign | `brand_profiles` | brand vertical (taxonomy); B16; `ml_split` | **+ml_split, ml_split_assigned_at; vertical check widened (0018)** |
| Brand & campaign | `brand_products` | product text for values_fit / explanations; product category for R6 | — |
| Brand & campaign | `campaigns` | S0; objective; `budget_max` (shortlist); `starts_on` / `ends_on` (R7, R12) | — |
| Brand & campaign | `campaign_requirements` | all requirement rules; confirmed on D08 | **+collaboration_model, deliverables, strict_budget (0018)** |
| Brand & campaign | `campaign_discovery_policy` | *Later*: E6 re-rank (`enable_fairness_rerank`, `diversity_lambda`) | — |
| Brand & campaign | `competitor_registry`, `campaign_competitor_policies` | R9 | — |
| Brand & campaign | `brand_representations`, `campaign_representations` | S2 (campaign vector); search | — |
| Knowledge | `documents`, `document_chunks` | not used by matching (RAG v1, `0017_rag_documents`: brand-owned product sheets and guidelines, keyword + E5 search) | — |
| Content intelligence | `content_item_predictions` | via summary and clusters; example posts | — |
| Content intelligence | `content_item_embeddings`, `content_item_human_labels` | not read directly (already inside clusters and summary) | — |
| Intelligence | `creator_content_clusters` | S3 best cluster, share, engagement | **+engagement (0018)** |
| Intelligence | `match_scores` | S6 persisted scores (components contract §8) | — |
| Intelligence | `match_evidence` | S6 evidence | **+source_table, source_id (0018)** |
| Intelligence | `eligibility_exclusions` | S1 FAIL / REVIEW rows | **+outcome (0018)** |
| Intelligence | `model_versions` | content-model activation gate; learned weights (task `match_ranker`) | — |
| Collaboration | `proposals` | R12 (in negotiation); `match_score_id` link | — |
| Collaboration | `collaborations` | R12 (signed), R13 workload | — |
| Collaboration | `proposal_versions`, `agreements`, `messages` | — | — |
| Research | `pair_labels` | test metrics (human labels, `ml_split = 'test'`); weight training and tuning (AI labels `pairs-v4-ai-train` / `-val`, loaded by `pair_labels_file.py`) | **+ml_split (0018)**; new label sets |
| Research | `experiment_runs` | evaluation runs | — |
| Research | `collaboration_outcomes` | — (collected, never trained on: Build Manual §5.11) | — |
| Audit | `ai_execution_logs`, `integration_sync_logs` | optional LLM pre-fill logging; metric freshness | — |
| Wall | `wall_posts`, `wall_comments`, `wall_reactions`, `wall_follows` | **never** in ranking | — |
