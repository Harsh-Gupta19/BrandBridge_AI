# Local creator text embeddings

This integration generates embeddings from **existing creator captions and biographies**.
It supports three independent encoders and provides a separate analyst review workflow.
It does not generate classification labels or synthetic captions. It reuses creator IDs,
post IDs and their provenance. It generates internal UUIDs only for configurations,
runs, jobs and vector chunks.

## Where the code lives

| Location | Responsibility |
|---|---|
| `backend/app/ml/embedding_models/base.py` | Lazy model loading, immutable revisions, exact-input validation and normalization |
| `backend/app/ml/embedding_models/bge_small_en.py` | BGE adapter and its query convention |
| `backend/app/ml/embedding_models/multilingual_e5_small.py` | Multilingual E5 adapter and passage/query prefixes |
| `backend/app/ml/embedding_models/qwen3_embedding_0_6b.py` | Qwen adapter, instruction queries and optional dimension reduction |
| `backend/app/ml/embedding_models/registry.py` | Model selection; add future adapters here |
| `backend/app/ml/embedding_worker/` | Source reading, chunking, resumable generation and run reports |
| `backend/app/ml/embedding_review/` | Exact retrieval, HTML/CSV review and judgment metrics |
| `backend/app/models/text_embedding.py` | SQLAlchemy database mappings, not ML inference |
| `backend/alembic/versions/0011_text_embeddings.py` | Additive migration after the installed bulk importer |

Files identify the adapter implementation; actual model identifiers and immutable
weight revisions belong in configuration records. Renaming files every time weights
change would make imports and maintenance harder. All three models share orchestration.
The worker and analyst commands are independent of the FastAPI request process.

## Encoders and vector widths

| CLI key | Hugging Face model | Default dimensions | Document input | Query input |
|---|---|---:|---|---|
| `bge` | `BAAI/bge-small-en-v1.5` | 384 | Original text | BGE retrieval instruction followed by query |
| `e5` | `intfloat/multilingual-e5-small` | 384 | `passage: ` followed by original text | `query: ` followed by query |
| `qwen` | `Qwen/Qwen3-Embedding-0.6B` | 1024 | Original text | `Instruct: <instruction>\nQuery:<query>` |

Qwen optionally accepts `--qwen-dimensions` from 32 through 1024, keeping the leading
components and normalizing again. BGE/E5 retain their native widths. BGE is an English
encoder; compare it with the multilingual models on your actual multilingual data.
No model silently forces Qwen to 384 dimensions.

