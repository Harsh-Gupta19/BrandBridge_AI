# BrandBridge AI

"Connecting creators and brands through intelligent matching, explainable AI, and agentic collaboration."

BrandBridge AI is an IIT Bombay AI/Data Science capstone project: a two-sided marketplace where
**brands** describe campaigns and discover suitable creators, and **creators** connect their
social accounts, build a profile and find relevant brand opportunities. Matching combines
structured rules, learned scoring weights and semantic similarity, and every important
collaboration step needs human approval.

This README covers what is in the repository, how to set it up, how to run it, and how to use
and test it. Step-by-step setup with every setting is in **[SETUP.md](SETUP.md)**.

## Contents

1. [What the application does](#1-what-the-application-does)
2. [Architecture](#2-architecture)
3. [Repository structure](#3-repository-structure)
4. [Dependencies and environment setup](#4-dependencies-and-environment-setup)
5. [Running the application](#5-running-the-application)
6. [Using the application](#6-using-the-application)
7. [Testing](#7-testing)
8. [Further documentation and contributing](#8-further-documentation-and-contributing)

---

## 1. What the application does

| Area | What is implemented |
|---|---|
| **Accounts** | Register, sign in, forgot password; JWT access and refresh tokens; brand and creator roles |
| **Creator setup** | Connect YouTube, Instagram (OAuth) or Bluesky (public lookup); the platform adapters import the account, metrics and posts; profile basics, content, rates and values, with completeness computed on the server |
| **Brand setup** | Company profile, products, connected brand accounts |
| **Campaigns** | Create a campaign, describe it in free text (the brief parser turns it into structured terms), review, publish |
| **Matching** | Eligibility rules (exclusions with reasons and "what if" suggestions), pair scoring with learned weights (`scoring-v2`), semantic similarity, reciprocal brand/creator scores, stored rankings and recommendations |
| **Discovery and search** | Brands discover creators per campaign; creators see opportunities; semantic + keyword search over creators and campaigns (E5 encoder + pgvector) |
| **Collaboration** | Invitations, proposals, collaborations with status tracking; notifications; the creator "wall" |
| **AI features** (optional) | LangChain chains for match explanations ("In a sentence"), proposal drafts and the brief parser; a LangGraph workflow for drafting; all with a template fallback |
| **Knowledge (RAG)** | Brands upload guidelines and documents; "ask your documents" answers with citations from pgvector retrieval; optional saved conversations |
| **Content intelligence** | Three trained content models label each creator's posts (topic, commercial intent, language) and build content clusters used in matching |

The backend exposes **121 REST endpoints** under `/api/v1` (auth, creators, brands, campaigns,
matching, recommendations, search, proposals, collaborations, wall, notifications, knowledge, AI,
AI workflow, taxonomy, integrations and social sign-in). Interactive API docs are at `/docs` when the backend
runs.

## 2. Architecture

```text
Browser ──► Frontend (React + TypeScript + Vite)        http://localhost:5173  |  https://brandbridge-ai.com
                │  REST calls to /api/v1
                ▼
            Backend (FastAPI, Python 3.12, one modular monolith)   http://localhost:8000  |  Azure App Service
                │
                ├── PostgreSQL 16 + pgvector   source of truth for all data, including embeddings
                ├── E5 search model            local files (intfloat/multilingual-e5-small, pinned)
                ├── LLM providers              Gemini / Groq, optional (template text otherwise)
                └── Social platforms           YouTube, Instagram, Bluesky, optional
```

Design rules (full list in [AGENTS.md](AGENTS.md)):
- **Modular monolith, no microservices.** One FastAPI app with clear layers:
  routes → services (business rules, transactions) → repositories (all SQL).
- **PostgreSQL is the source of truth.** No separate vector database: embeddings live in pgvector.
- **Deterministic code before LLM calls.** Every AI feature has a rule-based or template fallback,
  and external social APIs are never required for the base application.
- **Human approval** for important collaboration actions.

## 3. Repository structure

```text
BrandBridge_AI/
├── backend/            FastAPI modular monolith (Python 3.12)
├── frontend/           React + TypeScript single-page app (Vite)
├── docs/               Architecture, API, matching, RAG, search, AI, content intelligence, ADRs
├── experiments/        Frozen code of the three content models (weights are downloaded, not in git)
├── notebooks/          Exploratory analysis and model experiments (kept out of production code)
├── data/               Development-only samples and synthetic data (no real user data)
├── infra/              Deployment notes (Azure backend, nightly matching job), Docker notes
├── scripts/            Repository-level utilities (local search test bed, work DB restore, seeding)
├── .github/            CI workflow, pull request and issue templates
├── docker-compose.yml  Local Postgres (pgvector) + backend + frontend
├── .env.example        Template for the root .env (every backend setting, with defaults)
├── SETUP.md            Full setup guide (start here)
├── TESTING.md          Manual test steps (social sign-in, content intelligence)
├── AGENTS.md           Coding rules for the whole team (and AI assistants)
└── CONTRIBUTING.md     Branches, pull requests and reviews
```

### Backend: `backend/`

| Path | What it holds |
|---|---|
| `app/main.py` | The FastAPI app: lifespan (warm-ups), middleware, `/health`, the `/api/v1` router |
| `app/api/v1/router.py`, `app/api/v1/endpoints/` | One module per area (auth, creators, brands, campaigns, matching, search, knowledge, ai, wall, …); routes only translate HTTP and call one service |
| `app/api/deps.py` | Shared dependencies: database session, current user, role checks |
| `app/services/` | Business rules and transactions, e.g. `discovery.py` (matching and recommendations), `pair_scoring.py`, `retrieval.py` and `knowledge_answer.py` (RAG), `search.py`, `campaign.py`, `creator_setup.py`, `social_connection.py` |
| `app/repositories/` | All SQL (SQLAlchemy 2 style); never commit |
| `app/models/`, `app/schemas/` | SQLAlchemy models; Pydantic request/response schemas |
| `app/core/config.py` | Every setting, read from the root `.env` (feature switches, AI, RAG, matching, performance flags) |
| `app/core/matching/config/` | Versioned, hash-pinned matching configurations (rules and scoring weights) |
| `app/ai/` | `llm/` (providers, structured output), `chains/` (LangChain chains), `agents/` (LangGraph workflow), `rag/`, `embeddings/` (E5 encoder), `prompts/` |
| `app/adapters/`, `app/integrations/` | Platform adapters (the only writers of the social tables) and social OAuth (encrypted tokens) |
| `app/ml/`, `app/modeldev/` | Matching models and model-development tooling |
| `alembic/versions/` | Database migrations `0001` … `0023` (one head) |
| `scripts/` | Operator and evaluation scripts, e.g. `discovery.py` (generate matches), `search_index.py`, `content_intelligence.py`, `train_matching_weights.py`, `seed_review_data.py`, `evaluate_matching.py` |
| `tests/unit/`, `tests/integration/` | 134 unit test modules (in-memory SQLite) and 27 PostgreSQL integration test modules |
| `requirements*.txt`, `pyproject.toml` | Dependencies (section 4) and Ruff/pytest configuration |
| `Dockerfile`, `Dockerfile.worker` | API image and content-model worker image |

### Frontend: `frontend/`

| Path | What it holds |
|---|---|
| `src/app/` | App shell and routing (creator and brand dashboards) |
| `src/pages/` | Top-level pages: `login`, `register`, `forgot-password`, `dashboard` |
| `src/features/` | One folder per area: `auth`, `creators`, `brands`, `campaigns`, `matching`, `recommendations`, `proposals`, `knowledge`, `ai`, `taxonomy`, `theme` |
| `src/services/` | API client (axios) and per-area API calls |
| `src/components/`, `src/hooks/`, `src/lib/`, `src/utils/` | Shared UI components (SCSS modules), hooks and helpers |
| `src/config/` | Feature switches (`VITE_*`) and app configuration |
| `src/i18n/` | Translations |
| `tests/`, `src/mocks/` | Vitest tests with mocked API calls |
| `package.json` | Scripts: `dev`, `build`, `lint`, `test`, `format` |

## 4. Dependencies and environment setup

### Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Python | **3.12** (3.13 is not supported) | Backend; the Dockerfile and CI use 3.12 |
| Node.js + npm | **20** (CI), 22 also works | Frontend |
| Git | recent | |
| PostgreSQL 16 + pgvector | optional | Fully local database and the backend integration tests |
| Docker | optional | `docker compose` and the content-model worker image |

### Dependency files

| File | Contents |
|---|---|
| `backend/requirements.txt` | API runtime: FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg, pgvector, LangChain, LangGraph, OpenAI SDK, … |
| `backend/requirements-dev.txt` | `requirements.txt` + pytest, Ruff and test tools |
| `backend/requirements-ml.txt` | PyTorch + sentence-transformers (large download; needed for search, RAG and content intelligence) |
| `backend/requirements-worker.txt`, `requirements-output01-ac.txt` | The content-model worker and one model's runtime |
| `frontend/package.json` + `package-lock.json` | React, TypeScript, Vite, React Router, TanStack Query, react-hook-form, Vitest, ESLint, Prettier |

### Files you must create (git-ignored, never commit them)

| File | How |
|---|---|
| `.env` in the repository root | `cp .env.example .env`, then fill in the values below. The backend reads **only** this file (there is no `backend/.env`). |
| `frontend/.env.development.local` | Optional: frontend feature switches (`VITE_*`) |
| E5 model folder | Downloaded once (below); `SEARCH_MODEL_PATH` points at it |

**Settings you have to fill in** (everything else has a working default in `.env.example`):

| Setting | Value |
|---|---|
| `DATABASE_URL` | The team database (Supabase **session pooler, port 5432**) or a local Postgres: `postgresql+psycopg://user:pass@host:5432/db` |
| `JWT_SECRET` | A long random string |
| `CORS_ORIGINS` | `http://localhost:5173` (every address the frontend runs on) |
| `SEARCH_MODEL_PATH` | Absolute path of your E5 snapshot (without it, search answers 503) |
| `SOCIAL_TOKEN_ENCRYPTION_KEY` | The team's shared key (32 random bytes, URL-safe base64) |
| `LLM_API_KEY`, `LLM_FALLBACK_API_KEY` | Optional Gemini / Groq keys; without them AI features use template text |

**Download the search model once** (pinned revision; the app refuses any other):

```bash
backend/.venv/bin/python -c "
from huggingface_hub import snapshot_download
print(snapshot_download('intfloat/multilingual-e5-small',
      revision='fd1525a9fd15316a2d503bf26ab031a61d056e98',
      cache_dir='.local/huggingface',
      allow_patterns=['*.json', '*.safetensors', '*.txt', '*.model', '1_Pooling/*']))"
# put the printed absolute path in .env as SEARCH_MODEL_PATH=...
```

**Feature switches** must be set on both sides (backend `.env` and `frontend/.env.development.local`),
e.g. `MATCHING_V2_ENABLED` / `VITE_MATCHING_V2_ENABLED`, `AI_CHAINS_ENABLED` /
`VITE_AI_CHAINS_ENABLED`, `RAG_ENABLED` / `VITE_RAG_ENABLED`. Restart both servers after a change.
The full table is in [SETUP.md §6](SETUP.md#6-feature-switches-keep-both-sides-in-step); every
backend setting is listed in [backend/SETUP.md §7](backend/SETUP.md#7-environment-variables-reference).

> **The Supabase database is shared by the whole team and the published app.** Don't run
> migrations or seed scripts against it. Use a local Postgres for experiments; tests never use it.

## 5. Running the application

### Option A: run backend and frontend directly (normal development)

Two terminals, from the repository root.

```bash
# Terminal 1: backend
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -r requirements-ml.txt
.venv/bin/alembic current                       # checks the database connection
.venv/bin/uvicorn app.main:app --reload --port 8000
```

```bash
# Terminal 2: frontend
cd frontend
npm ci
npm run dev                                     # http://localhost:5173
```

### Option B: Docker Compose (everything local, including the database)

```bash
cp .env.example .env                            # compose reads it; DATABASE_URL is overridden
docker compose up --build                       # postgres :5432, backend :8000, frontend :5173
docker compose exec backend alembic upgrade head   # first time: create the schema
```

The compose database starts empty (register accounts from the UI, or seed it, section 6). The
backend image installs only `requirements.txt`, so **search and RAG answer 503** in this mode
unless you add the ML requirements and the model; use option A for those features.

### Check that it runs

```bash
curl http://localhost:8000/api/v1/health
# {"status":"ok","service":"brandbridge-api",...}
```

- API docs (Swagger UI): http://localhost:8000/docs
- The app: http://localhost:5173

To run a second copy on other ports, or when 8000/5173 are taken, see
[SETUP.md §7](SETUP.md#7-ports-and-running-two-copies).

### Useful operator scripts (from `backend/`)

| Command | What it does |
|---|---|
| `.venv/bin/python -m scripts.search_index status` | Rows in the search index per kind and encoder version (`rebuild` / `prune` show a dry run; add `--apply` to write) |
| `.venv/bin/python -m scripts.discovery generate-all` | Score every live campaign (the nightly job): a dry run with counts; `--apply` writes the matches |
| `python -m scripts.content_intelligence worker --watch` | Run the content models on creators' requested analyses (in the content-model environment, see [docs/content_intelligence/RUNBOOK.md](docs/content_intelligence/RUNBOOK.md)) |
| `.venv/bin/python -m scripts.train_matching_weights` | Train the matching weights (`scoring-v2`) from the labelled split; writes a candidate file (`--apply` also records it) |

More in [backend/SETUP.md §10](backend/SETUP.md#10-useful-scripts).

### URLs: local and deployed (Azure)

| | Local | Deployed on Azure |
|---|---|---|
| **Frontend (the app)** | http://localhost:5173 | https://brandbridge-ai.com (Azure Static Web Apps; default host https://blue-grass-098369100.3.azurestaticapps.net) |
| **Backend API** | http://localhost:8000 | https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net (Azure App Service, Central India) |
| **API docs (Swagger UI)** | http://localhost:8000/docs | https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net/docs |
| **Health check** | http://localhost:8000/api/v1/health | https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net/api/v1/health |

- **Frontend deployment:** every push to `main` builds and deploys the frontend through GitHub
  Actions ([.github/workflows/azure-static-web-apps-blue-grass-098369100.yml](.github/workflows/azure-static-web-apps-blue-grass-098369100.yml)),
  pointing it at the backend URL above by default (the repository variable `VITE_API_BASE_URL`
  can override it).
- **Backend deployment:** the API image is built and pushed to Azure Container Registry, then the
  App Service is switched to it, with a health check and automatic rollback
  (`scripts/deploy_api.ps1`). Steps and App Service settings:
  [infra/deployment/azure-backend.md](infra/deployment/azure-backend.md).
- The deployed backend uses the shared Supabase database, so **the published app shows real
  data**: test with your own account, not with seeded or bulk data.
- The deployed backend's `CORS_ORIGINS` must list every frontend origin that calls it, and
  YouTube / Instagram sign-in works only on the redirect addresses registered with Google and Meta
  (`https://brandbridge-ai.com/dashboard/setup/…/accounts/connect/{youtube|instagram}`).

## 6. Using the application

### Test accounts

- **Register** a new account and choose **Creator** or **Brand**: locally at
  http://localhost:5173/register, or on the deployed app at https://brandbridge-ai.com/register.
- **Local database only:** seed brand review accounts (password `BrandTest2026`):
  ```bash
  cd backend
  DATABASE_URL=postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge \
      .venv/bin/python -m scripts.seed_review_data
  ```
  This creates `brand.noaccount@example.com` (empty setup), `brand.connected@example.com`
  (accounts connected) and `brand.live@example.com` (a published brand with products and four
  campaigns). The script refuses any host other than localhost.
- To sign in as imported example creators, give them a known password with
  `python -m scripts.set_test_password --email <creator>@example.com --apply` (only
  `@example.com` accounts can be changed).

### As a creator

1. **Sign in** → the setup flow starts at **Accounts**. Connect YouTube or Instagram (needs the
   Google / Meta credentials and a registered redirect address) or **Bluesky** (works anywhere,
   it is a public lookup). The account, metrics and recent posts are imported.
2. Complete **Profile → Basics, Content, Rates, Values**. The completeness bar and "next step"
   come from the server.
3. Open **Opportunities** to see campaigns ranked for you, with the reasons for each match;
   **Apply** to send a proposal (an AI draft is offered when AI chains are on).
4. Track **Proposals** and **Collaborations**; post on the **Wall**.
5. **What you create** shows the content-model summary of your posts (topics, commercial intent,
   language).

### As a brand

1. **Sign in** → set up the **Company**, **Products** and connected brand accounts.
2. **Campaigns → New**: write the brief in your own words; the brief parser fills in the
   structured terms (budget, platforms, formats, audience) for you to **Review** and confirm.
3. **Discovery / Results** lists the matching creators with brand-side, creator-side and
   reciprocal scores and the reasons ("In a sentence" with AI chains on). **Exclusions** shows
   who was left out by which rule, and how many creators relaxing a rule would add.
4. **Invite** creators, review incoming **Proposals**, and manage **Collaborations**.
5. **Knowledge**: upload brand guidelines or documents and ask questions; answers cite the
   passages they come from (needs `RAG_ENABLED`).
6. **Search** creators by meaning or keywords.

### Using the API directly

Open http://localhost:8000/docs (or the deployed https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net/docs), call
`POST /api/v1/auth/login`, then **Authorize** with the returned access token to try any endpoint. Health checks: `GET /health`, `GET /health/ready`,
`GET /api/v1/health`.

## 7. Testing

Run these before every pull request. CI ([.github/workflows/ci.yml](.github/workflows/ci.yml))
runs the backend lint and tests and the frontend lint and build on every push and pull request.

**Backend** (from `backend/`):

```bash
.venv/bin/ruff check .                          # lint
.venv/bin/alembic heads                         # must show exactly one migration head
.venv/bin/pytest tests/unit                     # unit tests: in-memory SQLite, no network
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/bb_test \
    .venv/bin/pytest tests/integration          # PostgreSQL + pgvector integration tests
```

Unit tests read the root `.env` like the app does. If your `.env` switches features on, a few
tests that expect the defaults fail with `no such table` errors; run them with the switch off,
e.g. `MATCHING_V2_ENABLED=false .venv/bin/pytest tests/unit`. Integration tests need a local,
throwaway database, never Supabase.

**Frontend** (from `frontend/`):

```bash
npm run lint                                    # zero warnings allowed
npm test                                        # Vitest; every API call is mocked
npm run build                                   # type check + production build
```

**Manual and end-to-end checks:** [TESTING.md](TESTING.md) has step-by-step tests for YouTube,
Instagram and Bluesky sign-in and for content intelligence, including a local end-to-end run on a
throwaway database.

**Checked on 3 Dec 2026** on `main` (Apple M1, Python 3.12, Node 22):

| Check | Result |
|---|---|
| Backend `ruff check .` | passed |
| `alembic heads` | one head (`0023_rag_messages`) |
| Backend unit tests | 2,199 passed, 37 skipped, 1 failed (with `MATCHING_V2_ENABLED=false`) |
| Frontend `npm run lint` | passed, 0 warnings |
| Frontend `npm test` | 293 passed, 1 failed (37 files) |
| Frontend `npm run build` | passed |

The two failing tests are known and not caused by the docs: `tests/unit/test_worker_job.py`
(a failed model download) and the E08 test in `frontend/tests/collaborations.test.tsx`. The E08
test is already fixed on `releaseHPC`.

## 8. Further documentation and contributing

- [SETUP.md](SETUP.md), [backend/SETUP.md](backend/SETUP.md), [frontend/SETUP.md](frontend/SETUP.md): setup and every setting
- [backend/README.md](backend/README.md), [frontend/README.md](frontend/README.md): code layout, adding an endpoint or a page
- [docs/README.md](docs/README.md): architecture, matching, search, RAG, AI chains, content intelligence, ADRs
- [docs/project-structure.md](docs/project-structure.md): the folders explained for beginners
- [infra/deployment/azure-backend.md](infra/deployment/azure-backend.md): deploying the API and the nightly matching job
- [AGENTS.md](AGENTS.md): coding rules (layers, migrations, tests, secrets)
- [CONTRIBUTING.md](CONTRIBUTING.md): issues, feature branches, pull requests and review. Don't commit to `main` directly, and never commit `.env` or other secrets.
