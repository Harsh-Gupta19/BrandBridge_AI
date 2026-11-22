# Porting from Mohit's branch

The three content models (Output01 caption labels, Output02 commercial intent, Output03 language),
their inference runtimes, the taxonomy file, the caption revision hash, the worker, the review loop
and the creator card were built by Mohit on `feature/mohit-work-2026-11-12`. That branch is used as
the **reference** for this work and will be **closed without merging**: it carries far more than
the product needs (research schema, eight content tables, training history). Only the runtime code
the 0015 design needs was taken from it, as is where possible and adapted to the lean 0015 storage
otherwise. Commits that contain his code carry a `Co-authored-by` line for him.

Reference used: `origin/feature/mohit-work-2026-11-12` (newer than the local copy; three more
commits). Mayank's files were never taken from it: his search files on `main` stay unchanged.

Status legend: **PORTED AS IS** (byte-identical), **ADAPTED** (what changed is stated), **NEW** (written
on this branch for the adaptation), **NOT PORTED** (why).

## G1 — taxonomy, GET /taxonomy, caption revision hash, vector hand-off

| File | Status | Notes |
|---|---|---|
| `backend/app/core/taxonomy/brandbridge_taxonomy.json` | PORTED AS IS | Byte-identical; taxonomy `1.1-draft`, 211 terms |
| `backend/app/schemas/taxonomy.py` | PORTED AS IS | |
| `backend/app/core/output01_inputs.py` | PORTED, then ADAPTED in G2 | `source_input_revision_v1`; `prepare_input` makes `experiments/` importable first |
| `backend/app/core/output01_preprocessing.json` | PORTED AS IS | SHA-256 pinned by `output01_inputs.py` |
| `backend/app/services/content_vectors.py` | PORTED AS IS | |
| `backend/app/core/taxonomy/__init__.py` | ADAPTED | No taxonomy table: docstring updated; `seed_rows()` replaced by `term_rows()` (the API shape) |
| `backend/app/services/taxonomy.py` | ADAPTED | Serves the JSON file; no repository, no "not seeded" error |
| `backend/app/api/v1/endpoints/taxonomy.py` | ADAPTED | Signed-in users; no database session, no 503 |
| `backend/app/api/v1/router.py` | +2 lines, as on Mohit's branch | |
| `backend/tests/unit/test_content_taxonomy.py` | ADAPTED from `test_content_taxonomy_storage.py` | Table tests became file/route tests |
| `taxonomy_repo.py`, `test_taxonomy_caption_finalization.py`, `test_taxonomy_training_database.py` | NOT PORTED | Taxonomy table / research and training schema |

## G2 — Output01/02/03 inference runtimes and experiments packages

