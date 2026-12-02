# Backend Guide

The backend is one FastAPI application (a modular monolith, Python 3.12). It serves the REST API
under `/api/v1` for the BrandBridge AI frontend: accounts, creator and brand setup, social
connections, campaigns, matching and recommendations, search, proposals, collaborations, the
wall, notifications, knowledge (RAG) and the AI features.

- **Setup** (Python, the database, migrations, the search model, every environment variable):
  [SETUP.md](SETUP.md)
- **Rules** (layers, migrations, tests, secrets): the "Backend rules" in [../AGENTS.md](../AGENTS.md)
- **API reference:** http://localhost:8000/docs while the backend runs locally, the deployed API's
  https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net/docs, and [../docs/api](../docs/api/README.md)
- **Deployed API (Azure App Service):** https://brandbridgeai-api-dsf5bwe0bag6a4cq.centralindia-01.azurewebsites.net (health: `/api/v1/health`); deployment steps in
  [../infra/deployment/azure-backend.md](../infra/deployment/azure-backend.md)

## Run, test and lint

From `backend/`:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -r requirements-ml.txt
.venv/bin/uvicorn app.main:app --reload --port 8000     # http://localhost:8000/docs

.venv/bin/ruff check .                                  # lint
.venv/bin/alembic heads                                 # must show exactly one migration head
.venv/bin/pytest tests/unit                             # unit tests (in-memory SQLite)
TEST_DATABASE_URL=postgresql+psycopg://… .venv/bin/pytest tests/integration   # local Postgres only
```

The backend reads its settings from the **root** `.env` (there is no `backend/.env`); a variable
set in the shell wins. Unit tests read it too: if your `.env` switches features on, run them with
the switch off, e.g. `MATCHING_V2_ENABLED=false .venv/bin/pytest tests/unit`.

Health checks: `GET /health`, `GET /health/ready`, `GET /api/v1/health`.

## How a request flows

```text
API route (app/api/v1/endpoints) → service (app/services) → repository (app/repositories) → PostgreSQL
```

- **Routes** translate HTTP and call one service method. They map domain errors to HTTP status
  codes.
- **Services** hold the business rules and own the transaction (`commit`).
- **Repositories** hold all SQL (SQLAlchemy 2 style) and never commit.
- **Schemas** (`app/schemas`) are Pydantic and never import SQLAlchemy models.

## Folder structure

```text
backend/
├── app/
│   ├── main.py            The FastAPI app: lifespan warm-ups, CORS, /health, the /api/v1 router
│   ├── api/
│   │   ├── deps.py        Shared dependencies: database session, current user, role checks
│   │   └── v1/            router.py and endpoints/: auth, creators, brands, campaigns, proposals,
│   │                      collaborations, recommendations, search, matching, knowledge, ai,
│   │                      ai_workflow, taxonomy, integrations, social_connect, documents,
│   │                      wall, notifications, health
│   ├── core/              config.py (every setting), security.py (JWT, passwords), errors.py,
│   │                      logging.py, timing.py, content_policy.py (pinned encoder revision),
│   │                      matching/config/ (versioned, hash-pinned matching rules and weights),
│   │                      taxonomy/
│   ├── database/          base.py, session.py (engine and sessions), engine_options.py
│   ├── models/            SQLAlchemy models (users, profiles, campaigns, proposals, matches,
│   │                      documents and chunks, social accounts, content intelligence, wall, …)
│   ├── schemas/           Pydantic request and response models
│   ├── repositories/      All SQL
│   ├── services/          Business rules, e.g. discovery.py (matching and recommendations),
│   │                      pair_scoring.py, search.py, retrieval.py and knowledge_answer.py (RAG),
│   │                      campaign.py, creator_setup.py, social_connection.py
│   ├── ai/                llm/ (providers, structured output), chains/ (LangChain chains),
│   │                      agents/ (LangGraph workflow), rag/, embeddings/ (E5 encoder),
│   │                      prompts/, tools/, routing.py (which provider sees which data)
│   ├── adapters/          YouTube, Instagram, Bluesky: the only writers of the social tables
│   ├── integrations/      social_oauth/ (OAuth flows, encrypted tokens), youtube/, instagram/, bsky/
│   ├── ml/                Matching models and data: features/, training/, inference/,
│   │                      evaluation/, labels/, content/, dataset splits
│   └── modeldev/          Model-development helpers (frozen data checks and loading)
├── alembic/versions/      Migrations 0001 … 0023 (one head)
├── scripts/               Operator and evaluation scripts (see below)
├── tests/unit/            Unit tests: in-memory SQLite (JSONB compiled as JSON), no network
├── tests/integration/     PostgreSQL + pgvector tests (skipped without TEST_DATABASE_URL)
├── requirements*.txt      Dependencies (below)
├── pyproject.toml         Ruff and pytest configuration
├── Dockerfile             API image
└── Dockerfile.worker      Content-model worker image
```

## Useful scripts

Run from `backend/` with `.venv/bin/python -m scripts.<name>`. Most scripts that write show a dry
run first and need `--apply` (often with a typed confirmation), but not all of them ask: read a
script's docstring before running it against a shared database.

| Script | What it does |
|---|---|
| `discovery generate-all` | Scores every live campaign (the nightly matching job) |
| `search_index status` / `rebuild` / `prune` | The search vectors on the pinned E5 encoder |
| `content_intelligence worker --watch` | Runs the content models on requested analyses (in the content-model environment, [RUNBOOK](../docs/content_intelligence/RUNBOOK.md)) |
| `train_matching_weights` | Trains the matching weights (`scoring-v2`) as a candidate |
| `evaluate_matching`, `eval_retrieval`, `evaluate_ai_chains` | Offline evaluation of matching, retrieval and the AI chains |
| `seed_review_data` | Brand review accounts for a **local** database only (refuses any other host) |
| `set_test_password` | Gives imported `@example.com` creators a password you know |

More in [SETUP.md §10](SETUP.md#10-useful-scripts).

## Database and migrations

- The shared database is Supabase Postgres (`DATABASE_URL` in the root `.env`, session pooler on
  port 5432). It is shared by the whole team: don't run migrations or seed scripts against it.
- Change the schema only with an Alembic migration in `alembic/versions/`, with a working
  `downgrade`. Test it on a local Postgres first (up, down, up), keep the models and migrations
  identical, and update `tests/unit/test_migration_contract.py` with the new head.
- The current head is the newest file in `alembic/versions/` (`0023_rag_messages` at the time of
  writing). `alembic current` shows the database's revision.
- `postgresql://` and `postgres://` URLs are normalised to `postgresql+psycopg://`. URL-encode a
  password with special characters (`python tests/encrypt_pass.py`).

