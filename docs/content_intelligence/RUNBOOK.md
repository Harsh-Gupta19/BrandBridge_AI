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

The container is `models` (one storage account, private: no anonymous access). Each release is
its own folder and is **never changed after upload**: a new model is a new folder. Upload one:

```bash
az storage blob upload-batch --auth-mode login --account-name <account> -d models \
  --destination-path brandbridge_models_2026-11-21 -s .local/models/brandbridge_models_2026-11-21
```

Fetch and verify (settings only from the environment, never arguments; values are never printed):

```bash
python -m scripts.fetch_models brandbridge_models_2026-11-21 [--cache-dir DIR]
```

| Setting | Meaning |
|---|---|
| `BRANDBRIDGE_MODELS_ACCOUNT` | storage account name (required) |
| `BRANDBRIDGE_MODELS_CONTAINER` | `models` (required) |
| `BRANDBRIDGE_MODELS_SAS` | set → SAS mode (local testing, standard library); unset → managed identity (`DefaultAzureCredential`, the Azure job) |
| `MODEL_CACHE_DIR` | where releases land, default `/tmp/models` (locally e.g. `../.local/models`) |
| `AZURE_CLIENT_ID` | only for a user-assigned identity; not needed with the job's system identity |

It fails closed (exit 1, nothing kept): the blob list must match `SHA256SUMS` exactly (no missing
and no extra file) and every file must hash to its listed value. Files are streamed and hashed
on the way into a hidden partial folder that is renamed only when everything verified. A file
whose transfer drops (an error, a read shorter than `Content-Length`, or a wrong hash) is fetched
again, at most 3 times per file (`"retries"` in the report); then the run fails. A cached
copy that verifies completely is not downloaded again (`"cache": "hit"`); one that does not is
deleted and downloaded again. It prints one JSON line (`stage`, `status`, `auth`, `cache`,
`files`, `bytes`, `seconds`, `paths`); errors name the reason (e.g. `Release … not found`,
`Checksum mismatch: <file>`, `Blob request failed (HTTP 403)`) and never a URL, token or SAS.
Each runtime also checks its bundle against the SHA-256 pins in
`app/ml/inference/output01_ac_selection.json` / `output02_03_selection.json` before loading.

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

