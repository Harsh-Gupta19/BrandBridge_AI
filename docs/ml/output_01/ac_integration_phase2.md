# Output01 A+C storage — Phase2 only

> **Current storage (updated 21 November 2026).** The six tables described as Phase 2 below were
> replaced by the storage squash (`docs/storage_review/PHASE1_RESULT.md`). The single migration
> is now `cu_0001_content_understanding` on main's `0014_search_representations`; the old
> revisions `0014_output01_storage` … `0019_content_access_hardening` no longer exist. The
> sections "Final schema" and "Layer behavior" describe the current design. "Validation",
> "Storage estimate" and "Risks" are the original Phase 2 record, kept for history, with notes
> where something has since changed. Migration reference: `docs/architecture/database-migrations.md`.

Phase 2 status (19 November 2026): additive implementation and disposable-PostgreSQL validation complete. No application/Supabase migration, frozen/training DB access, worker, backfill, routes, matching change, model fitting or deployment. Phase1 runtime behavior and assets remain unchanged. Phase3 has not started.

## Existing schema and choices

At Phase 2 the previous Alembic head was 0013_brand_vertical and the new head was 0014_output01_storage (now replaced by cu_0001_content_understanding). Existing model_versions is a separate matching-model registry with a32-character version field, unsuitable for the immutable Output01 identity. It is untouched. creator_profiles already has JSONB categories, platform content_formats and content_analysis. The existing deterministic content_analysis service and all of these fields remain untouched. original_style is not a dedicated live creator_content_items ORM column; any source value inside metrics_json/annotation archives remains unchanged.

Pgvector was already required by0001 and used by representations/clusters/document chunks in0006. The only tested target was a newly created disposable pgvector/pgvector:pg16 container bb-output01-phase2-20261119-a1, bound to127.0.0.1:55439 with memory-backed data and no existing volume. Actual test versions:PostgreSQL16.15,pgvector0.8.7. Supabase extension/version was not queried. No float-array fallback and no new ANN index. Existing vector indexes are unchanged.

Foreign keys to content items/creators, reviewed users, model versions and superseded labels use RESTRICT deliberately. Predictions and human labels are audit history, not silently replaceable caches. This means a future deletion/retention workflow must explicitly account for these rows; normal creator/content deletion can be blocked once history exists. No deletion policy or purge route is implemented here.

## Final schema (current, since the 21 November 2026 squash)

Output01 uses these product tables from `cu_0001_content_understanding`. Output02/03 tables are
described in `docs/ml/output_02_03/integration.md`; snapshots in
`docs/ml/content_understanding/phase4.md`.

| Table | Main fields | Constraints/indexes |
|---|---|---|
| taxonomy_terms | taxonomy_version, kind, term_id (PK); parent; name; definition; iso_codes; selectable; sort_order | seeded idempotently from `backend/app/core/taxonomy/brandbridge_taxonomy.json`; parent FK; served by `GET /taxonomy` |
| content_model_versions | UUID id; unique model_version text; task; candidate/active/retired; taxonomy/preprocessing/output schema versions; encoder id/revision; manifest_sha256; storage_uri; unavailable_label_ids text[]; metrics; provenance; approved_by/approved_at/validation_report_uri; created/activated/retired | one active model per task (partial unique index); active requires approval and a validation report |
| content_item_predictions | UUID PK; content_item_id; model_version_id (UUID FK); input_sha256 bytea(32); input_index; status/error/gate/head states; category/subcategory/intent ids and uncalibrated *_score; category_top3; subject_tags and editorial_formats JSONB {id,score}; truncation/count; review_flags; predicted_at | unique NULLS NOT DISTINCT (item, model_version_id, input_sha256); a NULL hash only on failed rows; every label must be a taxonomy id (trigger); scored-list checks (format cap 2, unique ids); UPDATE/DELETE rejected |
| content_item_human_labels | UUID PK; item; prediction_table (output01/02/03) and prediction_id; input_sha256; head; JSONB label_value; labelled_by; labelled_at; source; supersedes_id | target must exist for the same item and hash (trigger); supersedes chain validated; UPDATE/DELETE rejected |