Details: [../docs/architecture/database-migrations.md](../docs/architecture/database-migrations.md).

## Adding an endpoint

1. Define the request and response schemas in `app/schemas/`.
2. Add the business logic to a service in `app/services/` (it owns the commit).
3. Add any SQL to a repository in `app/repositories/`.
4. Add the route to the area's module in `app/api/v1/endpoints/`; register a new module in
   `app/api/v1/router.py`.
5. Add tests in `tests/unit/` (and `tests/integration/` if it needs Postgres features).
6. Run `ruff check .` and `pytest`.

## Dependencies

| File | Contents |
|---|---|
| `requirements.txt` | Runtime: FastAPI, Uvicorn, Pydantic and pydantic-settings, SQLAlchemy, Alembic, psycopg, pgvector, PyJWT, bcrypt, cryptography, pandas, numpy, scikit-learn, XGBoost, LangChain, langchain-openai, LangGraph, Google API clients, requests, pypdf, faster-whisper |
| `requirements-ml.txt` | `requirements.txt` + sentence-transformers (PyTorch) and pyarrow: needed for search, RAG and content intelligence |
| `requirements-dev.txt` | `requirements.txt` + pytest, pytest-cov, httpx, Ruff, openpyxl |
| `requirements-worker.txt`, `requirements-output01-ac.txt` | The content-model worker and one model's runtime |

The AI features call Gemini or Groq only when their keys are set; without them they answer with
template text or the rule-based result. External social APIs are optional: the base application
works without them.
