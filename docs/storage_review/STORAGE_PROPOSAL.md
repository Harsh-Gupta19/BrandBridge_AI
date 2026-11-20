# Content-understanding storage proposal

Status: **proposal only, nothing implemented.** Prepared 21 November 2026 on
`feature/mohit-work-2026-11-12` (HEAD `67cd242` plus uncommitted 0019 work), compared with
`origin/main` (`2ac7739`). The local `main` branch is 82 commits behind `origin/main` and was
not used.

## Summary

1. The branch adds 10 tables (897 MB locally). Seven are needed, but the data inside them is
   badly shaped: 252 MB is JSON repeating typed columns and 260 MB is research-only vectors.
2. `ml_model_versions` duplicates main's unused `model_versions`; `creator_content_analysis` is
   never written by the app; creator summaries exist in three places.
3. Every prediction row repeats a 116–172-byte model-version string, and two unique indexes on
   it cost 35 MB and 28 MB.
4. None of the outputs reach main's matching: it reads self-declared `creator_profiles.categories`
   and `languages`, and adapter-written `brand_entity`.
5. Main has no single category list: at least six different lists exist (frontend catalog,
   brief reader, keyword counter, brand verticals, campaign data, profile data). None matches
   the final taxonomy, and the taxonomy itself is spelled three ways inside this branch.
6. Proposal: one taxonomy reference table seeded from one JSON file; reuse and extend main's
   `model_versions`; three slimmed, typed prediction tables keyed by a short FK; one creator
   snapshot table with typed evidence columns; two views for matching; the job queue.
7. Research data (embeddings, review queue, raw payloads, Output04 runs) moves to a local
   `research` schema or Parquet files and never goes to Supabase.
8. Main's category columns are migrated to taxonomy ids using the taxonomy's own
   `source_categories` mapping; this needs team agreement.
9. Estimated product cost: about 2 KB per post per caption version and 3 KB per creator
   snapshot. Local research shrinks from 897 MB to about 330 MB of tables plus about 260 MB
   of files.
10. Eight migrations (0020–0027) are proposed; three rewrite immutable history and need a backup.

---

## Step 1 — Main's schema

### 1.1 What exists only on the branch

`git diff --stat origin/main...HEAD`: 637 files, +121,567 / −13 lines. By area: experiments
(260 files), `backend/app/ml` (100), docs/ml (74), backend tests (56), notebooks (20),
`backend/app/services` (12), tools (14), scripts (~45), frontend (6),
`backend/app/{models,repositories,schemas,core}` (20).

| Kind | Only on the branch |
|---|---|
| Migrations | `0014_output01_storage`, `0015_output01_input_revisions`, `0016_output02_03_predictions`, `0017_creator_output_aggregates`, `0018_merge_search_and_content`, `annotation_training/0001_annotation_training` (separate tree for the 5436 annotation DB); uncommitted `0019_content_access_hardening` |
| Models | `models/output01_storage.py` (6 tables), `models/output02_03_storage.py` (2), `models/content_analysis.py` (2); `models/__init__.py` changed |
| Main files changed | 3 social adapters (post-sync hook), `api/v1/endpoints/creators.py` (new `GET /creators/{id}/content-analysis`), `services/search.py`, `services/opportunity.py`, `repositories/search_repo.py`, `ai/embeddings/search_encoder.py` (lazy numpy imports only, no logic change), frontend content page |

### 1.2 Remote database

No Supabase connection is configured: the root `.env` has no `SUPABASE_DATABASE_URL`, and its
`DATABASE_URL` points to `localhost:5432` where nothing runs. **No remote query was run.**
Everything below comes from main's models and migrations. Row volumes come from frozen v2
(`localhost:5435`), which is at main's head (`0014_search_representations`) and has the same
43 tables; they are a proxy, not Supabase counts. The only known Supabase counts are from
`docs/search/SUPABASE_HANDOVER.md`: 1,380 creator, 326 brand and 216 campaign
representations.

### 1.3 Main's 42 tables

Readers and writers were traced in `origin/main` code (`backend/app`, `scripts`). "Unused" means
no service, route or script reads or writes it; a repository that nothing calls counts as
unused.

