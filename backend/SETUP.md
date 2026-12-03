# Backend setup

How to install, configure and run the FastAPI backend, and what every setting does. Start with
the project-wide guide, [../SETUP.md](../SETUP.md), for the overview and the first run. The code
layout is in [README.md](README.md); the coding rules are in [../AGENTS.md](../AGENTS.md#backend-rules).

All commands below run from `backend/` unless stated.

## 1. Python and the virtual environment

The backend needs **Python 3.12**: the Dockerfile and CI use it, and 3.13 is not supported.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt     # API + test and lint tools
.venv/bin/pip install -r requirements-ml.txt      # PyTorch + sentence-transformers (search, RAG)
```

| File | Contents | When you need it |
|---|---|---|
| `requirements.txt` | The API's runtime libraries | Always (included by `requirements-dev.txt`) |
| `requirements-dev.txt` | `requirements.txt` plus pytest, Ruff and the other dev tools | Always, for development |
| `requirements-ml.txt` | PyTorch, sentence-transformers | Search, RAG ingestion and answers. Large download. |
| `requirements-worker.txt` | Pinned libraries of the content-intelligence worker image | Only for building or debugging the worker |
| `requirements-output01-ac.txt` | The Output01 content model's own runtime | Only for content-intelligence model work |

The commands in this guide call `.venv/bin/...` directly. If you prefer, run
`source .venv/bin/activate` once and drop the prefix.

## 2. Where the backend reads its settings

- **The root `.env`** (one folder up, next to `.env.example`). There is no `backend/.env`.
  `app/core/config.py` loads it into one `Settings` object, used as `settings` everywhere.
- **Variables set in your shell win over the file**, for example
  `CORS_ORIGINS=http://localhost:5174 .venv/bin/uvicorn ...`.
- **The social sign-in code** (`app/integrations/social_oauth/config.py`) reads the same root
  `.env` for its `YOUTUBE_*`, `INSTAGRAM_*` and `OAUTH_*` values.
- **Alembic** (`alembic/env.py`) reads only `DATABASE_URL` from the same file.
- **Settings are read once, at start-up.** Restart the server after you change `.env`.
  `uvicorn --reload` restarts on code changes, not on `.env` changes.

To see what the backend actually loaded:

```bash
.venv/bin/python -c "from app.core.config import settings as s; print(s.matching_v2_enabled, s.cors_origins)"
```

## 3. Run the API

```bash
.venv/bin/uvicorn app.main:app --reload --port 8000
```

| URL | What it is |
|---|---|
| http://localhost:8000/api/v1/health | Health check. `work_db` / `freeze_db` are optional model-development databases; `"down"` is normal. |
| http://localhost:8000/docs | Interactive API documentation (Swagger) |
| http://localhost:8000/health | Short health check used by Docker |

## 4. The database

### Supabase (the normal setup)

The team shares one Supabase Postgres database with pgvector. Put its URL in the root `.env`:

```env
DATABASE_URL=postgresql+psycopg://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
```

- **Use the session pooler on port 5432.** The transaction pooler (port 6543) is only for the
  API. The content worker, the watcher, the shadow job, the nightly matching job and Alembic take
  session advisory locks or build indexes `CONCURRENTLY`, so they fail on 6543.
- **URL-encode special characters in the password** (`@ / # % :`):
  `.venv/bin/python tests/encrypt_pass.py`.
- **`postgres://` and `postgresql://` URLs also work.** They are turned into
  `postgresql+psycopg://` automatically.
- **Check the connection** with `.venv/bin/alembic current`. It should print the newest
  revision in `alembic/versions/` (currently `0023_rag_messages`).

### A fully local database (optional)

`docker compose up postgres` (from the repository root) starts Postgres 16 with pgvector on
`localhost:5432` (user, password and database: `brandbridge`). Point `DATABASE_URL` at it and run
`.venv/bin/alembic upgrade head`.

### Migrations

- **Change the schema only with an Alembic migration** in `alembic/versions/`, with a working
  `downgrade`.
- **Test it on a local Postgres first**: `upgrade head`, `downgrade -1`, `upgrade head`. Run it
  on Supabase only after that, and tell the team; the database is shared.
- **Keep the models and the migrations identical.** Autogenerate must show no difference.
- **Update `tests/unit/test_migration_contract.py`** with the new head.
- **There must be one Alembic head.** Check it with `.venv/bin/alembic heads`.

More detail: [docs/architecture/database-migrations.md](../docs/architecture/database-migrations.md).

## 5. The search model (E5)

Search, RAG and content intelligence share one sentence encoder:
`intfloat/multilingual-e5-small`, pinned to revision `fd1525a9fd15316a2d503bf26ab031a61d056e98`
(`app/core/content_policy.ENCODER_REVISION`). The encoder refuses any other snapshot, because
the vectors stored in the database were made with it. API requests never download it, so you
download it once.

```bash
# from the repository root, after installing requirements-ml.txt
backend/.venv/bin/python -c "
from huggingface_hub import snapshot_download
print(snapshot_download('intfloat/multilingual-e5-small',
      revision='fd1525a9fd15316a2d503bf26ab031a61d056e98',
      cache_dir='.local/huggingface',
      allow_patterns=['*.json', '*.safetensors', '*.txt', '*.model', '1_Pooling/*']))"
```

It prints the snapshot folder. Put that **absolute** path in the root `.env`:

```env
SEARCH_MODEL_PATH=/absolute/path/to/BrandBridge_AI/.local/huggingface/models--intfloat--multilingual-e5-small/snapshots/fd1525a9fd15316a2d503bf26ab031a61d056e98
```

`.local/` is git-ignored. Without the model the API still starts, but search answers 503.
`scripts/local_search.py download-model` does the same download for the local search test bed
([docs/search/README.md](../docs/search/README.md)).

## 6. LLM providers (optional)

The AI features (match explanations, proposal drafts, the brief parser, RAG answers) call
OpenAI-compatible chat endpoints:

| Role | Settings | Default model |
|---|---|---|
| Main provider (Gemini) | `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | `gemini-3.5-flash-lite` |
| First fallback (Groq) | `LLM_FALLBACK_*` | `qwen/qwen3.8-27b` |
| Second fallback (Groq) | `LLM_FALLBACK2_*` | `openai/gpt-oss-120b` |

**Data routing** (`app/ai/routing.py`) decides which provider may see which data:
- **Real users' data** goes only to Groq, and only when `GROQ_ZDR_CONFIRMED=true`, which states
  that zero data retention is confirmed on Groq's console.
- **Synthetic or seeded data** may also go to Gemini.
- **When no provider is allowed or configured**, the feature answers with a template or the
  rule-based result, and nothing is sent.

Keys are never logged or returned by the API. Check a key with `scripts/llm_smoke_test.py`.

## 7. Environment variables reference

**Copy `.env.example`.** It holds every setting below with its default. A setting missing from
your `.env` uses the default in `app/core/config.py`. Names are not case-sensitive;
booleans are `true` / `false`.

### App and API

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `local` | `local`, `staging` or `production`. `local` allows the refresh cookie over plain http. |
| `APP_NAME` | `BrandBridge AI API` | Shown in the API docs |
| `APP_VERSION` | `0.1.0` | Shown in the API docs |
| `SLOW_REQUEST_MS` | `500` | Calls slower than this are logged (`app/core/timing.py`); `0` turns the log off |
| `API_V1_PREFIX` | `/api/v1` | Path prefix of every route |
| `CORS_ORIGINS` | `http://localhost:5173` | Frontend addresses allowed to call the API (comma-separated or a JSON list). Also the list of origins allowed as OAuth redirect sites. |

### Database

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | local `brandbridge` database | The main database (see section 4) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `10` | The API's connection pool. Keep size + overflow, times the number of API processes, well under Supabase's pooler limit. |
| `DB_POOL_TIMEOUT_SECONDS` | `30` | How long a request waits for a free connection |
| `DB_PREPARED_STATEMENTS` | `auto` | `auto` turns prepared statements off on port 6543; `on` / `off` force it |
| `SUPABASE_URL`, `SUPABASE_KEY` | empty | Not used by the API at present |

### Sign-in and tokens

| Variable | Default | Meaning |
|---|---|---|
| `JWT_SECRET` | `change-me` | Signs access tokens. Set a long random value. |
| `JWT_ALGORITHM` | `HS256` | |
| `JWT_ACCESS_TTL_MINUTES` | `30` | Access-token lifetime (older name: `ACCESS_TOKEN_EXPIRE_MINUTES`) |
| `JWT_REFRESH_TTL_DAYS` | `7` | Refresh-token lifetime (older name: `REFRESH_TOKEN_EXPIRE_DAYS`) |
| `REFRESH_COOKIE_SAMESITE` | `strict` | Keep `strict` while frontend and API share a site; a cross-site deployment needs `none` plus CSRF protection |
| `REFRESH_COOKIE_SECURE` | unset | Unset = secure everywhere except `APP_ENV=local` |
| `REFRESH_COOKIE_NAME` | `bb_refresh` | |

### LLM providers and AI features

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Gemini, no key | Main provider (section 6) |
| `LLM_REASONING_EFFORT`, `LLM_TEMPERATURE` | `low`, `0` | |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_TOKENS`, `LLM_MAX_RETRIES` | `8`, `400`, `1` | Per call. Used by RAG batch scripts. |
| `LLM_FALLBACK_*`, `LLM_FALLBACK2_*` | Groq models, no key | Fallback providers. An empty key means "skip". |
| `AI_CHAINS_ENABLED` | `false` | "Why this match?", proposal drafts and the brief parser. Off: their routes answer 404. |
| `GROQ_ZDR_CONFIRMED` | `false` | Allows real data to go to Groq (section 6). Switch on only after confirming ZDR. |
| `AI_PROVIDER_ORDER` | `groq_first` | `groq_first` or `gemini_first` (the older order, a rollback switch) |
| `AI_CHAIN_TIMEOUT_SECONDS`, `AI_CHAIN_MAX_RETRIES`, `AI_CHAIN_MAX_TOKENS` | `8`, `2`, `1200` | Per chain attempt |
| `AI_CHAIN_TOTAL_BUDGET_SECONDS` | `12` | Deadline for a whole chain call across providers |
| `AI_PROVIDER_COOLDOWN_SECONDS` | `30` | How long a model is skipped after a 429 without Retry-After |
| `AI_GROQ_TOKENS_PER_MINUTE` | `7000` | Estimated per-process cap per Groq model (0 = no cap) |
| `AI_EXPLANATION_CACHE_SECONDS` | `86400` | How long a "Why this match?" text is reused |
| `AI_GUIDELINE_CHUNKS` | `3` | Brand-document excerpts a proposal draft may use |
| `AI_COST_PER_1K_INPUT_TOKENS` / `_OUTPUT_TOKENS` | `0` | Cost estimate written to `ai_execution_logs` (0 = none) |
| `AI_WORKFLOW_ENABLED` | `false` | The LangGraph campaign-match flow used by E05. Needs `AI_CHAINS_ENABLED` and `MATCHING_V2_ENABLED`. |
| `AI_WORKFLOW_TOP_N` | `5` | Matches the flow explains before the approval step |

### Search, embeddings and RAG

| Variable | Default | Meaning |
|---|---|---|
| `EMBEDDING_MODEL`, `EMBEDDING_DIM` | `intfloat/multilingual-e5-small`, `384` | Don't change; the stored vectors depend on them |
| `SEARCH_MODEL_PATH` | `.local/search/model` | Absolute path of the pinned E5 snapshot (section 5) |
| `EMBED_THREADS` | `auto` | Torch CPU threads; `auto` = CPU count minus one |
| `SEARCH_REFRESH_ON_SAVE` | `true` | Re-encode a brand's or campaign's search vectors when it is saved |
| `SEARCH_SEMANTIC_FLOOR` | `0.75` | Minimum similarity for a semantic search hit |
| `RAG_ENABLED` | `false` | Knowledge "ask your documents" API. Off: 404. |
| `RAG_SAMPLE_GUIDELINES_ENABLED` | `false` | Lets answers cite the AI sample guidelines, with a label |
| `RAG_CONVERSATIONS_ENABLED` | `false` | Saved Ask conversations (table `rag_messages`, migration `0023`). Off: nothing is stored and the conversation endpoints answer 404. Pair with `VITE_RAG_CONVERSATIONS_ENABLED`. |
| `RAG_CONVERSATION_RETENTION_DAYS` | `90` | How long saved conversations are kept (`scripts/ops/rag_conversations_retention.py`, a dry run unless `--apply`) |
| `RAG_CONVERSATION_MAX_THREADS` | `50` | Reserved for a per-user conversation limit; not enforced by the code yet |
| `RAG_LLM_ENABLED` | `true` | Off = answers show the top excerpts only |
| `RAG_TOP_K`, `RAG_CANDIDATES`, `RAG_RRF_K`, `RAG_NEIGHBOURS` | `5`, `20`, `30`, `false` | Retrieval tuning |
| `RAG_SENTENCE_CASE_HEADINGS` | `false` | PDF heading rule at ingestion |
| `RAG_CACHE_TTL_SECONDS`, `RAG_MAX_ANSWER_WORDS` | `86400`, `120` | Answer cache and length |
| `RAG_LLM_TIMEOUT_SECONDS`, `RAG_LLM_MAX_RETRIES` | `5`, `0` | Interactive answer deadline; after it, the answer is extractive |
| `RAG_LLM_CONCURRENCY`, `RAG_USER_PER_MINUTE`, `RAG_USER_PER_DAY`, `RAG_DAILY_LLM_LIMIT` | `4`, `10`, `100`, `400` | In-process rate limits |
| `RAG_ANSWER_PROMPT`, `RAG_ROUTER_RULES`, `RAG_EXTRACTIVE` | `v2`, `run3`, `run3` | Frozen "run 3" answer configuration ([docs/rag/README.md](../docs/rag/README.md)) |
| `RAG_TOTAL_DEADLINE_SECONDS`, `RAG_PROMPT_TOP_K`, `RAG_MAX_EXCERPT_WORDS` | `5`, all, `150` | Run 3 deadline and prompt trimming |
| `DOCUMENT_STORAGE_PATH` | `./storage/documents` | Where uploaded brand documents are kept for ingestion |
| `UPLOADS_DIR` | `data/uploads` (repository root) | Files people upload, e.g. brand guideline PDFs; git-ignored |

### Matching

| Variable | Default | Meaning |
|---|---|---|
| `MATCHING_V2_ENABLED` | `false` | Matching v3.1: eligibility v4, the pair engine, stored matches and their endpoints. Off: the older matching. |
| `MATCHING_GENERATE_TIMEOUT_SECONDS` | `10` | How long confirming a campaign (D08) waits for match generation |
| `MATCHING_STORE_PER_CAMPAIGN` / `_PER_CREATOR` | `200` / `3` | How many matches a run stores per campaign (E01) and per creator (B11) |
| `MATCHING_STORE_REVIEW_PER_CAMPAIGN` | `0` | Also store this many REVIEW creators per campaign so E01 lists them with their flags (0 = off) |
| `MATCHING_LIVE_CACHE_SECONDS` | `120` | Reuse of a live "why not eligible" answer |
| `MATCHING_PAIR_CACHE_SECONDS` | `3600` | Reuse of a pair scored on request (E02 / E04) |
| `MATCHING_SUGGESTIONS_CACHE_SECONDS` | `21600` | Reuse of E03 recovery suggestions (0 = off) |
| `MATCHING_KEEP_ENDED_DAYS` | `0` | `generate-all` deletes stored rows of campaigns ended more than N days ago (0 = keep) |
| `MATCHING_SCHEDULED_RUN` | unset | Only for the nightly job: lets `scripts.discovery --yes-scheduled` run without a typed confirmation |
| `RECOMMENDATION_TOP_N`, `RECOMMENDATION_TOP_K`, `CREATOR_SIDE_GATE`, `MIN_TRANSFERABLE_FIT` | `75`, `10`, `0.5`, `0.62` | Recommendation tuning |

### Content intelligence

| Variable | Default | Meaning |
|---|---|---|
| `CONTENT_ANALYSIS_ENABLED` | `true` | `GET /creators/{id}/content-analysis` answers "disabled" when false |
| `CONTENT_STORE_POST_VECTORS` | `true` | Store each post's vector (about 1.5 KB per post) |
| `CONTENT_CLUSTER_ROLE` | `query` | Which stored vectors the clusters are built from |
| `CONTENT_SHADOW_*` | off | Shadow scoring with candidate model bundles; see [docs/content_intelligence/RUNBOOK.md](../docs/content_intelligence/RUNBOOK.md) |
| `CONTENT_AUTOFILL_SPLIT_EMAILS` | empty | Test accounts whose categories are filled from their posts |

### Social accounts

| Variable | Default | Meaning |
|---|---|---|
| `SOCIAL_TOKEN_ENCRYPTION_KEY` | none | AES-256-GCM key for stored OAuth tokens: 32 random bytes, URL-safe base64. **Every backend sharing the database must use the same key.** |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | empty | YouTube sign-in, if you don't use the client JSON file |
| `YOUTUBE_CLIENT_SECRET_FILE` | `backend/app/integrations/youtube/oauth/client_secret_web.json` | Google OAuth client file (relative to the repository root) |
| `YOUTUBE_OAUTH_REDIRECT_URI` | the creator connect page on :5173 | Fallback redirect for callers that don't send their own |
| `YOUTUBE_OAUTH_SCOPES`, `YOUTUBE_OAUTH_OPTIONAL_SCOPES` | read-only + captions | Requested Google scopes |
| `YOUTUBE_API_KEY` and `YOUTUBE_*` search settings | | Only for the YouTube data-collection scripts |
| `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET`, `INSTAGRAM_API_VERSION`, `INSTAGRAM_OAUTH_SCOPES` | empty, `26.0`, `instagram_business_basic` | Instagram (Meta) sign-in |
| `INSTAGRAM_OAUTH_REDIRECT_URI` | the creator connect page on :5173 | Fallback redirect, or the published page (see `OAUTH_REDIRECT_FROM_ENV`) |
| `OAUTH_REDIRECT_FROM_ENV` | empty | Platforms that always use the `.env` redirect, e.g. `INSTAGRAM` locally (Meta rejects `http://localhost`) |
| `META_APP_ID`, `META_APP_SECRET` | empty | Declared but not used by the app at present |

### Model development (local only, never Supabase)

| Variable | Default | Meaning |
|---|---|---|
| `BB_DATA` | `~/brandbridge_data` | Folder of the frozen Parquet export |
| `FREEZE_DATABASE_URL` | none | Read-only trainer login on the frozen database image (127.0.0.1:5433) |
| `WORK_DATABASE_URL`, `WORK_POSTGRES_PASSWORD` | none | Writable work database (127.0.0.1:5435) |

None of these are needed to run the app. Without them, the health check shows `work_db` and
`freeze_db` as `"down"`.

## 8. Social sign-in (YouTube, Instagram, Bluesky)

Connecting an account follows the rules in [../AGENTS.md](../AGENTS.md#backend-rules) (rules 4–7).
In short:

- **The redirect follows the site in use.** The frontend sends its own connect-dialog address as
  `redirect_uri`, e.g.
  `http://localhost:5173/dashboard/setup/creator/accounts/connect/youtube`.
- **The API accepts that address only when its origin is in `CORS_ORIGINS`** and the path is
  exactly the creator or brand connect dialog.
- **Every address must be registered exactly** in Google Cloud Console or the Meta app: four
  per site (creator and brand, YouTube and Instagram). A new port or domain therefore needs new
  registrations; otherwise the platform refuses the sign-in.
- **Meta rejects `http://localhost`.** Locally, set `OAUTH_REDIRECT_FROM_ENV=INSTAGRAM` and point
  `INSTAGRAM_OAUTH_REDIRECT_URI` at the published connect page, which forwards the sign-in back
  to your backend. Both backends must share the database and the `SOCIAL_TOKEN_ENCRYPTION_KEY`.
- **Bluesky** is a public lookup with no sign-in, so it works anywhere.

Manual test steps: [../TESTING.md](../TESTING.md).

## 9. Tests

```bash
.venv/bin/ruff check .
.venv/bin/alembic heads                 # must show exactly one migration head
.venv/bin/pytest                        # unit tests: in-memory SQLite, no network, no models
```

The PostgreSQL integration tests in `tests/integration/` are skipped unless `TEST_DATABASE_URL`
is set. Each test migrates its own schema and rolls back. **Never point it at Supabase.** Use a
local throwaway database:

```bash
createdb bb_test && psql -d bb_test -c "create extension vector"
TEST_DATABASE_URL="postgresql+psycopg:///bb_test?host=/tmp" .venv/bin/pytest
dropdb bb_test
```

CI runs the same with a `pgvector/pgvector:pg16` service. On macOS the system bash is 3.2; the
scripts the tests call support it.

## 10. Useful scripts

All live in `scripts/` and run as modules, e.g. `.venv/bin/python -m scripts.discovery --help`.

| Script | Purpose |
|---|---|
| `discovery.py` | Generate and inspect stored matches (`generate-all` is the nightly job) |
| `search_index.py` | Rebuild search vectors |
| `content_intelligence.py`, `fetch_models.py`, `worker_job.sh` | Content-intelligence worker and its model download |
| `load_product_docs.py`, `import_guidelines.py`, `rag_ask.py` | Load documents into RAG and ask questions from the command line |
| `llm_smoke_test.py`, `llm_diag.py` | Check the LLM keys and endpoints |
| `set_test_password.py`, `seed_review_data.py` | Test accounts and review data |

Some scripts write to the database, and not all of them ask first. Read a script's docstring
before running it against Supabase.