Research-only tables live in the local `research` schema with their own Alembic tree
(`backend/alembic/research`, `research_0001`) and are never applied to Supabase:

| Table | Main fields |
|---|---|
| research.content_item_embeddings | UUID PK; item; model_version_id; input_sha256; vector(384); created_at; unique (item, model, hash); no ANN index |
| research.content_item_review_queue | UUID PK; unique prediction_id; pending/done/skipped; reasons; sample seed; score threshold; resolution |

`creator_content_analysis` was dropped (it never held rows); per-creator summaries are
`creator_content_snapshots`. No raw captions or weights are stored. Tags unavailable to the
model are stored once on the registry row. Labels are taxonomy ids; names come from the taxonomy.

The migration uses static DDL. It adds the scored-list, taxonomy-term, immutability and
human-label check functions and their triggers, enables RLS with no policies, and revokes all
privileges from `PUBLIC`, `anon` and `authenticated`. Downgrade refuses while content data
exists and keeps the shared vector extension.

## Layer behavior

- `app/models/output01_storage.py` holds the SQLAlchemy 2 mappings for the registry, predictions and human labels; `app/models/research.py` maps the research schema; `app/models/taxonomy.py` maps `taxonomy_terms`.
- `app/repositories/output01_storage_repo.py` owns SQL and never commits. Callers pass model-version text and hex hashes; the repository maps them to the registry UUID and 32-byte `bytea`. Prediction inserts use `ON CONFLICT DO NOTHING` on (item, model, hash). `app/repositories/research_repo.py` holds embedding and review-queue SQL and is a no-op when the research schema is absent.
- `app/services/output01_storage.py` owns commit and rollback. `persist_batch` writes predictions in one transaction, hands each completed vector to Output02 in memory (`app/services/content_vectors.py`, bounded to 4,096 entries), and writes research embeddings only when the research schema exists. A changed caption or hashtags gives a new hash and therefore a new row; history is never replaced.
- `app/schemas/output01_storage.py` contains only Pydantic DTOs. `PredictionStorageItem` wraps the Phase 1 `CaptionPrediction` plus the input hash and optional embedding. Completed rows need a finite unit 384-vector; gated and failed rows carry none.
- `register_model()` creates a candidate only and rejects conflicting reuse of a version. `activate_model(version, approved_by=…, validation_report_uri=…)` records the approval, retires the previous active model of the task under an advisory lock, and refuses Output02 while its validation is not human reviewed.
- Human labels must be taxonomy ids, append only and reference the reviewed prediction through `(prediction_table, prediction_id)` and its hash. Effective reads prefer the current human leaf for the same caption revision; otherwise only the active model, never a candidate.
- Creator summaries are no longer stored per model here: `creator_content_snapshots` (see the Phase 4 note) replaces `creator_content_analysis`. `app/core/output01_privacy.py` was used only by the dropped brand-facing analysis and is currently unreferenced.
- `populate_review_queue()` needs an explicit threshold and seed and runs only where the research schema exists (local); in the product it does nothing.

## Validation — actual commands and results (Phase 2 record)

Only disposable local PostgreSQL was used. The test wrapper requires an explicit URL and rejects any host other than127.0.0.1/localhost, any port other than55439, a different DB name/user, and never falls back to DATABASE_URL. It supplies explicit Alembic connections in unique schemas; test transactions are rolled back. Neither live credentials nor frozen DB connections are used.

Executed from repository root:

```sh
/opt/anaconda3/envs/brandbridge/bin/python scripts/test_output01_storage_local.py --database-url postgresql+psycopg://bb_output01_test:disposable_phase2_only@127.0.0.1:55439/bb_output01_phase2_test --with-output01
```