| File | Status | Notes |
|---|---|---|
| `backend/app/ml/inference/output01.py`, `output01_ac_selection.json`, `output02_03.py`, `output02_03_assets.py`, `output02_03_selection.json`, `output02_03_worker.py` | PORTED AS IS | |
| `backend/app/schemas/output01_ac.py`, `output02_03.py`, `backend/app/services/output01_inference.py` | PORTED AS IS | |
| `experiments/output_01/portable/brandbridge_output01/`, `experiments/output_01/portable_v13/brandbridge_output01_v13/`, `experiments/output_02/brandbridge_output02/`, `experiments/output_03/brandbridge_output03/` | PORTED AS IS (runtime files) | Every file the selection locks pin by SHA-256, every module the runtimes or tests import, and nothing else; the unused training / evaluation / CLI files are listed under "Not ported" below |
| `experiments/output_01/configs/preprocessing_v1.json`, `experiments/output_01/taxonomies/user_taxonomy_v1_0.json`, `experiments/output_02/configs/method_01.yaml`, `experiments/output_03/configs/method_01.yaml`, `method_01_round1.yaml`, `backend/requirements-output01-ac.txt` | PORTED AS IS | |
| `backend/app/ml/inference/output01_ac_assets.py` | ADAPTED | Encoder pin checked against `app.core.content_policy`; `model_version(lock)` helper (G3) |
| `backend/app/ml/inference/output01_ac_runtime.py` | ADAPTED | Makes `experiments/` importable at load; checks the frozen encoder's `MODEL_ID`/`REVISION` against `content_policy` |
| `backend/app/ml/inference/repository_path.py` | NEW | Appends the repository root to `sys.path` when a model loads |
| `backend/tests/unit/test_output01_ac_runtime.py` | ADAPTED | `app.` imports; numpy removed from the forbidden startup imports; sample-provenance test not ported |
| `backend/tests/unit/test_output02_03_runtime.py` | ADAPTED | Two after-sync shadow-hook tests not ported |
| `backend/tests/unit/test_output02_commercial.py` | ADAPTED | Two Colab training-bundle tests not ported (need `scripts/run_output02.py`) |
| `backend/tests/unit/test_output03_language.py` | ADAPTED | Five training-data-loader tests not ported (see the note below) |
| `backend/tests/unit/test_output01_input_revision.py` | PORTED AS IS | |
| `backend/tests/unit/conftest.py`, `backend/tests/unit/test_output_runtime_pins.py` | NEW | Makes `experiments/` importable for tests and skips the three ML-fixture files when torch / pyarrow are missing (CI); encoder pin and source-hash checks, real-bundle checks when the bundle paths are set |