| Table | Purpose | Grain | Key columns | Writes | Reads | Rows (v2) | Status |
|---|---|---|---|---|---|---:|---|
| users | Login accounts | user | id, email, hashed_password, is_active | auth_service, user_repository, synthetic | auth, all routes | 1,934 | used |
| user_roles | Creator/brand/admin membership | user × role | user_id, role | user_repository | auth deps | 1,974 | used |
| creator_profiles | Creator profile, setup state, self-declared categories/languages | creator | user_id, categories, languages, content_topics, content_formats, content_analysis (JSON), field_sources | creator service, adapters | creator routes, search_repo, eligibility, opportunity | 1,648 | used |
| creator_preferences | Commercial preferences (accepted/excluded *product* categories, brands, min rate, pause) | creator | accepted_categories, excluded_categories, excluded_brand_ids | creator service | eligibility R6, opportunity | 1,648 | used |
| creator_availability | Blocked/available date ranges | creator × range | start_date, end_date, status | creator service | eligibility R7 | 48,739 | used |
| rate_card_items | Price per platform × content type | creator × item | platform, content_type, rate_amount, active | creator service | eligibility R2/R3/R5 | 6,820 | used |
| rate_card_bundles | Bundled prices | creator × bundle | items, price_inr | creator service | creator routes | 2,656 | used |
| social_accounts | Connected creator or brand account | account | profile_id, profile_kind, platform, external_account_id | adapters, social_connection | creator/brand routes, eligibility R8 | 3,266 | used |
| social_connections | OAuth/connection progress | connection attempt | oauth_state, stage, payload | social_connection, oauth | social_connect routes | 0 | used |
| social_metric_snapshots | Followers/engagement over time | account × capture | followers, engagement_rate | adapters | eligibility R8, creator/brand routes | 12,680 | used |
| creator_content_items | Posts/videos read from platforms | post | caption, published_at, organic_or_sponsored, brand_entity, typed counts, metrics_json, data_provenance | adapters only | search_repo, eligibility R9, content_analysis | 155,607 | used |
| integration_sync_logs | Provider call log | API request | platform, status, latency_ms | adapters | none | 0 | write-only |
| brand_profiles | Brand profile, vertical, setup | brand | vertical (12-value check), industry, is_discoverable | brand service | brand routes, search, campaigns | 326 | used |
| brand_products | Products a brand sells | product | category (free text), price_inr | brand service | campaigns, brief_reader, search | 1,331 | used |
| campaigns | Campaign brief and lifecycle | campaign | creator_categories, content_formats, budget, status | campaign service | campaigns, search, opportunity, eligibility | 648 | used |
| campaign_requirements | Confirmed structured requirements | campaign | category, preferred_categories, languages, platforms, min_followers | campaign service, brief_reader | eligibility R1–R5, search | 597 | used |
| campaign_discovery_policy | Discovery/fairness knobs | campaign | mode, novelty_weight | campaign service | campaign service | 0 | used, no data |
| campaign_competitor_policies | Competitor exclusion rules | campaign × competitor | lookback_days, action | campaign service | eligibility R9 | 0 | used, no data |
| competitor_registry | Known competitor brands | competitor | brand, aliases, handles | none in app | brief_reader, eligibility R9 | 0 | read-only |
| eligibility_exclusions | Why a creator failed a campaign rule | campaign × creator × rule | rule_code, rule_version, detail | eligibility (match_repo) | eligibility, run_eligibility | 0 | used |
| creator_representations | Creator search vectors | creator × role (current) | overall_embedding vector(384), source_hash, encoder_revision, topic/style/value_metadata | search index (search_repo) | search, opportunity | 0 (Supabase 1,380) | used; metadata JSON always `{}` |
| brand_representations | Brand search vectors | brand × role | embedding, source_hash | search index | search, opportunity | 0 (Supabase 326) | used |
| campaign_representations | Campaign search vectors | campaign × role | embedding, source_hash | search index | search, opportunity | 0 (Supabase 216) | used |
| creator_content_clusters | Topic clusters of a creator's content | representation × cluster | label, share, embedding, item_count | none (repo never called) | none | 0 | **unused** |
| match_scores | Persisted pair scores | campaign × creator × direction × model × feature | reciprocal_score, model_version (text) | none | campaign_repo (counts only) | 0 | **unused** |
| match_evidence | Evidence for a match score | match_score × item | kind, value_text | none | none | 0 | **unused** |
| model_versions | Registry of matching models | model | model_version (unique text), algorithm, metrics, artifact_path, is_active | none | none | 0 | **unused** |
| pair_labels | Human pair relevance labels | campaign × creator × rater | brand_rating, mutually_relevant | none | ml/bbdata research loader | 0 | **unused in app** |
| experiment_runs | Experiment registry | run | dataset_version, model_version, metrics | none (research_repo never called) | none | 0 | **unused** |
| proposals | Brand-creator proposal | proposal | status, match_score_id | none (routes are placeholders) | none | 0 | **unused** |
| proposal_versions | Proposal revisions | proposal × version | amount, deliverables | none | none | 0 | **unused** |
| collaborations | Accepted collaboration | collaboration | agreed_amount, status | none (7–10-line scaffolds) | none | 0 | **unused** |
| agreements | Agreement drafts | collaboration × version | draft_text, status | none | none | 0 | **unused** |
| collaboration_outcomes | Outcome and ratings | proposal | ratings, outcome_metrics | none | none | 0 | **unused** |
| messages | Chat messages | message | body | none | none | 0 | **unused** |
| documents | Uploaded brand documents | document | owner, storage_uri, ingest_status | brand service | brand routes, documents route | 0 | used |
| document_chunks | RAG chunks | document × chunk | chunk_text, embedding | brand_repo | brand_repo | 0 | partly used |
| ai_execution_logs | LLM call log | AI call | provider, model, tokens | none (ai_log_repo never called) | none | 0 | **unused** |
| wall_posts, wall_comments, wall_reactions, wall_follows | Social wall | post / comment / reaction / follow | — | none | none | 0 | **unused (4 tables)** |

Seventeen of main's 42 tables have no working writer. The ones relevant here are
`model_versions`, `experiment_runs`, `creator_content_clusters`, `match_scores` and
`match_evidence`: main planned them for exactly the kind of work this branch does.

---

## Step 2 — The branch's data flow

### 2.1 Where the taxonomy is defined today