Result:285passed in65.81seconds. Scope:11new storage tests, existing integration migration tests, migration-contract test and all test_output01_*.py. Full backend suite was not run. Actual Alembic APIs on the dedicated connection:command.upgrade(cfg,'head') -> command.downgrade(cfg,'-1') -> command.upgrade(cfg,'head'), with old13/new14 assertions. ORM/schema compare_metadata with compare_type and compare_server_default returned[] before/after the round trip. The existing migration suite also exercises full base downgrade/re-upgrade. Vector extension survives downgrade. Constraints, all prediction statuses, rollback, skip behavior, human supersede/immutability/effective precedence, privacy, completed-only denominators, threshold10, deterministic review and candidate activation are covered.

Ruff command:

```sh
/opt/anaconda3/envs/brandbridge/bin/ruff check backend/app/models/output01_storage.py backend/app/models/__init__.py backend/app/schemas/output01_storage.py backend/app/core/output01_privacy.py backend/app/repositories/output01_storage_repo.py backend/app/services/output01_storage.py backend/alembic/versions/0014_output01_storage.py backend/tests/integration/test_output01_storage.py backend/tests/integration/test_migrations.py backend/tests/unit/test_migration_contract.py backend/tests/unit/test_taxonomy_training_database.py scripts/test_output01_storage_local.py
```

Result:PASS. Existing migration head assertions were updated to14, including the annotation-training contract's assertion about the application chain; the separate annotation migration was not changed or applied.

## Storage estimate for1lakh posts (Phase 2 record)

Measured using200synthetic fixture prediction/embedding pairs on the disposable PostgreSQL, with one tag, one format and three category scores per completed prediction. Average row payload:prediction840bytes,embedding1752bytes. Payload-only extrapolation:84.0MB+175.2MB=259.2MB. Relation+index extrapolation:176.128MB+258.048MB=434.176MB, approximately414.1MiB combined for100,000posts.

This small-fixture projection is not a production capacity measurement. Plan roughly0.5–1GiB per100kposts for one prediction version plus embeddings, allowing longer IDs/scores/lists and allocation variability, then budget WAL, backups, replication, review/human history, aggregates and operational headroom separately. Each new model adds prediction history; embeddings deduplicate only when item/encoder_revision/input_hash stay identical. A changed encoder or text adds vector rows. Gate/failed rows have no embeddings and can reduce storage. No ANN index overhead is included. Detailed measurements: `.local/output_01/storage_phase2/storage_estimate.json`.

Measured after the squash on the real local data (121,445 Output01 rows): `content_item_predictions` 110 MB and `research.content_item_embeddings` 255 MB. Product storage for Output01 no longer includes embeddings. See `docs/storage_review/PHASE1_RESULT.md`.

## Risks before Phase3 (Phase 2 record, with current status)

1. Immutable unique(item,model_version) means a changed caption or failed prediction cannot be replaced in place. Define a worker retry/input-change policy or a separately reviewed attempt/version extension before backfill; do not bypass the agreed key silently. *Resolved: the key now includes the input hash, so each caption revision gets its own row.*
2. Completed Phase1 outputs alone do not expose transient vectors/model_text. Phase3 must supply exact hash/vector metadata without changing Phase1 behavior or inventing values; failed rows without valid content UUID cannot be persisted against the FK.
3. RESTRICT history FKs affect future content/creator/user deletion workflows. Retention/privacy deletion and history access control need a deliberate policy.
4. Freeze the production review threshold/seed, review-completion semantics and source labels per backfill. Existing resolved items are not automatically requeued when config changes.
5. The model has47unavailable tags and weak formats. Registry/DTO metadata does not turn these into negative truth or suitable hard matching filters.
6. Decide the canonical credential-free master storage URI and explicit activation authorization. Candidate registration is available but no shared DB row or active model was written. *Activation now records `approved_by`, `approved_at` and a validation report; all three models are still candidates.*
7. No ANN strategy, vector matching, source-label synchronization, API surface or background hook is implemented. Do not apply this revision to Supabase without separate authorization and normal deployment review. *The current revision is `cu_0001_content_understanding`; Supabase is still at `0014_search_representations`.*

Start HEAD was65577489d12bb6bf2a7418a86e40a8711e5c4265. During work another actor advanced the repository to23a50f4d1b13354bbb50be53a287574c94344ac5. This agent did not commit/push; the Phase2 changes are uncommitted and the updated workspace was preserved.
