# Storage Phase 1 — result (21 November 2026)

Phase 1 of [STORAGE_PROPOSAL.md](STORAGE_PROPOSAL.md), built on branch
`feature/mohit-work-2026-11-12` following [PHASE1_PLAN.md](PHASE1_PLAN.md). Everything below
is local. Supabase, `origin/main` and main's table data were not touched, and the Test split
was not read.

## What changed

**One migration instead of six.** The branch revisions `0014_output01_storage` …
`0019_content_access_hardening` are replaced by `cu_0001_content_understanding`, directly on
main's head `0014_search_representations`. The id is not a plain number, so it cannot clash
with another branch. Main's own migrations and the `annotation_training` tree are unchanged.

| Before (10 tables) | After (8 product tables + 2 local research tables) |
|---|---|
| `ml_model_versions` (text key) | `content_model_versions` (UUID key; approval fields) |
| `content_item_predictions` | `content_item_predictions` (`model_version_id`, `input_sha256` bytea, `editorial_formats`) |
| `content_item_commercial_intent_predictions` (full payload) | `content_item_commercial_predictions` (`evidence` = 4 class probabilities only) |
| `content_item_language_predictions` (full payload) | `content_item_language_predictions` (`evidence` = script shares, review reason, ISO warning) |
| `content_item_human_labels` (three FK columns) | `content_item_human_labels` (`prediction_table`, `prediction_id`) |
| `creator_output_snapshots` | `creator_content_snapshots` (typed evidence columns) |
| `content_processing_jobs` | `content_processing_jobs` (unchanged) |
| `content_item_embeddings` | `research.content_item_embeddings` (local only) |
| `content_item_review_queue` | `research.content_item_review_queue` (local only) |
| `creator_content_analysis` (0 rows) | dropped |
| — | `taxonomy_terms` (211 terms, seeded from the JSON file) |
| — | views `creator_content_evidence_current`, `content_item_outputs_current` |

**Taxonomy is the source of truth.** `backend/app/core/taxonomy/brandbridge_taxonomy.json` (a
copy of the v1.1 draft, version `1.1-draft`) is loaded by `app.core.taxonomy`. The migration
seeds `taxonomy_terms` from it idempotently. Every stored label is a taxonomy id, and a database
trigger rejects any other value. Output02 and Output03 still emit display names; the worker
maps them to ids once (`taxonomy.to_id`). `GET /taxonomy` (signed-in users) returns ids, names,
parents and ISO codes, and the frontend panel shows names from it.

**Output02 no longer needs a stored vector.** It takes the Output01 vector in memory from the
same job (`app/services/content_vectors.py`). If that is missing it uses the local research
table when present, and otherwise re-encodes. The product schema stores no vectors.

**Research data is separate.** Embeddings and the review queue live in a `research` schema with
its own Alembic tree (`backend/alembic/research`, `research_0001`). It is never applied to
Supabase. Before dropping the payloads, both were exported to Parquet with SHA-256 manifests in
`.local/storage_squash/payloads/20261120T205146Z/` (120,783 Output02 and 120,940 Output03 rows).

**Safety in the database.** History tables are immutable (triggers). The unique key is
`(content_item_id, model_version_id, input_sha256)`. Output02 rows must depend on the Output01
row of the same post and caption revision. Activating a model needs `approved_by`,
`approved_at` and a validation report. RLS is on with no policies, and `PUBLIC`, `anon` and
`authenticated` have no privileges on any table, view or function. Downgrade refuses while
content data exists.

## Local database rebuild

1. Backup: `.local/storage_squash/dev_before_squash_20261120T205023Z.dump` (372 MB, SHA-256
   `b672d53b…`), git tag `demo-baseline`.
2. New database `bb_content_squash` in the same container, migrated to
   `cu_0001_content_understanding` plus `research_0001`.
3. Main tables copied with a data-only `pg_dump`/`pg_restore` (42 tables, 185,531 rows).
4. Content data copied by `scripts/content_storage_copy.py copy` with all triggers and checks
   active (about 3.5 minutes).
5. Verified with `scripts/content_storage_copy.py verify` (below), then renamed: the new
   database is `bb_output01_phase3_dev`; the old one is kept as
   `bb_output01_phase3_dev_pre_squash`. Rollback is renaming them back.

### Verification