| File | Covers | Form |
|---|---|---|
| `experiments/output_01/taxonomies/user_taxonomy_v1_0.json` | All 7 kinds: 15 categories (14 learned + rule-only `unclear`), 74 subcategories, 90 subject tags (9 cross-cutting), 16 editorial formats, 7 intents, 4 commercial-intent classes, 5 language groups; ids, names, parents, definitions, `rules.source_categories` | **Most complete; proposed single definition** |
| `backend/app/core/output01_label_catalog.json` | Output01 heads only (category, subcategory, subject_tags, editorial_format, intent) | Copy for the runtime |
| `experiments/output_02/brandbridge_output02/config.py` | `CLASSES = ("Brand-sponsored", "Affiliate / marketplace", "Self-promotion", "Organic")` | Display names |
| `experiments/output_03/brandbridge_output03/config.py` | 5 groups as display names; ISO detail list `en, hi, hi-Latn, bn, te, ta, ml, kn, pa, ur, gu` | Display names + ISO |
| `backend/app/schemas/output02_03.py`, `models/output02_03_storage.py` | Commercial `Brand-sponsored, Affiliate-marketplace, Self-promotion, Organic`; language display names; Hinglish → `["hi","en"]` in `services/content_aggregate.py` | Display names, a third spelling |

The taxonomy's ids are snake_case (`brand_sponsored`, `affiliate_marketplace`, `english`,
`other_indian_languages_and_dialects`). Stored predictions use display names. Output02 is
spelled three ways: "Affiliate / marketplace" (config and taxonomy name),
"Affiliate-marketplace" (schema, DB check, aggregates) and `affiliate_marketplace` (taxonomy
id).

### 2.2 Function → inputs → outputs → consumer → storage

Consumers: **App** = frontend/API, **Match** = search/matching/eligibility, **Train** =
training/evaluation, **Audit** = debugging/audit only.

**Product path (post-sync, worker, API)**

| Function | Reads | Computes | Writes (how often) | Consumer | Stored in |
|---|---|---|---|---|---|
| Adapter post-sync hook (`adapters/*/social_data_adapter.py` → `output02_03_shadow.after_account_sync`, `content_pipeline.enqueue_after_sync`) | account id after a sync | whether flags allow work | one `content_processing_jobs` row per account (per sync) | — | DB |
| `content_scope.processing_policy` | `.local/output_01/phase3/exclusion_policy.json`, protected-identity JSON + SHA-256, users/social_accounts | allowed and blocked creators/posts | nothing | gate for all writers | file + DB read |
| `content_pipeline.process_next` (`scripts/content_understanding.py worker`) | jobs (lease), posts | runs 01 → 03 → 02, then snapshot refresh | jobs status/lease (per job) | — | DB |
| `output01_shadow.classify_batch` | posts (caption + stored hashtags), A+C bundle and encoder in `.local/output_01/runtime/AC`, `output01_preprocessing.json`, label catalog | 5 heads, gate, scores, review flags; E5 vector | `content_item_predictions` (1/post/revision), `content_item_embeddings` (1/post/revision), `content_item_review_queue` (sampled) | App, Audit, Output02 | DB |
| `output01_storage` (`register_model`, `persist_batch`, `append_human_label`, `effective_label`, `recompute_analysis`, `populate_review_queue`, `activate_model`) | registry, predictions, labels | idempotent inserts, current revision, effective label, creator aggregate | `ml_model_versions`, predictions, embeddings, `content_item_human_labels`, `creator_content_analysis` (**tests only**), review queue | App, Audit | DB |
| `output02_03_shadow.classify_batch` | posts, Output01 row + stored vector for the same revision, bundles in `.local/output_02/…`, `.local/output_03/…` | Output03 language/script/ISO; Output02 class, band, rule/model, sponsored candidate | `content_item_language_predictions`, `content_item_commercial_intent_predictions` (1/post/revision, each with ~1 KB `payload`) | App, Audit | DB |
| `output02_03_storage` (`register`, `persist`, `append_human`, `effective`) | as above | idempotent inserts, effective labels | the two tables, human labels | App, Audit | DB |
| `content_aggregate.refresh/materialize/read` | current predictions + human labels per creator | category/subcategory/tag/format/intent/commercial/language/script/ISO shares, coverage, support flags | `creator_output_snapshots` (1 immutable row per creator per input digest) | **App** (`GET /creators/{id}/content-analysis`, B04 model panel) | DB |
| `GET /creators/{id}/content-analysis` → `ContentAggregateService.read` | snapshots | latest snapshot for the owner | nothing | App | — |
| Frontend `CreatorModelSummary.tsx`, `ContentPage.tsx`, `creatorService.ts` | that endpoint, `creator_profiles.content_analysis` | renders shares; topic suggestions still from the old keyword counter | nothing | App | — |

**Batch, review and audit tools (local)**

| Function | Reads | Computes | Writes | Consumer | Stored in |
|---|---|---|---|---|---|
| `scripts/output01_load_dev.py` | frozen v2 (read-only), step-2 snapshot | allowlisted copy, disabled logins | shadow DB rows (once) | Train, Audit | DB |
| `scripts/output01_backfill.py`, `output02_03_backfill.py` | posts, bundles | same as shadow classify, in batches | predictions, embeddings; run reports in `.local/output02_03/runs` | Audit | DB + files |
| `scripts/output01_verify_shadow.py`, `output02_03_verify.py`, `services/output02_03_audit.py` | predictions, source labels | coverage, agreement, fingerprints | reports, review CSVs in `.local/output02_03/reports` | Audit | files |
| `scripts/output01_review.py` | review queue, predictions | review CSV export; corrections import | human labels (append-only) | Audit, Train | DB + files |
| `tools/output01_viewer` | predictions, posts, Output02/03 tables | browse | nothing | Audit | — |
| `tools/commercial_intent_labelling`, `scripts/build_commercial_intent_labelling.py`, `validate_commercial_intent_labels.py` | 5436 annotation DB (read-only), workbook | labelling sheets | `.local/output_02/labelling` | Train | files |
| `scripts/upgrade_supabase.py` (uncommitted) | `SUPABASE_DATABASE_URL` | preflight, backup, upgrade | Supabase schema (when run) | — | — |