**Encoder (what Mohit's code used):** `embedding_runtime.py` already pins
`MODEL_ID = "intfloat/multilingual-e5-small"`, `REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"`,
and `output01_ac_selection.json` has `encoder_revision` `fd1525a9…`, the same as
`app.core.content_policy`. Both files are hash-pinned, so they stay as is and the app code checks them.

**Output03 training-data loader:** `experiments/output_03/brandbridge_output03/data.py` (ported as
is; it is SHA-256 pinned in `output02_03_selection.json`) keeps an import of
`tools/commercial_intent_labelling`, which is **not ported** (it pulls in the shadow config,
`experiments/output_01/step1` and a research-database reader). The runtime path never loads it:
every other Output03 module (including `inference.py`, `rules.py`, `text.py`, `features.py` and
`workflow.py`, which loads `data.py` only inside its training functions) imports without it.

**Not ported (G2):** `category_*`, `colab_batch/`, `colab_readiness/`; `portable_v11`/`v12`,
`annotation_v11`, `label_repair`, `step1`–`step8`, `output_04`, `scripts/run_output0*.py`;
`tools/`; the step/v11/v12/annotation/label-repair/viewer/shadow-cache/output04/label-import
tests and `test_output01_aligned_selection.py` (imports the v12 ablation test).
Also not ported (unused by the runtimes and the tests; checked by running the unit and integration
tests and a real-model worker run without them): 22 training / evaluation / CLI modules of
`portable/brandbridge_output01/` (`embeddings`, `head_*`, `inference_*`, `test_*`, `val_*` except
`val_io`), 14 of `portable_v13/brandbridge_output01_v13/` (`UPSTREAM*.json`, `ablation`,
`aligned_workflow`, `comparison`, `head_baselines`, `head_cli`, `head_metrics`, `head_predict`,
`head_training`, `intent_diagnostics`, `per_head`, `workflow`), `output_02/brandbridge_output02/label_import.py`
and `experiments/output_02/requirements.txt` (the Output02 environment comes from the model
release's `pip_freeze.txt`).

## G3 — worker

| File | Status | Notes |
|---|---|---|
| `scripts/content_understanding.py` (repository root), `app/services/output01_shadow.py`, `output02_03_shadow.py`, `output01_storage.py`, `output02_03_storage.py` | ADAPTED into `backend/app/services/content_worker.py` | See below |
| `backend/app/repositories/content_worker_repo.py` | NEW | Runnable models, creators, post platforms, current rows, current query vectors |
| `backend/app/core/config.py` | +1 setting | `CONTENT_STORE_POST_VECTORS` (default true) |
| `backend/tests/unit/test_content_worker.py`, `backend/tests/integration/test_content_worker_pg.py`, `backend/tests/support/content_worker_stubs.py` | NEW | Stub runtimes; no bundles needed |

What changed against Mohit's worker:

- Writes go only through `ContentStorageService` (taxonomy ids from `app.core.taxonomy`); no
  job table, snapshot table or separate prediction tables.
- Work queue: `ContentIntelligenceRepository.items_without_prediction` plus a comparison of
  `source_input_revision_v1` (hex) with the stored `input_hash`; FAILED rows are retried only
  with `retry_failed`.
- Models: the candidate/active `model_versions` rows whose `model_version` equals the staged
  runtime's identity. Output02 needs the Output01 model in the same run.
- Output02 vector: same-run hand-off from Output01, else the stored query vector of the same caption
  revision, else re-encoding with the Output01 encoder (Mohit's research-corpus fallback dropped);
  `dependency_prediction_id` is that Output01 row.
- The run holds the shared worker advisory lock; commits per batch; after each creator
  `ContentSignalsService.refresh_creator`.
- Not ported: his `--database-url` "dev URL" guard and scope/exclusion policy file, the after-sync
  hook, the research-cache reuse (`OUTPUT01_VERIFIED_CACHE_ROOT`), the review-queue population
  (the review sample is now the query `review_sample`).
- Gated Output01 rows are stored with `decided_by = GATE_DEFAULT` (the 0015 value for gate defaults).

## G4 — content-analysis endpoint, frontend card, review CSV loop

| File | Status | Notes |
|---|---|---|
| `backend/app/api/v1/endpoints/creators.py` (+route) | ADAPTED | `GET /creators/{id}/content-analysis`; same owner rule as Mohit's (creator role, 404, 403) |
| `backend/app/services/creator_content_analysis.py`, `backend/app/schemas/content_analysis.py` | ADAPTED from his `content_aggregate.read` / `schemas/content_analysis.py` | Reads `content_analysis["output01"]`; status pending/ready/stale/disabled; models with status; `usable_for_matching`; no snapshot table, no model load |
| `backend/app/core/config.py` | +1 setting | `CONTENT_ANALYSIS_ENABLED` (default true) replaces his `CONTENT_AGGREGATES_ENABLED` |
| `frontend/src/types/taxonomy.ts`, `frontend/src/services/Taxonomy/taxonomyService.ts` | PORTED AS IS | |
| `frontend/src/pages/dashboard/creator-setup/profile/ContentPage.tsx`, `services/Creators/creatorService.ts`, `mocks/handlers.ts` (taxonomy mock) | PORTED AS IS (his hunks) | Card shown when `VITE_CONTENT_ANALYSIS_ENABLED=true` |
| `CreatorModelSummary.tsx` / `.module.scss`, `frontend/src/types/creatorAnalysis.ts`, `i18n/en.ts` keys, content-analysis MSW mock, `frontend/src/vite-env.d.ts` | ADAPTED | 0015 summary shape; "Preview from models under review" while any model is a candidate; shares via the existing `ShareBar` |
| `frontend/tests/creatorModelSummary.test.tsx` | ADAPTED | |
| `scripts/output01_review.py` | ADAPTED into `backend/app/services/content_review.py` + `backend/scripts/output01_review.py` | Sample = `review_sample` query; import writes `record_label(source="REVIEWER", input_hash=<CSV revision>)`; rows whose caption changed are refused; files only under `.local/review/`, never overwritten, formula-safe |

"Stale" (`stale_reasons`, hashes only): `new_posts` (an Instagram/YouTube post without a current
Output01 row), `waiting_for_reprocessing` (a post's `source_input_revision_v1` differs from its
current Output01 row's `input_hash`), `correction_not_applied` (otherwise the stored digest differs
from the current predictions and labels). Bluesky posts never count as new.

## G5 — CLI, model registration, cluster encoder, model download

All NEW on this branch (Mohit's `scripts/content_understanding.py` CLI, `upgrade_supabase.py`,
`content_storage_copy.py` and his prune code are not ported; 0015 and `content_retention.py`
replace them):

| File | What it does |
|---|---|
| `backend/scripts/content_intelligence.py` | `register-models`, `worker`, `refresh-summaries`, `build-clusters --role passage\|query`, `prune --older-than 90d [--apply]` (READ COMMITTED, dry run first, typed confirmation on a terminal, refused while a worker holds the lock) |
| `backend/app/services/content_models.py` | Registration rows from the selection locks and verified bundles; idempotent; `artifact_path` never carries a query string / SAS |
| `backend/app/ml/inference/content_encoder.py` | `PinnedContentEncoder`: subclass of Mayank's `E5SearchEncoder` (his file unchanged); revision from `encoder_reference.json`, `model.safetensors` checked against `1a55775f…98477` |
| `backend/scripts/fetch_models.py` | Downloads `<release>/` from Azure Blob Storage (stdlib REST + read-only SAS from `BRANDBRIDGE_MODELS_ACCOUNT`, `BRANDBRIDGE_MODELS_CONTAINER`, `BRANDBRIDGE_MODELS_SAS`), verifies `SHA256SUMS`, never overwrites a release; not run yet |
| `.gitignore` | `+*.safetensors` (`/.local/`, `*.pt`, `*.joblib` were already there) |

Registration facts: `validation_status = not_human_reviewed` for all three; `trained_at` from the
timestamp in the Output02/03 version strings; Output01's release name carries no date, so
`register-models` refuses Output01 without `--trained-at-01 YYYY-MM-DD` (the date comes from Mohit;
no file-time guess); `taxonomy_version = 1.1-draft` (the model's own v1.0 kept in metrics);
Output01's 47 suppressed subject tags as `unavailable_label_ids`; Output03 records no encoder (it
uses none); Output02 records the Output01 encoder (it reads Output01's query vector).

## Output01 → app category crosswalk (Phase 3)

`backend/app/ml/content/output01_crosswalk.json` (taxonomy `1.1-draft`), filled from
`docs/taxonomy_audit/crosswalk.csv` source M01 (the app catalog); the 140 app-id rows of all sources
(M01–M07, B10–B12, D01–D09) agree with M01. Test: `backend/tests/unit/test_output01_crosswalk.py`.
Ported audit docs: `TAXONOMY_AUDIT.md`, `CHANGELOG_v1_1.md`, `crosswalk.csv`,
`crosswalk_brand_product.csv` (category vocabularies only: brand verticals, industries, product and
restricted-product types with aggregate counts; no brand, creator or post data), `id_renames.csv`,
`v2_backlog.md`. Not ported: `label_inventory.csv`, `label_evidence.csv`, the duplicate taxonomy JSON.

Open items (also in [ARCHITECTURE.md](ARCHITECTURE.md#open-items)):

- (a) No app id yet for `music_and_dance`, `comedy`, `film_and_tv`, `spirituality_and_motivation`
  and `other`: these creators still match through clusters but get no structured category signal.
- (b) `education_and_finance` maps to both `education` and `finance`, so education-only creators
  also count for finance campaigns (and the reverse).
- (c) Gaming exists only as the subcategory `other__gaming`; `other` maps to `[]` because the
  catch-all category would otherwise count every "other" post as gaming. A later
  subcategory-level crosswalk (`other__gaming` → `gaming`, only above a confidence threshold)
  could restore the gaming signal.
- (d) Mohit to confirm the mapping.

## Not ported, by design

| What on Mohit's branch | Why |
|---|---|
| Alembic revisions `cu_0001`…`cu_0003`, the research migrations and research schema | Replaced by the single `0015_content_intelligence` (3 tables + main's tables extended); see ADR 008 |
| Models / repositories for `content_model_versions`, `taxonomy_terms`, `creator_content_snapshots`, `content_processing_jobs` and the three separate prediction tables | Main's `model_versions` is the registry; the taxonomy is a file; the summary lives in `creator_profiles.content_analysis`; the queue is a query; one predictions table keyed by `output_type` |
| History / prune triggers and functions, his prune code, `content_storage_copy.py`, `upgrade_supabase.py` | 0015's history guard, `ContentRetentionService` and the guarded SQL in `docs/content_intelligence/sql/` replace them |
| The adapters' after-sync hook (`output01_shadow.after_sync`, `output02_03_shadow.after_account_sync`) | The worker runs as a separate process over the queue; adapters keep writing only their own tables |
| `tools/output01_viewer/`, `tools/commercial_intent_labelling/` | Local research tools (the labelling tool reads a research database) |
| `category_*`, `colab_batch/`, `colab_readiness/`, `portable_v11`/`v12`, `annotation_v11`, `label_repair`, `step1`–`step8`, `output_04`, `scripts/run_output0*.py` | Training history and other experiments; the runtimes use only `portable` and `portable_v13` |
| `docs/taxonomy_audit/label_inventory.csv`, `label_evidence.csv`, `brandbridge_taxonomy_v1_1.draft.json` | Data-derived counts and free text / local validation evidence / a duplicate of the taxonomy file |
| His `docs/ml/` pages | Not reviewed for this PR; the models are described in [../ml/content-models.md](../ml/content-models.md). They can be ported later if wanted. |
| His edits to `search.py`, `opportunity.py`, `search_repo.py`, `search_encoder.py` (lazy numpy, merge `128ac8b`) | Mayank's files stay identical to `main` |

## The 21 Nov lessons applied

- `test_output01_ac_runtime.py` is ported with `numpy` removed from the forbidden startup imports;
  torch, transformers, sklearn, pyarrow and `experiments` stay forbidden (the app still starts
  without them).
- The Output01 runtime is checked against `app.core.content_policy` (`ENCODER_NAME`,
  `ENCODER_REVISION = fd1525a9…`); his code already used this revision.
- Cascades, SET NULL and retention (`cu_0002`, `cu_0003`) come from 0015 and
  `app/services/content_retention.py`, not from his revisions.
- No lazy-numpy edits were re-added to Mayank's files.

## Gaps between the older branch and the agreed design, and how they were filled

| Gap | Filled on this branch by |
|---|---|
| `experiments/` was importable only when running from the repository root | `app/ml/inference/repository_path.py`, called by the runtimes and the unit `conftest.py` |
| No single write path; labels stored as display names in places | `ContentStorageService` with taxonomy ids; Output02/03 names mapped once with `taxonomy.to_id` |
| Worker tied to a job table and a scope file | Queue query + caption-revision comparison; models chosen by full `model_version` |
| A candidate summary could reach matching | `usable_for_matching` / `ContentSignalsService.matching_summary` |
| Staleness only by digest | `stale_reasons`: `new_posts`, `waiting_for_reprocessing`, `correction_not_applied` |
| Taxonomy served from a seeded table | `GET /api/v1/taxonomy` from the JSON file |
| Cluster encoder revision came from a folder name | `PinnedContentEncoder` (revision from `encoder_reference.json`, weights hash checked) |
| No model registration or release download | `register-models` (`content_models.py`) and `scripts/fetch_models.py` |
| Worker environment unpinned for Output01 (backend venv had torch 2.15 / transformers 4.57) | `.local/venvs/output01` from `backend/requirements-worker.txt` (Python 3.12.16, torch 2.6.0, transformers 4.48.3) |
| Output01 training date not recorded in the bundle | `--trained-at-01` required; upper bound from git recorded with its source until Mohit confirms |
| ML-fixture tests failed to import where torch / pyarrow are absent (CI) | `tests/unit/conftest.py` leaves them out and says so in the pytest header |

Decisions taken while porting (gated rows, taxonomy version, platforms, the Output02 band rule, the
two encoder environments) and every open item are in [ARCHITECTURE.md](ARCHITECTURE.md).
