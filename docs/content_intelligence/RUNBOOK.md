# Content intelligence — runbook

How to get the models, set up the environments, and run the next stages after this branch is merged.
Commands run from `backend/` unless stated. Settings are named by key only; values never go into
the repository. Models are never retrained: "running a model" means inference with Mohit's
unchanged bundles.

## 1. Model releases (Azure Blob Storage)

Model bundles and weights are never committed (`.gitignore`: `/.local/`, `*.safetensors`, `*.pt`,
`*.joblib`). A release is a folder in a blob container:

```text
<release>/                         e.g. brandbridge_models_2026-11-21
  README.md
  SHA256SUMS                       "<sha256>  <relative path>" for every file
  output01/bundle/                 OUTPUT01_BUNDLE_DIR (bundle.json, manifest.json, models/epoch_*.pt, ...)
  output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98/   OUTPUT01_ENCODER_DIR
  output02/bundle/                 OUTPUT02_BUNDLE_DIR
  output02/python/                 pip_freeze.txt, execution_sources.json (Output02 environment)
  output03/bundle/                 OUTPUT03_BUNDLE_DIR (includes requirements.lock.txt)
```

Fetch and verify (credentials only from the environment: `BRANDBRIDGE_MODELS_ACCOUNT`,
`BRANDBRIDGE_MODELS_CONTAINER`, `BRANDBRIDGE_MODELS_SAS`, a read/list-only SAS):

```bash
python -m scripts.fetch_models brandbridge_models_2026-11-21
```

It downloads into a hidden temporary folder, requires every file to be listed in `SHA256SUMS` with
a matching hash and every listed file to be present, then renames the folder to
`.local/models/<release>/`. An existing release folder is never overwritten; a mismatch keeps
nothing. It prints the `OUTPUT0x_*_DIR` paths. Each runtime also checks its bundle against the
SHA-256 pins in `app/ml/inference/output01_ac_selection.json` / `output02_03_selection.json` before
loading. Not yet run against Azure (open item).

## 2. Environments

| Environment | Python | Packages | Used for |
|---|---|---|---|
| `backend/.venv` | project default | `requirements-dev.txt` (+ `requirements-ml.txt` for `build-clusters`) | API, tests, `register-models`, `refresh-summaries`, `build-clusters`, `prune` |
| `.local/venvs/output01` | 3.12.16 | `backend/requirements-worker.txt` (= `requirements.txt` + `requirements-output01-ac.txt`, resolved and frozen: torch 2.6.0, transformers 4.48.3, tokenizers 0.21.0) | the worker, with Output01 in-process |
| `.local/venvs/output02` | 3.12.16 | `<release>/output02/python/pip_freeze.txt` | `OUTPUT02_PYTHON` (subprocess) |
| `.local/venvs/output03` | 3.12.16 | `<release>/output03/bundle/requirements.lock.txt` | `OUTPUT03_PYTHON` (subprocess) |