**Research and training (all file-based)**

| Function group | Reads | Writes | Consumer |
|---|---|---|---|
| `experiments/output_01/*`, `scripts/*output_01*`, `train_*`, `prepare_*` | 5436 annotation DB (read-only), snapshots | Parquet snapshots, caches, runs, reports under `.local/output_01` (4.4 GB) | Train |
| `experiments/output_02`, `output_03`, `run_output02/03.py` | annotation DB, labelling sheets | runs and bundles under `.local/output_02`, `.local/output_03` (0.8 GB) | Train |
| `experiments/output_04`, `run_output04.py` (in progress) | shadow DB (read-only) | runs under `.local/output_04` (437 MB) | Train |
| `experiments/category_classification`, `backend/app/ml/{training,evaluation}`, `ml/inference/category_*`, `colab_*` | annotation DB, frozen v1/v2 | `.local` files, Drive | Train |
| `experiments/taxonomy_database/*`, `annotation_training` migration | annotation holder | **writes the 5436 annotation DB** | Train |

`.local` totals 15 GB, including 5.9 GB in `.local/import_outputs`.

---

## Step 3 — Problems in the current storage

### 3.1 Sizes (local 55440, 20 November 2026)

| Table | Rows | Size | Avg row | Of which |
|---|---:|---:|---:|---|
| content_item_embeddings | 121,282 | 260 MB | 1,752 B | vector 1,536 B |
| content_item_commercial_intent_predictions | 120,783 | 258 MB | 1,631 B | payload 1,191 B; model_version 161 B |
| content_item_language_predictions | 120,940 | 213 MB | 1,369 B | payload 1,001 B; model_version 116 B |
| content_item_predictions | 121,445 | 153 MB | 890 B | JSON label lists 452 B; model_version 172 B |
| content_item_review_queue | 42,066 | 9 MB | 131 B | all rows `pending` |
| creator_output_snapshots | 1,226 | 4.7 MB | 3,153 B | summary JSON 2.4 KB |
| content_processing_jobs, ml_model_versions, human_labels, creator_content_analysis | 1, 3, 0, 0 | < 200 kB | | |
| **Total** | | **897 MB** of 1,138 MB | | |

### 3.2 Duplicated data

- **Payload JSON repeats typed columns.** Output02's `payload` (137 MB) repeats `score`,
  `status`, `rule_name`, `decided_by`, `error_code`, `input_index`, `needs_review` and the full
  `model_version`. Output03's (115 MB) repeats `score`, `script`, `status`. Only the `evidence`
  sub-object (flags, phrases, script shares) is new information.
- **Three creator summaries.** `creator_profiles.content_analysis` (main's keyword counter,
  `services/content_analysis.py`), `creator_content_analysis` (Output01-only aggregate,
  written only by `tests/integration/test_output01_storage.py`) and `creator_output_snapshots`
  (live, read by the API).
- **Model registry twice.** `ml_model_versions` (3 rows, branch) and main's `model_versions`
  (0 rows, no code) hold the same concept.

### 3.3 Tables never read in the product

- `creator_content_analysis` — no caller outside tests (`recompute_analysis` is only called in
  `test_output01_storage.py`).
- `content_item_embeddings` — read only by Output02 (`dependency_embedding_id`, plus a DB trigger
  requiring the vector). Not used by search, which has its own creator vectors.
- `content_item_review_queue` — 42,066 rows, all `pending`; used by one local script.

### 3.4 Oversized columns and indexes

- `model_version` is free text up to 512 characters (average 116–172 bytes) in every prediction
  row and inside the unique keys `(content_item_id, model_version, input_hash)`:
  `uq_content_prediction_input` 35 MB, `uq_language_prediction_revision` 28 MB, and the
  commercial unique index 35 MB.
- `input_hash` is 64 hex characters (65 bytes) where 32 raw bytes suffice.
- The snapshot's `model_versions` JSON repeats all three long strings per creator.

### 3.5 Outputs main's matching cannot reach

| Main's input | Used by | What the branch has instead | Gap |
|---|---|---|---|
| `creator_profiles.categories` (self-declared) | opportunity `category_fit`/`category_preference`, search text | Output01 category shares in snapshots | Different vocabulary; no path |
| `creator_profiles.languages` (ISO) | eligibility R4 | Output03 groups + ISO per post, ISO shares in snapshots | Not read by eligibility |
| `creator_profiles.content_topics` (free text) | search source text, B04 | Output01 subject tags (90 controlled) | Not connected |
| `creator_content_items.organic_or_sponsored` (`ORGANIC/SPONSORED/UNKNOWN`, adapter) | display only | Output02 4-class + candidate mapping | Separate table; adapter column not updated (by design) |
| `creator_content_items.brand_entity` (adapter) | eligibility R9 competitor | — | Output02 does not extract brands |
| `creator_representations.topic/style/value_metadata` | none (always `{}`) | category/tag/format shares | Natural home, unused |
| `creator_content_clusters` | none | Output04 open topics | Natural home, unused |