| Check | Result |
|---|---|
| Row counts, 9 content tables | all equal (121,445 / 120,783 / 120,940 predictions; 1,226 snapshots; 121,282 embeddings; 42,066 queue rows; 3 models; 1 job; 0 human labels) |
| Row counts, 42 main tables | all equal |
| Label distributions (15 checks, old names mapped to ids) | all equal |
| 20 random posts, every field of all three outputs | 0 differences |
| 1,226 snapshots (mapped summary, typed evidence, model UUIDs) | 0 differences |
| Output02 dependency = same post and caption revision | 0 mismatches |
| 20 random creators read through the service | all current (not stale); recomputed summaries identical |

Reports: `.local/storage_squash/copy_copy_20261121T015815Z.json` and
`copy_verify_20261121T015859Z.json`.

### Storage

| | Before | After |
|---|---:|---:|
| Content tables that would go to Supabase | 897 MB | 284 MB |
| Local research schema (never on Supabase) | — | 264 MB |
| Whole local database | 1,138 MB | 789 MB |

Largest savings: Output02 predictions 258 → 70 MB and Output03 212 → 100 MB (payloads dropped),
Output01 predictions 153 → 110 MB (32-byte hashes, UUID model key). Per-table sizes:
`.local/storage_squash/sizes_before.txt` and `sizes_after.txt`.

## End-to-end demo flow (after the swap)

A new creator was registered through the API. The YouTube account and 4 synthetic posts were
inserted as the adapter writes them, because a real OAuth sign-in cannot run unattended. Then
the real path ran:

| Step | Result |
|---|---|
| Post-sync hook → running worker | job completed in 4 s; Output01 → 03 → 02, 4/4 each |
| Output02 vector | in-memory hand-off for all 4 posts |
| Stored rows | taxonomy ids, 32-byte hashes, registry UUIDs, Output02 probabilities only |
| Snapshot and views | 4 posts; categories food & cooking, beauty & personal care, travel; ISO `en`, `hi`; 25% sponsored |
| `GET /creators/{id}/content-analysis` | 200, ready, not stale; another creator's data 403 |
| `GET /taxonomy` | 200, 211 terms, version `1.1-draft` |
| Frontend content page | display names shown, no raw ids, light and dark themes |
| Viewer | in-scope creator: 30 posts with all three outputs from the new tables; new creators are outside its frozen review scope (403, unchanged behaviour) |

Report: `.local/storage_squash/e2e_demo.json`.

## Tests

| Suite | Result |
|---|---|
| Backend unit (`backend/tests/unit`) | 1,270 passed, 38 skipped |
| Backend integration, disposable PostgreSQL + pgvector | 49 passed (migration up → down → up, metadata parity, taxonomy trigger, seed idempotency, views, product schema without vectors, research up/down, activation gate, RLS and revokes) |
| `ruff check` (backend) | clean |
| Frontend `lint`, `test` (94), `build` | all pass |

New tests: `test_content_taxonomy_storage.py` (taxonomy, hashes, vector hand-off, typed
evidence, `/taxonomy` service) and `test_content_storage_copy.py` (copy mappings).

## Known limits and follow-ups

- The taxonomy file is the v1.1 **draft**. When the vocabulary is approved, replace the JSON and
  bump `taxonomy_version`; the seed is an upsert, so a new version adds rows without touching old ones.
- Model registrations still record `taxonomy_version` `v1.0`, because that is what the current
  models were trained on. Every id they emit exists in v1.1.
- Supabase is still at `0014_search_representations`. `scripts/upgrade_supabase.py` now applies
  only `cu_0001_content_understanding`, creating the eight tables empty. It needs
  `SUPABASE_DATABASE_URL` in the root `.env`.
- The branch history was rewritten. Push with `git push --force-with-lease` after review. Anyone
  who applied the old 0014–0019 locally must rebuild.
- The design notes `docs/ml/output_01/ac_integration_phase2.md`, `docs/ml/output_02_03/integration.md`
  and `docs/ml/content_understanding/phase4.md` now describe the current schema; their measured
  results are kept as the dated record. `docs/architecture/database-migrations.md` is the
  migration reference.
- `backend/app/core/output01_privacy.py` was used only by the dropped brand-facing analysis and
  is now unreferenced. Remove it or reuse it when brand-facing summaries are built.
- Two incomplete demo runs left a registered user without posts and a second demo creator with
  4 synthetic posts in the local database. Predictions are immutable, so they stay.