A run is requested by the server when a creator connects an account (the imported posts) and when
they save any "Your profile" section (`CreatorService._save` →
`CreatorContentAnalysisService.queue`), as long as some post has no current prediction. The save
also re-encodes the creator's search vector after the response (`search_refresh.refresh_creator`;
discoverable creators only). In addition, when a creator reaches **What you create** (after "Save
and continue" on the first-sync step) and their summary is pending or stale, the page calls
`POST /creators/{id}/content-analysis/run`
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
- After each completed run the watch rebuilds that creator's content clusters
  (`creator_content_clusters`) from the post vectors the run just stored in
  `content_item_embeddings` (role `CONTENT_CLUSTER_ROLE`, default `query`), so no extra encoding is
  needed. A cluster failure is logged and counted in the tick's `clusters`; the request still
  closes as `completed`. `build-clusters --all` stays available for a full rebuild.
- One watcher answers the queue at a time (exclusive advisory lock per tick); a second one logs
  `"skipped": "another_watcher"` and takes nothing.
- `python -m scripts.content_intelligence queue-count [--split test]` prints the number of open
  requests the watch would take. It runs one COUNT query and imports no model runtime.

### Azure: scheduled job (`backend/Dockerfile.worker`, `backend/scripts/worker_job.sh`)

The worker runs as an Azure Container Apps **scheduled Job** (cron `*/5 * * * *`, 1 CPU, 2 GiB),
never in the API image (`backend/Dockerfile` stays model-free). **The worker image has no model
file either**: each run that has work downloads the release from Blob Storage (section 1).

Build from the repository root with the release in `.local/models/<release>/` (read at build time
only):

```bash
docker build -f backend/Dockerfile.worker \
  --build-arg MODEL_RELEASE=brandbridge_models_2026-11-21 -t brandbridge-worker:<tag> .
```

The build installs CPU-only torch, the worker environment (`requirements-worker.txt`, with
`azure-identity` and `azure-storage-blob`) and the Output02 / Output03 interpreters
(`/opt/output02`, `/opt/output03`) from the release's lock files. It fails if any `nvidia-*`
package is installed, if a pinned experiment source differs (`scripts.check_source_pins`) or if
Output03's packages do not pass `pip check`. A separate `model-check` stage, never part of the
final image, verifies the local release against `SHA256SUMS` and starts both Output02/03
subprocesses, which must answer "ready". The final image only keeps that stage's result,
`/app/build-checks/model-check.json`.

Each run of `worker_job.sh` logs one JSON line per stage:

1. `queue_count`: `queue-count`; **0 → exit 0, nothing downloaded**.
2. `download`: `scripts.fetch_models $MODEL_RELEASE` into `MODEL_CACHE_DIR` (`/tmp/models`, the
   container's own disk), with `seconds` and `bytes`; any verification failure → exit 1.
3. `env`: export the `OUTPUT0x_*` paths from the cache.
4. `worker`: `exec … worker --watch --once $WATCH_ARGS`.

Job settings:

| Setting | Value |
|---|---|
| `DATABASE_URL` | secret (Key Vault reference) |
| `MODEL_RELEASE` | e.g. `brandbridge_models_2026-11-21` (the image's default is the release it was built with) |
| `BRANDBRIDGE_MODELS_ACCOUNT`, `BRANDBRIDGE_MODELS_CONTAINER` | storage account name, `models` |
| `WATCH_ARGS` | e.g. `--split test --max-creators 20` while the models are under evaluation |
| `BRANDBRIDGE_MODELS_SAS` | **never in Azure**: the job uses its managed identity |

**Managed identity setup** (once per job). Give the job a system-assigned identity and let it
read blobs on the storage account. Role assignments take a few minutes to apply.

```bash
az containerapp job create -n brandbridge-worker -g <rg> --environment <aca-env> \
  --trigger-type Schedule --cron-expression "*/5 * * * *" \
  --replica-timeout 1800 --replica-retry-limit 0 --parallelism 1 --replica-completion-count 1 \
  --image <registry>/brandbridge-worker:<tag> --cpu 1 --memory 2Gi --mi-system-assigned \
  --secrets database-url=<value or keyvaultref:…> \
  --env-vars DATABASE_URL=secretref:database-url MODEL_RELEASE=brandbridge_models_2026-11-21 \
             BRANDBRIDGE_MODELS_ACCOUNT=<account> BRANDBRIDGE_MODELS_CONTAINER=models \
             WATCH_ARGS="--split test --max-creators 20"
# existing job instead: az containerapp job identity assign -n brandbridge-worker -g <rg> --system-assigned

principal=$(az containerapp job show -n brandbridge-worker -g <rg> --query identity.principalId -o tsv)
scope=$(az storage account show -n <account> -g <rg> --query id -o tsv)
az role assignment create --assignee-object-id "$principal" --assignee-principal-type ServicePrincipal \
  --role "Storage Blob Data Reader" --scope "$scope"
```

Check one run with `az containerapp job start -n brandbridge-worker -g <rg>`, then read the
execution's logs: an `HTTP 403` in the `download` line means the role is missing or not applied
yet.

**Local testing with a SAS.** Create a read + list SAS for the `models` container (short expiry),
keep it in your shell only, and pass the names to Docker without values (`-e NAME` copies the
variable from your shell). Use a local database only:

```bash
export BRANDBRIDGE_MODELS_ACCOUNT=<account> BRANDBRIDGE_MODELS_CONTAINER=models
export BRANDBRIDGE_MODELS_SAS='<sas>' MODEL_RELEASE=brandbridge_models_2026-11-21
docker run --rm --memory 2g --cpus 1 \
  -e DATABASE_URL=postgresql+psycopg://<user>:<password>@host.docker.internal:<port>/<db> \
  -e BRANDBRIDGE_MODELS_ACCOUNT -e BRANDBRIDGE_MODELS_CONTAINER -e BRANDBRIDGE_MODELS_SAS \
  -e MODEL_RELEASE -e WATCH_ARGS="--split test" brandbridge-worker:<tag>
```

**A new model release** is a new folder in the container (upload it, never overwrite one) and a
new `MODEL_RELEASE` on the job. A release whose bundles or lock files change also needs the
matching pins (`output01_ac_selection.json`, `output02_03_selection.json`) and Output02/03
environments, so it ships with a new image built with `--build-arg MODEL_RELEASE=<new>`. The
runtimes refuse a bundle that does not match their pins, so a mismatched pair fails, never runs.

**Rollback:** set `MODEL_RELEASE` back to the previous folder, which is still in the container
(and, if the image changed too, redeploy the previous image tag). No data changes: predictions
record the model version they came from.

Local measurements (Docker Desktop, `--memory 2g --cpus 1`, a copy of the work database):

| Check | Result |
|---|---|
| Empty queue | exit 0 after 3.7–5.6 s (5.9–7.8 s with container start); **no download** |
| One request, 23 posts, empty cache | download 500 MB in 497 s (this test link, about 1 MB/s; same-region Blob is far faster), then completed in 58 s |
| One request, 230 posts | completed in 130 s; peak memory 1.53 GiB (the 23-post run peaked at 1.72 GiB); the download itself stays under 40 MiB |
| Cached copy (`MODEL_CACHE_DIR` on a volume) | `"cache": "hit"`, verified in 1.8 s, 0 bytes; request completed in 28 s |
| Two containers at once | both downloaded; one completed the request, the other found it closed and exited 0 |
| Wrong `MODEL_RELEASE` | exit 1: `Release … not found: no blobs under …/`; the worker never starts |
| Bad SAS | exit 1: `Blob request failed (HTTP 403).`; nothing of the SAS in the log |
| Damaged transfer | one run hit a checksum mismatch on a good blob (a dropped connection on the test link); each file is now fetched up to 3 times (`"retries"`) and the run still fails closed after that |
| Image | 6.3 GB as reported by Docker (no model file): worker env 2.4 GB, Output02 1.6 GB, Output03 0.47 GB |

The two-container case costs one extra download for the run that loses the lock; with
same-region Blob that is seconds. A job execution needs room for the release on its disk
(about 0.5 GB under `/tmp/models`).

Precompute every test-split creator in one batch (no run requests needed), from the worker image
after `fetch_models` with the `OUTPUT0x_*` paths exported as in `worker_job.sh`:

```bash
python -m scripts.creator_splits export --split test --output /tmp/test_ids.txt
python -m scripts.content_intelligence worker $(sed 's/^/--creator /' /tmp/test_ids.txt)
```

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