### 3.6 Main's values versus the final taxonomy

Main's backend does not enforce any category list (`schemas/creator.py` only trims strings to
60 characters; `schemas/campaign.py` allows any 64-character `category`). The lists live in
code and data:

| Where | Main's values | Taxonomy |
|---|---|---|
| `frontend/src/features/creators/setup/catalog.ts` `CATEGORIES` (B04 choices) | food, fitness, health, beauty, fashion, travel, parenting, tech, finance, gaming, education, lifestyle (12) | 14 learned categories; `unclear` is rule-only |
| `backend/app/services/content_analysis.py` `CATEGORY_KEYWORDS` | same 12 | — |
| `backend/app/services/brief_reader.py` `CATEGORY_WORDS` | beauty, fashion, finance, fitness, gaming, health, lifestyle, parenting, tech, travel | — |
| `brief_reader.PRODUCT_CATEGORY_TO_CREATOR` | snacks/beverages → food; supplements → fitness, health; gadgets/app_service → tech; skincare → beauty; apparel → fashion | — |
| Data `creator_profiles.categories` (v2) | lifestyle, food, beauty, music, fitness, tech, fashion, travel, comedy, kids, yoga, education, film, dance, nutrition, parenting, auto, art, gaming, finance (20) | — |
| Data `campaigns.creator_categories`, `campaign_requirements.preferred_categories` | the same 20 legacy values | — |
| Data `campaign_requirements.category` | fashion, beauty, tech, fitness, travel, food, **entertainment**, kids, lifestyle | — |
| `models/brand_profile.py` `BRAND_VERTICALS` (+ check `ck_brand_vertical`) | beauty, fashion, food, tech, travel, fitness, kids, lifestyle, **entertainment**, education, finance, **auto** | brand-side concept |
| `frontend/.../brands/setup/catalog.ts` `PRODUCT_CATEGORIES` | snacks, beverages, skincare, apparel, supplements, gadgets, app_service, other | product concept, not content |
| `creator_profiles.content_topics` | free text (e.g. raw hashtags "instafood", "ad", "collab") | 90 subject-tag ids |
| `creator_content_items.organic_or_sponsored` (`integrations/base.py`) | ORGANIC, SPONSORED, UNKNOWN | brand_sponsored, affiliate_marketplace, self_promotion, organic |
| Creator languages `catalog.ts` `LANGUAGES`; campaign `CAMPAIGN_LANGUAGES` | en, hi, mr, ta, te, bn, gu, kn, ml, pa; campaigns en, hi, mr, ta, te, bn, kn | 5 language groups (ISO kept for eligibility) |
| Output03 ISO detail list (branch) | en, hi, hi-Latn, bn, te, ta, ml, kn, pa, ur, gu — **no `mr`** | Marathi is used by 125 campaign requirements but cannot be emitted |

Mapping from legacy values to taxonomy ids, taken from the taxonomy's own
`rules.source_categories`:

| Legacy value | Taxonomy category |
|---|---|
| food | food_and_cooking |
| fitness, yoga, nutrition, health* | health_and_wellness |
| beauty | beauty_and_personal_care |
| fashion | fashion |
| travel | travel |
| tech | tech_and_gadgets |
| music, dance | music_and_dance |
| comedy | comedy |
| film | film_and_tv |
| kids, parenting | kids_and_parenting |
| education, finance | education_and_finance |
| lifestyle, personal | lifestyle_and_daily_life |
| abstract | spirituality_and_motivation |
| gaming, auto, art, sports, pets, sustainability | other |
| entertainment* | **no rule** — comedy, film_and_tv or music_and_dance |

\* `health` and `entertainment` are not in `source_categories`; `health` is inferred, and
`entertainment` needs a decision.

Not taxonomy concepts, so not aligned: `creator_preferences.accepted_categories`/`excluded_categories`
(product and brand types such as "Consumer Electronics", "Alcohol"), `brand_products.category`,
and `creator_profiles.content_formats`/`ContentFormat` (platform deliverables such as
`INSTAGRAM_REEL`, distinct from editorial formats).

---

## Step 4 — Proposed design

### 4.1 Principles

- **Product vs research.** Product tables exist in main's Alembic chain and Supabase, and are
  populated only for real platform creators (OAuth-connected, within the processing policy).
  Research data lives in a local `research` schema created by a separate Alembic tree (the
  `annotation_training` tree is the precedent) or in Parquet files.
- **Taxonomy ids everywhere.** Every stored label is a taxonomy id, never a display name.
- **Immutable history.** One row per post × model version × caption revision; edits append.
- **Short model key.** Every prediction references `model_versions.id` (UUID, 16 bytes).
- **Provenance.** Model rows are AI_DERIVED by definition; it is recorded once on
  `model_versions.provenance = 'AI_DERIVED'`, human rows carry `source = 'HUMAN'`, and any value
  copied into a profile field is marked in `creator_profiles.field_sources`.
- **Activation gate.** A model becomes `active` only with a recorded human review
  (`model_versions.approved_by`, `approved_at`, `validation_report_uri`), enforced by a check.

### 4.2 Taxonomy: one reference table, seeded from one file

