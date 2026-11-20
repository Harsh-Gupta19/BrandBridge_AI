# Phase 1 plan — content-understanding storage squash (checkpoint 1)

Branch `feature/mohit-work-2026-11-12` only. No Supabase, no `origin/main` change, no main-table
data change, no Test split. Taxonomy ids from `docs/taxonomy_audit/brandbridge_taxonomy_v1_1.draft.json`
(identical to v1.0 ids).

## 0. Open choice needed before step 3

**Model registry** (left blank in the instructions):

| Option | Effect | Recommendation |
|---|---|---|
| A. Extend main's `model_versions` (additive nullable columns only) | One registry; touches a main table's schema (not data); needs team agreement before it reaches Supabase | — |
| B. Own table `content_model_versions`, same columns as the proposal's extension, merge later | No dependency on the team; one later migration can fold it into `model_versions` | **B** |

The plan below is written for **B**; A changes only the table name and the migration's
`ALTER TABLE` instead of `CREATE TABLE`.

## 1. Files

### Migrations

| Action | File |
|---|---|
| delete | `backend/alembic/versions/0014_output01_storage.py`, `0015_output01_input_revisions.py`, `0016_output02_03_predictions.py`, `0017_creator_output_aggregates.py`, `0018_merge_search_and_content.py`, `0019_content_access_hardening.py` |
| add | `backend/alembic/versions/0015_content_understanding.py` (down_revision `0014_search_representations`, main's head) |
| add | `backend/alembic/research/env.py`, `backend/alembic/versions/research/research_0001.py` — separate tree, `version_table_schema="research"`, local only (pattern: `annotation_training`) |
| untouched | `backend/alembic/versions/annotation_training/` |

### Taxonomy

| Action | File |
|---|---|
| add | `backend/app/core/taxonomy/brandbridge_taxonomy.json` — copy of the v1.1 draft (`taxonomy_version` "1.1-draft"); later replaced by the approved file |
| add | `backend/app/core/taxonomy/__init__.py` — loader, id sets, display-name → id map from `id_renames.csv` |
| add | `backend/app/models/taxonomy.py`, `schemas/taxonomy.py`, `repositories/taxonomy_repo.py`, `services/taxonomy.py`, `api/v1/endpoints/taxonomy.py` (`GET /taxonomy`, authenticated, read-only), router registration |

### Models, repositories, services, workers

| File | Change |
|---|---|
| `models/output01_storage.py`, `models/output02_03_storage.py`, `models/content_analysis.py` | replaced by `models/content_understanding.py` (registry, 3 prediction tables, human labels, snapshots, jobs) and `models/research.py` (research schema: embeddings, review queue); `models/__init__.py` |
| `repositories/output01_storage_repo.py`, `output02_03_repo.py`, `content_analysis_repo.py` | new columns: `model_version_id`, `input_sha256` bytea, id labels, `evidence`; embeddings and review queue via research repo |
| `services/output01_storage.py` | registry by UUID; drop `recompute_analysis` (creator_content_analysis); review queue → research |
| `services/output01_shadow.py` | embeddings written to research schema only when it exists (local); return vectors in memory |
| `services/output02_03_shadow.py`, `ml/inference/output02_03_worker.py`, `ml/inference/output02_03.py` | Output02 takes the Output01 vector in memory (same job) or re-encodes; no stored-vector requirement; display names → ids at the boundary |
| `services/output02_03_storage.py`, `output02_03_audit.py` | ids; registry UUID |
| `services/content_aggregate.py`, `content_pipeline.py` | snapshot table rename, typed evidence columns, ids in summary |
| `schemas/output01_storage.py`, `output02_03.py`, `output02_03_review.py`, `content_analysis.py` | id Literals; registry fields |
| `api/v1/endpoints/creators.py` | unchanged route; response labels are ids (names come from `/taxonomy`) |

### Scripts, tools, frontend, research readers

| File | Change |
|---|---|
| `scripts/output01_backfill.py`, `output02_03_backfill.py`, `output01_verify_shadow.py`, `output02_03_verify.py`, `output01_review.py`, `content_understanding.py`, `upgrade_supabase.py` | new head revision, new columns/tables |
| add `scripts/content_storage_copy.py` | one-off old → new copy + verification (step 4) |
| add `scripts/export_content_payloads.py` | Parquet export of payloads with SHA-256 (step 2) |
| `tools/output01_viewer/repository.py`, `viewer.py`, `commercial.py`, `language.py`, `server.py` | new tables/columns; display names from taxonomy |
| `frontend/src/types/creatorAnalysis.ts`, `pages/.../CreatorModelSummary.tsx`, `services/Creators/creatorService.ts` (+ a taxonomy service) | labels arrive as ids; names from `GET /taxonomy` |
| `experiments/output_04/brandbridge_output04/source.py`, `scripts/prepare_output02_training.py` | read the new tables (research code, read-only) |

### Tests

Integration: `test_migrations.py`, `test_output01_storage.py`, `test_output01_shadow.py`,
`test_output02_03_storage.py`, `test_output02_03_shadow.py`, `test_content_analysis.py`.
Unit: `test_migration_contract.py`, `test_taxonomy_training_database.py` (head), display-name tests
`test_output02_commercial.py`, `test_output02_label_import.py`, `test_content_model_viewer.py`,
`test_commercial_intent_labelling.py` (research labelling keeps display names in its sheets; only
storage switches). New: taxonomy seed/endpoint tests, copy-script tests, research tree up/down/up.

## 2. New migration `0015_content_understanding` (DDL sketch)

All tables: RLS enabled, no policies; privileges revoked from `PUBLIC` and, when present,
`anon`/`authenticated` (0019's hardening folded in). Triggers reuse one
`content_reject_history_mutation()` (immutability) function.

```sql
CREATE TABLE taxonomy_terms (
  taxonomy_version varchar(16) NOT NULL, kind varchar(24) NOT NULL, term_id varchar(80) NOT NULL,
  parent_kind varchar(24), parent_id varchar(80), name varchar(120) NOT NULL, definition text,
  iso_codes text[] NOT NULL DEFAULT '{}', selectable boolean NOT NULL DEFAULT true,
  sort_order smallint NOT NULL,
  PRIMARY KEY (taxonomy_version, kind, term_id),
  CHECK (kind IN ('category','subcategory','subject_tag','editorial_format','intent','commercial_intent','language')),
  CHECK ((parent_id IS NULL) = (parent_kind IS NULL)),
  FOREIGN KEY (taxonomy_version, parent_kind, parent_id) REFERENCES taxonomy_terms);
-- seeded in the migration from backend/app/core/taxonomy/brandbridge_taxonomy.json with
-- INSERT … ON CONFLICT (taxonomy_version, kind, term_id) DO UPDATE (idempotent)
CREATE FUNCTION content_term_exists(k text, t text) RETURNS boolean  -- EXISTS in any version

CREATE TABLE content_model_versions (                 -- option B
  id uuid PRIMARY KEY, model_version varchar(512) NOT NULL UNIQUE,
  task varchar(40) NOT NULL CHECK (task IN ('output01_caption','output02_commercial_intent','output03_language')),
  status varchar(12) NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate','active','retired')),
  taxonomy_version varchar(16) NOT NULL, preprocessing_version varchar(80) NOT NULL,
  output_schema_version varchar(80) NOT NULL, encoder_id varchar(120), encoder_revision varchar(64),
  manifest_sha256 char(64) NOT NULL, storage_uri text NOT NULL,
  unavailable_label_ids text[] NOT NULL DEFAULT '{}', metrics jsonb NOT NULL DEFAULT '{}',
  provenance varchar(16) NOT NULL DEFAULT 'AI_DERIVED',
  approved_by uuid REFERENCES users(id), approved_at timestamptz, validation_report_uri text,
  created_at timestamptz NOT NULL DEFAULT now(), activated_at timestamptz, retired_at timestamptz,
  CHECK (status <> 'active' OR (approved_at IS NOT NULL AND validation_report_uri IS NOT NULL)));
CREATE UNIQUE INDEX uq_content_model_active_task ON content_model_versions (task) WHERE status = 'active';

-- shared prediction columns (3 tables)
  id uuid PK, content_item_id uuid NOT NULL → creator_content_items ON DELETE RESTRICT,
  model_version_id uuid NOT NULL → content_model_versions ON DELETE RESTRICT,
  input_sha256 bytea CHECK (input_sha256 IS NULL OR length(input_sha256)=32),
  input_index int NOT NULL CHECK (>=0), status varchar(10) NOT NULL ('completed','gated','failed'),
  error_code varchar(80), needs_review boolean NOT NULL DEFAULT false,
  predicted_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE NULLS NOT DISTINCT (content_item_id, model_version_id, input_sha256)
  -- input_sha256 NULL only for status='failed' (5 existing Output01 rows have no hash)

CREATE TABLE content_item_predictions (               -- Output01, name kept
  … shared …, gate_reason varchar(80), head_execution_status jsonb NOT NULL,
  category_id varchar(80), category_score float8, category_top3 jsonb NOT NULL DEFAULT '[]',
  subcategory_id varchar(80), subcategory_score float8, subject_tags jsonb NOT NULL DEFAULT '[]',
  editorial_formats jsonb NOT NULL DEFAULT '[]', intent_id varchar(80), intent_score float8,
  truncated boolean, original_token_count int, review_flags jsonb NOT NULL DEFAULT '[]');
  -- existing state/score/label-list checks carried over; term checks via content_term_exists

CREATE TABLE content_item_commercial_predictions (    -- Output02
  … shared …, commercial_intent_id varchar(32), confidence_band varchar(8),
  decided_by varchar(16), rule_name varchar(80), score float8,
  sponsored_candidate varchar(12), dependency_prediction_id uuid NOT NULL → content_item_predictions,
  evidence jsonb NOT NULL DEFAULT '{}');               -- evidence + class probabilities only
  -- trigger: dependency row has same content_item_id and input_sha256, Output01 task
  -- checks: class ∈ {brand_sponsored, affiliate_marketplace, self_promotion, organic}; mapping rule

CREATE TABLE content_item_language_predictions (      -- Output03
  … shared …, language_group_id varchar(64), script varchar(16), iso_codes text[] NOT NULL DEFAULT '{}',
  label_source varchar(8), rule_name varchar(80), score float8, evidence jsonb NOT NULL DEFAULT '{}');

CREATE TABLE content_item_human_labels (
  id uuid PK, content_item_id uuid NOT NULL → creator_content_items,
  prediction_table varchar(20) NOT NULL CHECK (IN ('output01','output02','output03')),
  prediction_id uuid NOT NULL, head varchar(24) NOT NULL, label jsonb NOT NULL,
  source varchar(16) NOT NULL CHECK (IN ('HUMAN','IMPORTED')), labelled_by uuid → users,
  labelled_at timestamptz NOT NULL DEFAULT now(), supersedes_id uuid → self, input_sha256 bytea);
  -- trigger: prediction_id exists in the named table for the same content item

CREATE TABLE creator_content_snapshots (
  id uuid PK, creator_id uuid NOT NULL → creator_profiles, contract_hash char(64) NOT NULL,
  input_digest char(64) NOT NULL, policy_version varchar(64) NOT NULL,
  model_version_ids uuid[] NOT NULL, summary jsonb NOT NULL,       -- labels as ids
  posts_analysed int NOT NULL, evidence_category_ids text[] NOT NULL DEFAULT '{}',
  evidence_iso_codes text[] NOT NULL DEFAULT '{}', sponsored_share numeric(5,4),
  sufficient_support boolean NOT NULL, data_provenance varchar(16) NOT NULL DEFAULT 'AI_DERIVED',
  computed_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_creator_snapshot_latest ON creator_content_snapshots (creator_id, computed_at DESC);

CREATE TABLE content_processing_jobs (…unchanged…);

CREATE VIEW creator_content_evidence_current AS SELECT DISTINCT ON (creator_id) … ORDER BY creator_id, computed_at DESC;
CREATE VIEW content_item_outputs_current AS
  -- per post: latest-revision Output01 category/subcategory/intent, Output03 group/ISO, Output02 class, model ids
```

Research tree `research_0001` (local only, schema `research`):

```sql
CREATE SCHEMA research;
CREATE TABLE research.content_item_embeddings (id uuid PK, content_item_id uuid → public.creator_content_items,
  model_version_id uuid → public.content_model_versions, input_sha256 bytea NOT NULL, embedding vector(384) NOT NULL,
  created_at timestamptz, UNIQUE (content_item_id, model_version_id, input_sha256));
CREATE TABLE research.content_item_review_queue (…as today…, prediction_id → public.content_item_predictions);
```

## 3. Data copy mapping (old local DB → new local DB)

UUID primary keys are preserved, so every cross-reference stays valid.

| Old table | New table | Column mapping | Rows |
|---|---|---|---:|
| main tables (users … campaigns, representations) | same | identical (main schema unchanged) | as today |
| ml_model_versions (3) | content_model_versions | new UUID; text key kept in `model_version`; task, status, versions, encoder, manifest, storage_uri, unavailable tags, metrics; per-row versions from O2/O3 (constant per model, verified) | 3 |
| content_item_predictions | content_item_predictions | model_version → model_version_id; input_hash hex → bytea (5 failed rows NULL); `editorial_format` → `editorial_formats`; rest 1:1 | 121,445 |
| content_item_commercial_intent_predictions | content_item_commercial_predictions | `Brand-sponsored`→`brand_sponsored`, `Affiliate-marketplace`→`affiliate_marketplace`, `Self-promotion`→`self_promotion`, `Organic`→`organic`; organic_or_sponsored_candidate → sponsored_candidate; payload → evidence {evidence, probabilities}; dependency_embedding_id dropped; per-row versions dropped | 120,783 |
| content_item_language_predictions | content_item_language_predictions | `English`→`english` etc.; iso_languages → iso_codes; payload → evidence {evidence}; per-row versions dropped | 120,940 |
| content_item_human_labels | content_item_human_labels | three FK columns → (prediction_table, prediction_id) | 0 |
| creator_output_snapshots | creator_content_snapshots | summary labels → ids; model_versions JSON → UUID array; typed evidence computed from summary | 1,226 |
| content_processing_jobs | content_processing_jobs | 1:1 | 1 |
| content_item_embeddings | research.content_item_embeddings | encoder → model_version_id of Output01; hex → bytea | 121,282 |
| content_item_review_queue | research.content_item_review_queue | 1:1 | 42,066 |
| creator_content_analysis | — (dropped) | | 0 |

Verification (step 4): row counts per table; label distributions per id before/after (after
mapping names); 20 random posts compared field by field across all three outputs; snapshot
shares equal after name → id mapping.

## 4. Local rebuild procedure

1. `pg_dump` of `bb_output01_phase3_dev` (+ size, SHA-256); git tag `demo-baseline` on the
   current commit (after committing the pending 0019 work, so the tag captures it).
2. Payload Parquet export (`.local/storage_squash/payloads/…`, SHA-256 manifest, row counts).
3. Create a new database `bb_content_squash` in the same container; `alembic upgrade head`
   (main's 0001–0014 + new 0015); research tree upgrade; copy main tables' data; run the copy script.
4. Verify. Then swap names: old → `bb_output01_phase3_dev_pre_squash` (kept), new →
   `bb_output01_phase3_dev`, so every guard and URL keeps working. Restart backend, worker, viewer.
5. Rollback at any point: rename back, or restore the dump.

Disk: ~9 GB free; dump ~360 MB, new DB ~0.7 GB while both exist.

## 5. Risks

- History rewrite: `origin/feature/mohit-work-2026-11-12` already carries 0014–0018; anyone who
  applied them must rebuild. Main and Supabase never had them.
- `origin/Mohit_ML_BrandBridge` also uses 0014/0015 numbers (different ids); do not merge it unrenumbered.
- Output02 re-runs on already-predicted posts need the encoder (no stored vector in product); locally the research table can still supply vectors.
- The frontend panel switches from names to ids + `/taxonomy`; checked end to end in step 5.