References: [BGE model card](https://huggingface.co/BAAI/bge-small-en-v1.5),
[E5 model card](https://huggingface.co/intfloat/multilingual-e5-small),
[Qwen model card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B),
[pgvector dimension storage and indexing](https://github.com/pgvector/pgvector).

## Database design

Migration `0011_text_embeddings` creates four tables:

- `embedding_configurations`: resolved model revision, dimensions, prefixes, tokenizer
  budget, normalization, reduction, dtype, processing version and inference package
  versions. A SHA-256 fingerprint identifies this configuration.
- `embedding_runs`: operator name, runtime device, batching/source options, timestamps,
  state and counters. The operator is self-reported, not an authenticated account.
- `embedding_jobs`: one configuration/source-text-hash job, source IDs, provenance,
  attempts, errors and completion status.
- `text_embeddings`: one chunk per job, original substring, exact model input,
  character offsets, token count, split flag and a dimension-flexible pgvector value.

`text_embeddings.embedding` is `vector`, without a fixed `(384)` typmod. Constraints
require each stored vector's width to match its configuration. Composite foreign keys
prevent a vector from referring to a job in another configuration. pgvector supports
up to 16,000 components for this storage type; "flexible" is not unlimited. Model
adapters impose their own supported dimensions.

Existing `creator_representations` and `creator_content_clusters` remain unchanged.
There is no automatic transfer to their legacy 384-dimension fields. Existing
recommendation APIs therefore do not start using these experimental vectors yet.
Creator-level averaged representations and classification integration are a later,
explicit step; the initial experiment keeps captions and bios as distinct sources.

No ANN index is added to this mixed-width table. Retrieval uses an exact normalized
dot product within one configuration, collapsing to the best chunk per source (or
creator). This is appropriate for the current few thousand sources and easy to
inspect. It materializes candidate vectors in memory. Larger datasets need server-side
cosine queries and configuration-specific partial/expression indexes; do not add one
HNSW index over mixed dimensions.

## Install on the existing Mac/Docker project

Run repository commands from the `BrandBridge_AI` directory. Start Docker Desktop.
The PostgreSQL service remains in Docker; model inference runs in a separate local
Python 3.12 virtual environment. This keeps model dependencies out of the API image.

First install the supplied patch (see the ZIP's `INSTALL.md`), then rebuild the backend
so its image contains the new migration and database mappings:

```bash
docker compose up -d --build backend
docker compose exec backend alembic upgrade head
docker compose exec backend alembic current
```

Expected head: `0011_text_embeddings`. This adds tables without replacing the imported
114 creators or their posts. Your database and vectors stay in your local Docker
volume. A teammate pulling the branch gets code, not your database rows.

Create a dedicated host-side environment. If `python3.12` is not installed, install
Python 3.12 first; do not reuse the Conda base environment for these dependencies.

```bash
cd backend
python3.12 -m venv .venv-embeddings
source .venv-embeddings/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-embeddings.txt
export DATABASE_URL='postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge'
python -m app.ml.embedding_worker preview
```

The `localhost` hostname is intentional for a worker running on your Mac. Inside
Docker the backend uses `postgres` instead. Change credentials/port if your Compose
configuration differs. `DATABASE_URL` overrides `.env` values for this shell.

Dependencies are bounded compatibility ranges, not a universal hardware lockfile.
Each configuration records the actual installed ML package versions. Save a local
`pip freeze` snapshot for strict reproduction, without committing collected data or
credentials. Initial runs download weights to the Hugging Face cache. Internet access
is needed for that download; `--offline` works only once the requested revision is
cached. Loading preview/status does not download models.

## Start small, then run the dataset

From `backend/` with the virtual environment active:

```bash
python -m app.ml.embedding_worker run --model bge --operator 'Mohit Gupta' --limit 20
python -m app.ml.embedding_worker status
```

A limit selects the first nonempty eligible sources in stable UUID order, visiting
captions before bios by default. The small trial is for functionality, not a balanced
model-quality evaluation. `preview` shows empty and synthetic-excluded source counts;
after importing, they may differ from raw ZIP counts because database fields are the
source of truth.

To process all eligible sources with each model:

```bash
python -m app.ml.embedding_worker run --model bge --operator 'Mohit Gupta'
python -m app.ml.embedding_worker run --model e5 --operator 'Mohit Gupta'
python -m app.ml.embedding_worker run --model qwen --operator 'Mohit Gupta' --batch-size 1
```

Alternatively `--model all` runs the three sequentially and releases each model before
loading the next. Default device is CPU and default batch size is 2. Qwen requires more
memory; batch size 1 is a conservative start on a MacBook Air. For supported Apple
hardware, try `--device mps` separately after the CPU trial. CUDA is optional. If you
hit an out-of-memory error, rerun with a smaller batch or CPU. Package/device support
still needs a real trial on your machine.

Other examples:

```bash
# Biographies only, with a larger Qwen token budget and native 1024-dimension output.
python -m app.ml.embedding_worker run --model qwen --operator 'Team Member' --types bio --chunk-tokens 2048 --batch-size 1

# A separate experiment with reduced Qwen output.
python -m app.ml.embedding_worker run --model qwen --operator 'Team Member' --qwen-dimensions 512 --batch-size 1
```

Synthetic sources are excluded by default. Add `--include-synthetic` deliberately
when needed; their provenance still stays `SYNTHETIC`. Collected sources retain
`PUBLIC_OBSERVABLE`; linked-account API content retains `AUTHORIZED_API`. Nothing
changes provenance to `AI_DERIVED` just because an embedding is generated.

The full source SHA-256 changes when any character changes. Chunking preserves
original substrings and Unicode character offsets, uses sentence/newline boundaries
where possible, and records forced splits. No overlap or text rewriting is applied.
Prefixes and special tokens count toward the budget. Inputs exceeding the model
limit are rejected rather than silently truncated.

A READY job with its complete chunk count is skipped on the next identical run.
Failed, interrupted or incomplete jobs retry. Changed text creates a new hash/job;
older vectors remain available for audit but search excludes them. Each source's
chunks commit together. Source text is checked under a row lock before final commit.
A session advisory lock prevents simultaneous workers using the same configuration.
Do not launch parallel workers for the same configuration.

`--revision main` resolves to an immutable Hugging Face commit, recorded in status.
For later repeatability, use `--revision <recorded-40-character-commit>` with one
specific model. If upstream weights or package versions change, a new configuration
is created; that does not resume the old configuration. Pin the recorded revision
and retain compatible packages when resuming an earlier experiment.

Ctrl+C stops the current run; committed sources remain saved. A killed process can
leave RUNNING records: the next worker holding the same lock marks prior unfinished
runs INTERRUPTED and retries unfinished jobs. A run with failed/stale jobs returns
exit code 1 and `COMPLETED_WITH_ERRORS`.

## Monitor and inspect results

The terminal prints processed/selected counts and ready/skipped/failed/stale counts.
`status` reads the database audit and configuration IDs. Reports appear under:

```text
backend/embedding_outputs/runs/<run-uuid>/
```

- `run.json`: updated after each processed source; configuration and coverage included.
- `events.jsonl`: per-source timestamps and cumulative counters.
- `run.html`: readable run summary, refreshed every 25 sources and at the end.
- `source-quality.csv`: chunk counts, forced splits, dimensions, token lengths and
  norm ranges for sources generated in this run, refreshed with the HTML. Skipped
  sources are counted in the summary, not duplicated in this quality CSV.

Job errors are persisted in PostgreSQL and printed in the terminal. Inspect them with:

```bash
docker compose exec postgres psql -U brandbridge -d brandbridge -P pager=off -c "SELECT source_key, status, attempts, error FROM embedding_jobs WHERE status <> 'READY' ORDER BY updated_at DESC LIMIT 20;"
```

Run that Docker command from the repository root, in another terminal if desired.
These reports contain IDs and retrieved source text and are ignored by Git.

## Separate analyst review

Copy the configuration UUIDs from `status`. Replace the placeholders below with real
UUIDs; pass one or several configurations. Use the same query and retrieval unit
for comparisons. From `backend/`:

```bash
python -m app.ml.embedding_review search --config BGE_UUID E5_UUID QWEN_UUID --query 'Indian travel creators who share budget trips and local food' --top-k 10 --output embedding_outputs/review/travel
open embedding_outputs/review/travel/review.html
```

HTML panels show each model separately with its configuration, dimensions, exact
query input, source coverage, ranked evidence, provenance and cosine score. The
HTML is self-contained; no server or framework is needed. JSON and CSV exports sit
beside it. CSV formula-like cells receive a protective apostrophe; JSON/HTML
retain the original text. Do not compare raw cosine scores across encoders. Compare human relevance
judgments for identical queries; verify similar source coverage before drawing
conclusions. BGE/E5 ignore `--instruction`; Qwen uses it.

Enter your reviewer name, label results Relevant / Irrelevant / Unsure, and click
**Download judgments JSON**. The browser normally saves `judgments.json` in Downloads.
Alternatively edit `judgments-template.json`. Labels refer to exact query/configuration
and source hashes. These human labels are local evaluation files, not creator
classification columns in the application database.

```bash
python -m app.ml.embedding_review metrics --results embedding_outputs/review/travel/results.json --judgments ~/Downloads/judgments.json --k 10 --output embedding_outputs/review/travel/metrics.json
```

Precision is reported only when every available top-k result is judged; unsure/missing
labels are not treated as negatives. If fewer than k results exist, the denominator
is the available result count, explicitly reported as effective k. Recall stays null
unless `--total-relevant` supplies a known exhaustive relevant total for the **same
candidate universe and retrieval unit**. Do not estimate that number from top-k hits.

`--unit creator` keeps the best chunk per creator and supports creator-level evidence
review. It does not average vectors or produce a full creator suitability score.

## Validation and limitations

```bash
# In a development environment with requirements-dev + requirements-embeddings installed.
python -m pytest tests/unit/test_text_embeddings.py tests/unit/test_migration_contract.py -q

# Dedicated disposable PostgreSQL/pgvector test database, never the working imported database.
TEST_DATABASE_URL='postgresql+psycopg://test:test@localhost:5433/test' python -m pytest tests/integration/test_migrations.py -q
```

Unit tests cover input conventions, original Unicode chunks, normalization, source
updates, resume, failures, mixed widths, database rollback, deduplication and label
coverage. PostgreSQL integration tests check real pgvector dimensions and migration/
metadata agreement. They skip when `TEST_DATABASE_URL` is absent. The delivery was
validated with unit tests and offline PostgreSQL migration SQL; live model inference
and live PostgreSQL tests must still run in your environment.

All three initial adapters are local open-weight models. No new SaaS API key is needed.
Future model adapters should implement the same contract, declare supported dimensions
and token conventions, and have tests before being added to the registry. Classification
workers can reuse configuration/run auditing later, without mixing their logic into
these encoder files.
