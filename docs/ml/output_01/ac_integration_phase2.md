# Output01 A+C storage — Phase2 only

Status: additive implementation and disposable-PostgreSQL validation complete. No application/Supabase migration, frozen/training DB access, worker, backfill, routes, matching change, model fitting or deployment. Phase1 runtime behavior and assets remain unchanged. Phase3 has not started.

## Existing schema and choices

The previous Alembic head is0013_brand_vertical; the new head is0014_output01_storage. Existing model_versions is a separate matching-model registry with a32-character version field, unsuitable for the immutable Output01 identity. It is untouched. creator_profiles already has JSONB categories, platform content_formats and content_analysis. The existing deterministic content_analysis service and all of these fields remain untouched. original_style is not a dedicated live creator_content_items ORM column; any source value inside metrics_json/annotation archives remains unchanged.

Pgvector was already required by0001 and used by representations/clusters/document chunks in0006. The only tested target was a newly created disposable pgvector/pgvector:pg16 container bb-output01-phase2-20261119-a1, bound to127.0.0.1:55439 with memory-backed data and no existing volume. Actual test versions:PostgreSQL16.15,pgvector0.8.7. Supabase extension/version was not queried. No float-array fallback and no new ANN index. Existing vector indexes are unchanged.

Foreign keys to content items/creators, reviewed users, model versions and superseded labels use RESTRICT deliberately. Predictions and human labels are audit history, not silently replaceable caches. This means a future deletion/retention workflow must explicitly account for these rows; normal creator/content deletion can be blocked once history exists. No deletion policy or purge route is implemented here.

## Final schema — six new tables

| Table | Main fields | Constraints/indexes |
|---|---|---|
| ml_model_versions | immutable model_version PK;task;candidate/active/retired;taxonomy/preprocessing/output schema versions;encoderID/revision;manifest_hash;storage_uri;unavailable_tag_ids;metrics_json;created/activated/retired timestamps | status/hash/JSON checks;partial unique uq_ml_active_task(task) WHERE status='active' |
| content_item_predictions | UUID PK;content_item_id;model_version;input_index;status/error/gate/head states;category/subcategory/intent IDs and uncalibrated *_score;top3 JSONB;tags/formats JSONB{id,score};truncation/count;review_flags;preprocessed input_hash;predicted_at | unique(item,version);status/state/hash/count/score checks;scored-list function checks including format cap2 and unique IDs;indexes(version,status),content_item_id;UPDATE/DELETE trigger rejects mutation |
| content_item_human_labels | UUID PK;item;head;JSONB label_value;labelled_by user;labelled_at;review_queue/manual source;optional reviewed model_version;supersedes_id | head/source/value-type/format-cap checks;unique supersedes_id;index(item,head,labelled_at);UPDATE/DELETE rejected;INSERT trigger serializes item/head and requires link to current leaf of same chain |
| content_item_embeddings | UUID PK;item;encoderID/revision;input_hash;vector(384);created_at | unique(item,encoder_revision,input_hash);hash check;no ANN index |
| creator_content_analysis | UUID PK;creator_profile_id;model_version;completed/gated/failed counts;category/subcategory shares and sorted tag shares JSONB with brand_hidden;eligibility;computed_at | unique(creator,version);nonnegative counts;eligibility=(completed>=10);creator index;derived row may be recomputed |
| content_item_review_queue | UUID PK;unique prediction_id;pending/done/skipped;reasons JSONB;sample seed;score threshold;created/resolved timestamps;resolved_by_label_id | status/threshold checks;status index;FKs preserve evidence |

No raw captions or weights are added to these tables. Tags unavailable to the model are stored once in ml_model_versions, not repeated per prediction. Editorial format is isolated from platform formats. Language/commercial intent are not added as model outputs. Embeddings are structured vector payloads only.

The one new migration uses static DDL, not imports of live ORM models. It also adds three functions for scored-list validation, immutable-history guards and supersede-chain validation, plus three table triggers. Downgrade drops only new tables/functions/triggers; it retains the shared vector extension. The legitimate prior chain already installed vector, so the new revision does not need to claim extension ownership. CREATE EXTENSION IF NOT EXISTS vector is idempotent and will fail if unavailable rather than changing vector type.

## Layer behavior

