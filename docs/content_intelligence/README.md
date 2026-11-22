# Content intelligence (Output01, Output02, Output03)

Content intelligence reads each creator's connected posts with three models, stores the results
per post, summarises them per creator and builds the creator's content clusters for matching. The
models and their inference runtimes are Mohit's work (ported from `feature/mohit-work-2026-11-12`,
which serves as the reference and will be closed without merging; see
[PORTING_FROM_MOHIT_BRANCH.md](PORTING_FROM_MOHIT_BRANCH.md)). Models are never retrained here.

| Page | What it covers |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Data flow, tables, rules, encoder, clusters, scoring, open items |
| [RUNBOOK.md](RUNBOOK.md) | Model release and download, environments, the order of the next stages, rollback, prune |
| [TEST_REPORT.md](TEST_REPORT.md) | Commands, counts, the end-to-end run on freeze v2 |
| [PORTING_FROM_MOHIT_BRANCH.md](PORTING_FROM_MOHIT_BRANCH.md) | Every file taken from Mohit's branch, adapted or not ported |
| [../ml/content-models.md](../ml/content-models.md) | The three models: purpose, outputs, encoder, activation |
| [../matching/content-clusters-and-reciprocal-scoring.md](../matching/content-clusters-and-reciprocal-scoring.md) | Clusters and reciprocal scoring, built and still to build |
| [../decisions/008-lean-content-intelligence-storage.md](../decisions/008-lean-content-intelligence-storage.md) | Why three tables instead of eight |

Migration `0015_content_intelligence` comes straight after Mayank's `0014_search_representations`.
It is one linear revision, with a single Alembic head.

## Models (unchanged, never retrained here)

| Output | Predicts | Stored as `output_type` |
|---|---|---|
| Output01 | category, subcategory, subject tags, editorial format (up to 2), intent | `OUTPUT01` |
| Output02 | commercial intent class, confidence band, sponsored candidate, probabilities | `COMMERCIAL_INTENT` |
| Output03 | language group, script, ISO codes | `LANGUAGE` |

**Encoder:** `intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98`
(`app/core/content_policy.py`). It is the same pinned copy that search uses. Output01 encodes
captions with the `query:` prefix; search documents use `passage:`. The two roles give different
vectors, so every stored vector records its role.

## Storage

| Need | Where |
|---|---|
| Output01/02/03 results | `content_item_predictions`: one table, keyed by `output_type`. Each (post, output type, model version) has one current row, so a candidate model can run in shadow beside the active one. |
| Output02 needs the Output01 vector | `dependency_prediction_id`, set to NO ACTION |
| Post vectors | `content_item_embeddings`, with `embedding_role` (query or passage) and an HNSW index |
| A person's correction | `content_item_human_labels`: one field for one caption revision (`input_hash`). The newest current row wins. |
| Model registry | Main's `model_versions`, extended: `task`, `status`, approval gate, encoder and taxonomy columns. `model_version` widened to 512 characters. One active row per task. |
| Creator summary | `creator_profiles.content_analysis["output01"]`. It carries an input digest that shows when it is stale, and the keyword re-analysis on the setup screen keeps it. |
| Content areas for matching | `creator_content_clusters`: one row per Output01 category that passes `content_policy`. The centroid uses the pinned encoder, with its role recorded. |
| Work queue | A query: `items_without_prediction(model, output_type)` plus a caption-revision comparison. Writes are idempotent per `input_hash`. |
| Review queue | A query: `review_sample(model)` |
| Score inputs | `match_scores.components`. It records the values used, never snapshot ids. |
| Taxonomy | `backend/app/core/taxonomy/brandbridge_taxonomy.json` (`1.1-draft`, 211 terms); no table. Served by `GET /api/v1/taxonomy`. |

**Nothing is written to `creator_content_items`.** That is repository rule 5: only the adapters
write it. The only change there is `UNIQUE (id, creator_id)`, which the composite foreign keys
need.

**Self-reported profile fields are never overwritten.**

## Rules