Create them with [uv](https://docs.astral.sh/uv/) from the repository root:

```bash
uv python install 3.12.16
uv venv --python 3.12.16 .local/venvs/output01
uv pip sync --python .local/venvs/output01/bin/python backend/requirements-worker.txt
uv venv --python 3.12.16 .local/venvs/output02
uv pip install --python .local/venvs/output02/bin/python -r .local/models/<release>/output02/python/pip_freeze.txt
uv venv --python 3.12.16 .local/venvs/output03
uv pip install --python .local/venvs/output03/bin/python -r .local/models/<release>/output03/bundle/requirements.lock.txt
```

`.local/runtime.env` (git-ignored, paths only; load with `set -a; source ../.local/runtime.env; set +a`):

| Key | Value |
|---|---|
| `OUTPUT01_BUNDLE_DIR` | absolute path of `<release>/output01/bundle` |
| `OUTPUT01_ENCODER_DIR` | absolute path of `<release>/output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98` |
| `OUTPUT02_BUNDLE_DIR`, `OUTPUT02_PYTHON` | `<release>/output02/bundle`, `.local/venvs/output02/bin/python` |
| `OUTPUT03_BUNDLE_DIR`, `OUTPUT03_PYTHON` | `<release>/output03/bundle`, `.local/venvs/output03/bin/python` |
| `CONTENT_STORE_POST_VECTORS` | `true` locally; decided per environment in Prompt 3 |

`DATABASE_URL` comes from the usual app settings and is never printed.

## 3. The next stages (after the PR is merged)

| Stage | Where | What |
|---|---|---|
| Prompt 2 | `main` → Supabase | Apply 0015 with the guarded SQL (`docs/content_intelligence/sql/0015_upgrade.sql`, then `0015_verify.sql`: 16 checks). Take a Supabase backup / confirm Point-in-Time Recovery first. Also run the search-vector check: `SELECT encoder_revision, count(*)` on `creator_representations`, `brand_representations`, `campaign_representations`. |
| Prompt 3 | Supabase + worker | Size check (predictions and, if stored, post vectors; decide `CONTENT_STORE_POST_VECTORS`). `register-models --trained-at-01 <Mohit's date, else the upper bound with its source>`. Worker dry run on one creator, then all creators in batches (resumable). Complete the parity check first. Export `review_sample(<Output01>, below=0.6, limit=100)` plus 100 random completed posts with `scripts.output01_review export`; after the human check, import the corrections, write a validation report, and only after approval activate Output01 and Output03 (`status='active'`, `is_active`, `approved_at`, `approved_by`, `validation_report_uri`, `activated_at`). Output02 stays candidate until a human-reviewed reference exists. Then `refresh-summaries --all --dry-run`, check the count, run `refresh-summaries --all` and report `sufficient_support`. |
| Prompt 4 | Local experiment, then Supabase | Choose the cluster role on the pair labels: build clusters with `--role passage` and `--role query`, encode each campaign once as `query:`, compare ROC-AUC and NDCG@5; choose `query` if within 0.01 AUC of passage (no re-encoding), else `passage`. Then `build-clusters --role <chosen> --all` (every creator with a current prediction from the active models; `--dry-run` first). |
| Prompt 5 | Mayank's search files | Add the summary's content areas and top subject tags (names from the taxonomy, only with `sufficient_support`) to the creator search text, use cluster exemplars instead of recent captions, bump the recipe, rebuild creator vectors once. Two-level matching starts here. |

### After activation (every time a content model is made active)

Matching reads summaries and clusters only when **all** content models are active (Matching v3.1,
`ContentSignalsService.matching_summary`). After an activation, in this order:

1. `python -m scripts.content_intelligence refresh-summaries --all --dry-run`, check the count, then
   `refresh-summaries --all`. This fills `intent_shares` / `intent_posts` (Phase 6b) in every
   summary: summaries written before Phase 6b have no intent and count as missing until refreshed.
2. `build-clusters --role <chosen> --all` (`--dry-run` first): clusters and their engagement.
3. Regenerate matches (Discover `POST /recommendations/generate` per campaign, Opportunities
   refresh), so every stored score is computed with the active models.

## 3a. Run on continue (worker `--watch`)

When a creator reaches **What you create** (after "Save and continue" on the first-sync step) and
their summary is pending or stale, the page calls `POST /creators/{id}/content-analysis/run`
(owner only, idempotent). The API only records the request in
`creator_profiles.content_analysis["run_request"]` (no schema change) and answers `202 queued`,
or `200` with `up_to_date`, `no_posts` or `disabled`. The page polls
`GET /creators/{id}/content-analysis`, which now carries `run` (`requested_at`, `completed_at`,
`outcome`), and shows "Analysing your posts…" while the request is open.

A watching worker answers the requests. It runs on the worker environment (it never runs inside
the API image, which has no torch or models):

```bash
../.local/venvs/output01/bin/python -m scripts.content_intelligence worker --watch \
    [--split test] [--interval 10] [--max-creators 20] [--once]
```

- Models load once, on the first request, and stay loaded. Each tick takes up to `--max-creators`
  open requests, oldest first, runs Output01/02/03 for that creator (which also refreshes the
  summary) and closes the request with `completed`, `failed` (exception class only), `no_models`
  or `no_posts`. A request recorded again while the creator was being processed stays open.
- `--split test` (repeatable) answers only creators in those `ml_split` groups; other requests
  wait and are reported as `waiting_outside_split`. Use it while the models are under evaluation.
- A tick that fails (e.g. the database is unreachable) is logged and the watch goes on. Ctrl-C or
  SIGTERM stops it at once; an interrupted creator keeps its request open (at most one batch is
  lost) and is processed again on the next start.
- Clusters are not rebuilt by the watch (`build-clusters` needs the ML environment).
- Azure: run it as its own always-on service (e.g. a Container App, about 2 GB memory), not in the
  API image.

## 4. Rollback

- **Code:** revert the merge commit; nothing outside the content tables depends on them.
- **Database, local:** `alembic downgrade 0014_search_representations` is refused while content data
  exists; prune / delete the content rows first in a throwaway database.
- **Supabase:** `docs/content_intelligence/sql/0015_rollback.sql` refuses while any content data
  exists. To retire a model instead of removing data: `status='retired'`, `retired_at=now()`
  (RESTRICT prevents deleting a model that has outputs).

## 5. Prune

```bash
python -m scripts.content_intelligence prune --older-than 90d            # dry run: counts only
python -m scripts.content_intelligence prune --older-than 90d --apply    # typed confirmation
```

Runs on a READ COMMITTED connection, shows the dry run first, and `--apply` needs an interactive
terminal and the exact text `prune <N> rows`. It removes non-current rows older than the cutoff
and rows of models retired before it; labelled rows and Output01 rows a kept Output02 row depends on
stay. It is refused while a worker holds the shared advisory lock.