- app/models/output01_storage.py contains SQLAlchemy2 mappings; models/__init__.py loads them for Alembic.
- app/repositories/output01_storage_repo.py owns SQL and flushes, never commits. Prediction/embedding insert conflicts use DO NOTHING, never DO UPDATE. It provides registry/activation SQL, latest-human/effective-model reads, creator prediction queries, derived-analysis writes and queue selection/resolution.
- app/services/output01_storage.py owns commit/rollback for each write operation. persist_batch writes predictions plus corresponding completed-row embeddings in one transaction. Duplicate item/version pairs are skipped and reported, including skipped item IDs; their embeddings are not silently replaced. FK/other failure rolls back the whole batch.
- app/schemas/output01_storage.py contains only Pydantic DTOs and imports no ORM. PredictionStorageItem wraps the unchanged Phase1 CaptionPrediction plus an explicit input_hash and optional embedding. The output content_item_id must identify an existing UUID row; missing/non-UUID/unknown items are not fabricated. Completed rows require finite L2-unit384vectors and exact preprocessed-text hash; gated/failed rows must not carry embeddings. Their hash may be null if preprocessing never succeeded. The unchanged Phase1 output does not contain embeddings/model_text, so Phase3 must capture those transient values separately using the same preprocessing/encoder, not hash a raw caption or create fake zero vectors. preprocessed_input_hash() hashes exact query-prefixed model_text without storing the text.
- register_model() creates candidate only, skips identical existing metadata and rejects conflicting reuse of a version. ac_candidate_registration(storage_uri) supplies the actual selected identity,47suppressed IDs and public-validation metrics. It does not register or activate anything on import. activate_model() is a separate explicit transaction, task-serialized with a PostgreSQL advisory lock and protected by the partial unique index. No application model was registered or activated by this work.
- Human labels use the fixed approved v1.0 catalog, can include rare tags unavailable to the model, append only and automatically link the preceding same-item/head label if the caller omits supersedes_id. The DB rejects forks, wrong item/head links and mutation. Effective-label reads prefer the current human-chain leaf independently of model activation; otherwise they use only the active model. With no active model, no fallback to a candidate is invented. Gated category reads are rule Unclear; failed rows/other unexecuted heads are unknown.
- Creator recomputation includes completed rows only in share denominators. It uses current human overrides on those rows; gated/failed rows are counted separately. A category correction inconsistent with the old subcategory prevents that subcategory contributing, without relabelling history or renormalizing the denominator. Fewer than10completed gives eligibility=false. Existing self-selected categories remain untouched; matching fallback is deferred to Phase4.
- Privacy policy app/core/output01_privacy.py conservatively flags health_and_wellness and spirituality_and_motivation families, associated tags and explicit religion/health/politics label IDs. Sensitive shares stay in internal JSON with brand_hidden=true. brand_analysis() filters both stored flags and the policy; CreatorAnalysisBrand independently filters sensitive IDs even if constructed outside that service. Visible shares are not renormalized. Current taxonomy has no explicit politics output, so this is label-based filtering, not a claim to detect latent political content inside Other. This mapping is conservative and not an inference about a creator's health/religion/politics.
- populate_review_queue() requires a supplied score_threshold and seed. It uses any available returned label score below that threshold on completed rows, plus a deterministic uniform-hash5% sample of content-item/model-version pairs. It does not treat absent/suppressed labels as scored negatives. Seed/threshold are recorded per queued item, not hardcoded. This is a5% selection probability, not a forced exact quota in every small batch. Existing pending/done/skipped entries are not overwritten. Appending a human label resolves pending items for the reviewed model, or all item versions if no model was specified. This records that queue item was handled, not independent review of every head.

## Validation — actual commands and results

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

## Storage estimate for1lakh posts

Measured using200synthetic fixture prediction/embedding pairs on the disposable PostgreSQL, with one tag, one format and three category scores per completed prediction. Average row payload:prediction840bytes,embedding1752bytes. Payload-only extrapolation:84.0MB+175.2MB=259.2MB. Relation+index extrapolation:176.128MB+258.048MB=434.176MB, approximately414.1MiB combined for100,000posts.

This small-fixture projection is not a production capacity measurement. Plan roughly0.5–1GiB per100kposts for one prediction version plus embeddings, allowing longer IDs/scores/lists and allocation variability, then budget WAL, backups, replication, review/human history, aggregates and operational headroom separately. Each new model adds prediction history; embeddings deduplicate only when item/encoder_revision/input_hash stay identical. A changed encoder or text adds vector rows. Gate/failed rows have no embeddings and can reduce storage. No ANN index overhead is included. Detailed measurements: `.local/output_01/storage_phase2/storage_estimate.json`.

## Risks before Phase3 — not executed

1. Immutable unique(item,model_version) means a changed caption or failed prediction cannot be replaced in place. Define a worker retry/input-change policy or a separately reviewed attempt/version extension before backfill; do not bypass the agreed key silently.
2. Completed Phase1 outputs alone do not expose transient vectors/model_text. Phase3 must supply exact hash/vector metadata without changing Phase1 behavior or inventing values; failed rows without valid content UUID cannot be persisted against the FK.
3. RESTRICT history FKs affect future content/creator/user deletion workflows. Retention/privacy deletion and history access control need a deliberate policy.
4. Freeze the production review threshold/seed, review-completion semantics and source labels per backfill. Existing resolved items are not automatically requeued when config changes.
5. The model has47unavailable tags and weak formats. Registry/DTO metadata does not turn these into negative truth or suitable hard matching filters.
6. Decide the canonical credential-free master storage URI and explicit activation authorization. Candidate registration is available but no shared DB row or active model was written.
7. No ANN strategy, vector matching, source-label synchronization, API surface or background hook is implemented. Do not apply this revision to Supabase without separate authorization and normal deployment review.

Start HEAD was65577489d12bb6bf2a7418a86e40a8711e5c4265. During work another actor advanced the repository to23a50f4d1b13354bbb50be53a287574c94344ac5. This agent did not commit/push; the Phase2 changes are uncommitted and the updated workspace was preserved.