**Recommendation:** keep one versioned JSON file in git as the authoring source, moved to
`backend/app/core/taxonomy/brandbridge_taxonomy_v1_0.json` (today's
`user_taxonomy_v1_0.json`), and load it into a reference table by migration. The file is the
single definition; the table is its deployed, queryable copy. A table is preferred over
file-only because Supabase, SQL joins, foreign keys from typed columns and the frontend (via a
small `GET /taxonomy` endpoint) all need the same list.

```sql
CREATE TABLE taxonomy_terms (            -- one row per term per taxonomy version
  taxonomy_version varchar(16) NOT NULL, -- '1.0'
  kind     varchar(24) NOT NULL CHECK (kind IN ('category','subcategory','subject_tag',
           'editorial_format','intent','commercial_intent','language_group')),
  term_id  varchar(80) NOT NULL,         -- 'food_and_cooking', 'hinglish', 'brand_sponsored'
  parent_kind varchar(24),               -- 'category' when parent_id is set
  parent_id varchar(80),                 -- subcategory/subject tag -> category; NULL = cross-cutting
  name     varchar(120) NOT NULL,        -- display name
  definition text,
  iso_codes text[] NOT NULL DEFAULT '{}',-- language_group only: hinglish -> {hi,en}
  selectable boolean NOT NULL DEFAULT true, -- false for rule-only 'unclear'
  sort_order smallint NOT NULL,
  PRIMARY KEY (taxonomy_version, kind, term_id),
  CHECK ((parent_id IS NULL) = (parent_kind IS NULL)),
  FOREIGN KEY (taxonomy_version, parent_kind, parent_id)
      REFERENCES taxonomy_terms (taxonomy_version, kind, term_id)
);
-- Typed prediction columns reference it with a composite FK on
-- (taxonomy_version, kind, term_id) through a generated kind column, or by a service check;
-- JSON label lists (subject tags, formats) are validated in the service.
```

Language groups keep their labels; `iso_codes` exists only because eligibility compares ISO
codes: english → `{en}`, hindi → `{hi}`, hinglish → `{hi,en}`,
other_indian_languages_and_dialects → `{}` (the per-post detected ISO code is stored on the
prediction), unclear → `{}`. Rows are immutable; a new taxonomy version adds rows.

### 4.3 Product tables

| # | Table | Action | One-line justification |
|---|---|---|---|
| 1 | `taxonomy_terms` | **new** | The single queryable definition of every label. |
| 2 | `model_versions` | **reuse main's, extend** | Main already planned it and nothing uses it; replaces `ml_model_versions`. |
| 3 | `content_item_predictions` | reshape | Output01 has five heads; typed columns keep SQL simple. |
| 4 | `content_item_commercial_predictions` | reshape (renamed) | Different shape and dependencies from Output01. |
| 5 | `content_item_language_predictions` | reshape | Typed group, script and ISO for eligibility. |
| 6 | `content_item_human_labels` | keep, re-key | Human-review trail required before activation. |
| 7 | `creator_content_snapshots` | reshape `creator_output_snapshots` | The one creator summary the app and matching read. |
| 8 | `content_processing_jobs` | keep | Durable queue; no Celery or Redis needed. |
| — | `creator_content_analysis`, `ml_model_versions` | **drop** | Superseded. |
| — | `content_item_embeddings`, `content_item_review_queue` | **move to research** | Not needed by the product. |