- **Foreign keys:**
  - posts and creators: CASCADE;
  - model versions: RESTRICT (retire a model, don't delete it);
  - reviewers and approvers: SET NULL;
  - the Output02 → Output01 dependency: NO ACTION.
- **History:**
  - **UPDATE:** `content_history_guard` rejects every update except `is_current` going from true
    to false, plus SET NULL of `labelled_by` or `prediction_id` on labels.
  - **DELETE:** allowed, so cascades and retention work.
- **Matching reads active models only.** Experiments pass model ids explicitly. Output02 cannot be
  activated while `metrics.validation_status = 'not_human_reviewed'`, and every content model needs
  `approved_at` and `validation_report_uri` before it is activated. A creator summary computed from
  candidate models is shown to the creator but not used by matching
  (`ContentSignalsService.matching_summary`).
- **Retention:** `ContentRetentionService.prune` deletes:
  - rows that are not current and older than the cutoff;
  - rows of models retired before the cutoff.

  Rows a label points at, and Output01 rows a kept Output02 row depends on, always stay. It refuses
  to run while a worker holds the shared advisory lock.

## Settings (key names)

| Key | Default | Used by |
|---|---|---|
| `DATABASE_URL` | — | every command (never printed) |
| `CONTENT_STORE_POST_VECTORS` | `true` | worker: also store each post's Output01 query vector |
| `CONTENT_ANALYSIS_ENABLED` | `true` | `GET /creators/{id}/content-analysis` answers `disabled` when false |
| `OUTPUT01_BUNDLE_DIR`, `OUTPUT01_ENCODER_DIR` | — | Output01 runtime, `register-models`, `build-clusters` |
| `OUTPUT02_BUNDLE_DIR`, `OUTPUT02_PYTHON` | — | Output02 runtime (separate interpreter) |
| `OUTPUT03_BUNDLE_DIR`, `OUTPUT03_PYTHON` | — | Output03 runtime (separate interpreter) |
| `VITE_CONTENT_ANALYSIS_ENABLED` | off | frontend: show the model summary card on the content step |
| `BRANDBRIDGE_MODELS_ACCOUNT`, `BRANDBRIDGE_MODELS_CONTAINER`, `BRANDBRIDGE_MODELS_SAS` | — | `scripts/fetch_models.py` (Azure Blob Storage, read-only SAS) |

## Commands

From `backend/`, with the runtime paths loaded (`set -a; source ../.local/runtime.env; set +a`):

| Command | What it does |
|---|---|
| `python -m scripts.content_intelligence register-models --trained-at-01 <ISO date> [--trained-at-01-source <text>]` | Verifies the staged bundles and registers them as `candidate` rows in `model_versions`; idempotent. Output01 needs its training date (its release name carries none). |
| `../.local/venvs/output01/bin/python -m scripts.content_intelligence worker [--creator <id> ...] [--model-ids ...] [--retry-failed]` | Runs Output01/02/03 on posts that need it and refreshes each creator's summary |
| `python -m scripts.content_intelligence refresh-summaries (--creator <id> ... \| --all) [--model-ids ...] [--dry-run]` | Recomputes summaries (given models, or the active ones). `--all` selects only creators with a current prediction from those models; a creator with none keeps no summary (`no_predictions`). `--dry-run` reports what would be written |
| `python -m scripts.content_intelligence build-clusters --role passage\|query (--creator <id> ... \| --all) [--model-ids ...] [--dry-run]` | Rebuilds content clusters with the pinned encoder (needs `sentence-transformers`, `requirements-ml.txt`); same `--all` / `--dry-run` rules |
| `python -m scripts.content_intelligence prune --older-than 90d [--apply]` | Dry run of the history prune; `--apply` asks for a typed confirmation on a terminal |
| `python -m scripts.output01_review export --model-id <id> --csv ../.local/review/<file>.csv` / `import --csv … --reviewer-id <user id>` | Review CSV loop: corrections become `REVIEWER` labels for the exported caption revision |
| `python -m scripts.fetch_models <release>` | Downloads a model release from Azure Blob Storage into `.local/models/<release>/` and verifies `SHA256SUMS` |

Every command prints one JSON report. Environments, model download and the next stages:
[RUNBOOK.md](RUNBOOK.md).

### The worker

- **Queue:** posts with no current row for a registered model, plus posts whose caption revision
  (`source_input_revision_v1` of caption and hashtags) differs from the stored `input_hash`.
  FAILED rows are retried only with `--retry-failed`. A rerun repeats nothing.
- **Models:** the `candidate`/`active` rows of `model_versions` whose full `model_version` equals the
  staged runtime's identity.
- **Order per creator:** Output01 (Instagram and YouTube posts only), Output02 with the Output01
  vector from the same run (else the stored query vector of the same revision, else re-encoding),
  Output03, then the summary refresh.
- **Locking and commits:** holds the shared worker advisory lock for the whole run; commits per batch.

### API and screen

- `GET /api/v1/taxonomy` (signed-in users): the taxonomy terms (ids, names, parents).
- `GET /api/v1/creators/{id}/content-analysis` (the creator who owns the profile): `status`
  (`pending` / `ready` / `stale` / `disabled`), `stale_reasons` (`new_posts`,
  `waiting_for_reprocessing`, `correction_not_applied`), the summary, the models with their status
  and `usable_for_matching`. No model is loaded by the API.
- Creator setup, content step: `CreatorModelSummary` shows the summary with taxonomy names and a
  "Preview from models under review" note while any model is a candidate
  (`VITE_CONTENT_ANALYSIS_ENABLED=true`).

## Supabase

`sql/0015_upgrade.sql`, `sql/0015_verify.sql` (16 checks) and `sql/0015_rollback.sql`.

- **Upgrade:** guarded and run as one transaction, with RLS on the new tables. It stops if any
  content table from earlier designs already exists, or if more than one model version is active.
- **Rollback:** refuses while any content data exists.

The order of the Supabase and model stages is in [RUNBOOK.md](RUNBOOK.md).