Net change against main: 1 extended table and 7 new ones (today's branch adds 10).

**`model_versions` (main) — new columns**

```sql
ALTER TABLE model_versions
  ADD COLUMN task varchar(40),          -- 'output01_caption','output02_commercial','output03_language','matching'
  ADD COLUMN status varchar(12) NOT NULL DEFAULT 'candidate'
       CHECK (status IN ('candidate','active','retired')),
  ADD COLUMN taxonomy_version varchar(16),
  ADD COLUMN preprocessing_version varchar(80),
  ADD COLUMN output_schema_version varchar(80),
  ADD COLUMN encoder_id varchar(120), ADD COLUMN encoder_revision varchar(64),
  ADD COLUMN manifest_sha256 char(64),
  ADD COLUMN unavailable_label_ids text[] NOT NULL DEFAULT '{}',  -- 47 suppressed tags
  ADD COLUMN provenance varchar(16) NOT NULL DEFAULT 'AI_DERIVED',
  ADD COLUMN approved_by uuid REFERENCES users(id), ADD COLUMN approved_at timestamptz,
  ADD COLUMN validation_report_uri text,
  ADD COLUMN activated_at timestamptz, ADD COLUMN retired_at timestamptz,
  ADD CONSTRAINT ck_model_activation CHECK (status <> 'active' OR approved_at IS NOT NULL);
CREATE UNIQUE INDEX uq_model_active_task ON model_versions (task) WHERE status = 'active';
-- existing: id uuid PK, model_version text UNIQUE, algorithm, metrics, artifact_path, is_active
-- is_active becomes a generated mirror of status='active' or is retired after agreement.
```

**Shared prediction columns** (each of the three tables)

```sql
  id uuid PRIMARY KEY,
  content_item_id uuid NOT NULL REFERENCES creator_content_items(id) ON DELETE RESTRICT,
  model_version_id uuid NOT NULL REFERENCES model_versions(id) ON DELETE RESTRICT,
  input_sha256 bytea NOT NULL CHECK (length(input_sha256) = 32),  -- caption + stored hashtags
  status varchar(10) NOT NULL CHECK (status IN ('completed','gated','failed')),
  error_code varchar(80),
  needs_review boolean NOT NULL DEFAULT false,
  predicted_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (content_item_id, model_version_id, input_sha256)
  -- immutability trigger kept; taxonomy/preprocessing versions live on model_versions
```

**Output01** adds `gate_reason`, `category_id`, `category_score`, `category_top3 jsonb`,
`subcategory_id`, `subcategory_score`, `subject_tags jsonb` (`[{id,score}]`),
`editorial_formats jsonb` (≤ 2), `intent_id`, `intent_score`, `truncated`,
`original_token_count`, `review_flags text[]`. `head_execution_status` becomes derivable from
status and the model's suppressed list, so it is dropped. Multi-label heads stay JSON: a child
table (post × head × label) would add ~1 M rows for no query the product runs.

**Output02** (`content_item_commercial_predictions`) adds `commercial_intent_id`
(`brand_sponsored | affiliate_marketplace | self_promotion | organic`), `confidence_band`,
`decided_by` (`RULE | MODEL | GATE_DEFAULT`), `rule_name`, `score`, `sponsored_candidate`
(`SPONSORED | ORGANIC | UNKNOWN`, the bridge to main's adapter column),
`dependency_prediction_id` (Output01 row of the same revision) and `evidence jsonb` (flags and
phrases only, about 150 bytes). The stored-vector dependency is removed: the worker passes
the Output01 vector in memory within the same job and records `encoder_revision` on the model.

**Output03** adds `language_group_id`, `script`, `iso_codes text[]` (detected, e.g. `{bn}`),
`label_source` (`RULE | MODEL`), `rule_name`, `score`, `evidence jsonb` (script shares only).

**`content_item_human_labels`**: `id`, `content_item_id`, `prediction_table`
(`output01|output02|output03`), `prediction_id`, `head`, `label jsonb`, `source`
(`HUMAN | IMPORTED`), `labelled_by`, `labelled_at`, `supersedes_id`, `input_sha256`.
One polymorphic `prediction_id` with a check replaces three nullable FKs (integrity enforced by
the service and a trigger).

**`creator_content_snapshots`** (renamed from `creator_output_snapshots`, immutable): keeps
`creator_id`, `input_digest`, `policy_version`, `summary jsonb` (shares for display), and adds
typed evidence for matching, written once at insert:

```sql
  model_version_ids uuid[] NOT NULL,                 -- replaces the long-string JSON
  posts_analysed integer NOT NULL,
  evidence_category_ids text[] NOT NULL DEFAULT '{}',-- taxonomy ids with share >= threshold
  evidence_iso_codes text[] NOT NULL DEFAULT '{}',   -- from language groups + detected ISO
  sponsored_share numeric(5,4),                       -- high-band brand_sponsored + affiliate
  sufficient_support boolean NOT NULL,
  data_provenance varchar(16) NOT NULL DEFAULT 'AI_DERIVED',
  INDEX (creator_id, computed_at DESC)
```

**Views (no storage)**

- `creator_content_evidence_current` — latest snapshot per creator (`DISTINCT ON`), typed
  columns only. Read by opportunity/eligibility as **evidence beside** self-declared values,
  never replacing them.
- `content_item_outputs_current` — per post, the current-revision Output01 category, Output03
  group/ISO and Output02 class with model ids. Read by the viewer, audit and any future
  post-level filter.

### 4.4 Reuse of main tables

| Branch data | Destination | How |
|---|---|---|
| Model registry | `model_versions` | extend (above) |
| Creator category/tag/format shares | `creator_representations.topic_metadata`, `style_metadata` | written by the search indexer from the current snapshot; optionally appended to `source_text` |
| Self-declared categories | `creator_profiles.categories` | converted to taxonomy category ids (team agreement) |
| Topic chips (B04) | `creator_profiles.content_topics` | becomes subject-tag ids; "Use these" suggestions come from snapshots instead of the keyword counter |
| Campaign categories | `campaigns.creator_categories`, `campaign_requirements.category`, `preferred_categories` | taxonomy category ids |
| Output04 open topics (later) | `creator_content_clusters` | creator-level topic clusters; post assignments stay research |
| Research run registry | `experiment_runs` (local only) | optional, instead of manifest-only tracking |
| Adapter sponsorship flag | `creator_content_items.organic_or_sponsored` | unchanged, raw platform disclosure (adapter-owned); the model's view is `sponsored_candidate` |

### 4.5 Research storage (local only)

| Data | Where | Why |
|---|---|---|
| E5 vectors for the 121k corpus | `research.content_item_embeddings` or Parquet (float32, 186 MB) | Needed for Output02 re-runs and Output04; never queried by the app |
| Review queue | `research.content_item_review_queue` | Local validation workflow |
| Raw model payloads | Parquet per run under `.local/output02_03/runs/…` with SHA-256 | Audit only |
| Output04 runs, training snapshots, caches, reports | `.local/` files (as today) | Large, file-oriented |
| Annotation and labels | 5436 annotation DB (unchanged) | Already its own database |

### 4.6 Storage estimates

| Scope | Estimate | Basis |
|---|---|---|
| Product, per post per caption version | ~2.0 KB (Output01 ~0.85, Output02 ~0.6, Output03 ~0.5, incl. indexes) | measured row widths minus payload and long version text |
| Product, per creator snapshot | ~3 KB | measured 3,153 B |
| Product example: 100 real creators × 100 posts | ~20 MB + 0.3 MB snapshots | |
| Product example: 1,380 creators × 100 posts | ~280 MB | Supabase free tier limit is 500 MB for the whole DB |
| Research tables (121k posts) | ~330 MB (predictions ~240 MB + review queue 9 MB + vectors in Parquet) | vs 897 MB today |
| Research files | +~260 MB (vectors 186 MB, payload Parquet ~70 MB compressed) | |

---

## Step 5 — Migration path (proposal only)

Supabase has none of `0014`–`0019`, so all of the below reaches Supabase as one upgrade of
empty tables. Local history is rewritten, which needs care.

| # | Migration | Does | Local data mapping | Drops | Risk |
|---|---|---|---|---|---|
| 0020 | `taxonomy_terms` | Create table; seed v1.0 from the JSON | — | — | Low |
| 0021 | Extend `model_versions` | Add columns and checks; copy 3 rows from `ml_model_versions` (same text key) | `ml_model_versions.model_version` → `model_versions.model_version`; task/status/etc. copied | — | Low; **touches a main table — team agreement** |
| 0022 | Re-key predictions | Add `model_version_id`, `input_sha256 bytea`; backfill by join; new unique keys; drop text columns and old indexes; same for human labels and snapshots | text → UUID via `model_versions.model_version`; hex → bytea | `model_version` text, `ml_model_versions` | **Medium**: immutable tables need their trigger disabled inside the migration; backup first |
| 0023 | Slim payloads and switch to taxonomy ids | Export `payload` to Parquet (script, before migration); add `evidence`; map `'Brand-sponsored'→'brand_sponsored'`, `'Affiliate-marketplace'→'affiliate_marketplace'`, `'English'→'english'` etc.; rename the commercial table; drop the stored-vector dependency and its trigger branch | payload `evidence` sub-object → `evidence`; display names → ids | `payload`, `taxonomy_version`/`preprocessing_version`/`output_schema_version` per row | **Medium–high**: rewrites 241k immutable rows and changes Output02 worker code |
| 0024 | Research split | Create local `research` schema in a separate tree; move embeddings and review queue there; remove them from the main chain | `ALTER TABLE … SET SCHEMA research` locally | from main chain | Medium: Supabase receives create-then-drop of empty tables (harmless) |
| 0025 | Snapshots and views | Rename to `creator_content_snapshots`; add typed evidence columns, backfilled from `summary`; create both views; drop `creator_content_analysis` | JSON shares → typed arrays via the taxonomy | `creator_content_analysis` | Low–medium (immutability trigger again) |
| 0026 | Align main to the taxonomy | Map legacy category values in `creator_profiles.categories`, `campaigns.creator_categories`, `campaign_requirements.category`/`preferred_categories` (and `brand_profiles.vertical` if agreed) to taxonomy ids, keeping old values in an audit table; code changes in frontend `CATEGORIES`, i18n labels, `brief_reader`, `content_analysis` keywords, mocks and synthetic generators; B04 topics → subject tags | per the Step 3.6 mapping | legacy values (kept in audit table) | **High coordination risk — team agreement required**; reversible from the audit table |
| 0027 | Access hardening | Re-apply 0019's RLS/revokes to the final table names, including `taxonomy_terms` (server-only unless the team wants it public) | — | — | Low |

Alternative to 0020–0027: because no shared database has the branch tables yet, the branch
migrations 0014–0019 could be squashed into one clean migration, and local data copied into
it with a one-off script. Cleaner history, but the local database must be rebuilt.

Every step: backup with `pg_dump`, up → down → up on a disposable database, ORM parity, updated
migration-contract test, then local 55440, then Supabase via `scripts/upgrade_supabase.py`.

---

## Decisions I need to make

1. **Incremental migrations (0020–0027) or squash 0014–0019** into one clean migration before
   Supabase?
2. **Extend main's `model_versions`** (needs team agreement) or keep a separate, re-keyed
   registry?
3. **Taxonomy storage**: approve "JSON in git + `taxonomy_terms` table"? Should the table be
   readable by browsers (public reference data) or server-only?
4. **Align main's categories to the taxonomy** (team agreement), including how to map
   `entertainment`, whether `other` is selectable, and the B04 limit of 4 categories.
5. **Brand verticals**: convert `brand_profiles.vertical` to taxonomy categories, or keep a
   brand vertical list with a mapping table?
6. **B04 topics**: should `content_topics` become subject-tag ids only, or ids plus free text?
7. **Matching use of AI evidence**: evidence beside self-declared values (recommended), union
   with them, or no use until models are activated?
8. **Output02 vector dependency**: drop the stored-vector requirement in favour of in-memory
   passing (recommended)?
9. **Human labels in Supabase**: include the table in the product schema now, or keep human
   review local until an in-app review screen exists?
10. **Marathi**: Output03's ISO detail list has no `mr` although 125 campaign requirements ask
    for it. This is an ISO hint list, not the taxonomy; add `mr` to the detail mapping?
11. **Raw payloads**: Parquet files (recommended) or a slim `evidence` column only?
12. **Main's unused tables** (`match_scores`, `match_evidence`, `experiment_runs`,
    `creator_content_clusters`, proposals, wall): leave as they are, or raise with the team?
