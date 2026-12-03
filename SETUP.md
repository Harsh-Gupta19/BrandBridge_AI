# Setting up BrandBridge AI

This guide takes you from a fresh clone to the app running on your machine. It explains which
files you must create, which settings matter, and the mistakes that usually cost new people an
afternoon.

There are three setup guides:

| Guide | What it covers |
|---|---|
| `SETUP.md` (this file) | The whole project: what runs where, the first run, feature switches, ports, troubleshooting |
| [backend/SETUP.md](backend/SETUP.md) | Python, the database, migrations, the search model, and every backend setting |
| [frontend/SETUP.md](frontend/SETUP.md) | Node, the frontend settings, tests, building and deploying |

Rules for writing code (layers, styling, tests) are in [AGENTS.md](AGENTS.md) and
[frontend/AGENTS.md](frontend/AGENTS.md). Read them before your first pull request.

## 1. How the project fits together

```text
Browser ──► Frontend (React + Vite)          http://localhost:5173
                │  REST calls to /api/v1
                ▼
            Backend (FastAPI, Python 3.12)   http://localhost:8000
                │
                ├── PostgreSQL + pgvector     the shared Supabase database (normal setup)
                ├── E5 search model            files on your disk, for search and RAG
                └── LLM providers              Gemini / Groq, optional (otherwise template text)
```

- The **backend** is one FastAPI app (a modular monolith). It reads every setting from the
  `.env` file in the repository root.
- The **frontend** is a Vite app. It reads `VITE_*` settings from files in `frontend/`.
- The **database** is the team's shared Supabase Postgres. PostgreSQL is the source of truth for
  all marketplace data. There is no separate vector database: embeddings live in pgvector.

## 2. What you need installed

| Tool | Version | Needed for |
|---|---|---|
| Python | 3.12 | The backend. The Dockerfile and CI use 3.12. Python 3.13 is not supported. |
| Node.js and npm | 20 (what CI uses), 22 also works | The frontend. Node 25+ needs one extra flag for the frontend unit tests (see [frontend/SETUP.md](frontend/SETUP.md#6-tests)). |
| Git | any recent | |
| PostgreSQL 16 + pgvector | optional | Only to run the backend integration tests or a fully local database |
| Docker | optional | Only for `docker compose`, the local model-development databases and the worker image |

## 3. Files you must create (they are not in git)

These files hold secrets or machine-specific paths, so git ignores them. A teammate can give you
the shared secret values. Never commit any of them.

| File | Used by | How to make it |
|---|---|---|
| `.env` (repository root) | Backend, Alembic, scripts | `cp .env.example .env`, then fill in the values in [section 5](#5-the-settings-you-must-fill-in) |
| `frontend/.env.development.local` | Frontend (`npm run dev`) | Optional. Create it to switch on feature screens (see [section 6](#6-feature-switches-keep-both-sides-in-step)). Without it the frontend uses its built-in defaults. |
| The E5 search model folder | Backend search and RAG | Download it once (see [backend/SETUP.md](backend/SETUP.md#5-the-search-model-e5)) and point `SEARCH_MODEL_PATH` at it |
| `backend/app/integrations/youtube/oauth/client_secret_web.json` | YouTube sign-in | Optional. Only for connecting YouTube accounts. You can set `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` in `.env` instead. |

There is **no `backend/.env`**. The backend reads only the root `.env`, plus any variable set in
your shell, which wins over the file.

## 4. First run

Open two terminals in the repository root.

**Backend**

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -r requirements-ml.txt
.venv/bin/alembic current        # checks the database connection; should print the head revision
.venv/bin/uvicorn app.main:app --reload --port 8000
```

`requirements-ml.txt` installs PyTorch and sentence-transformers. The download is large, but
search and RAG need it.

**Frontend**

```bash
cd frontend
npm ci
npm run dev                      # http://localhost:5173
```

**Check that it works**

```bash
curl http://localhost:8000/api/v1/health
# {"status":"ok","service":"brandbridge-api","work_db":"down","freeze_db":"down",...}
```

- `"status":"ok"` means the API is up.
- `work_db` and `freeze_db` are optional local databases for model development. `"down"` is
  normal and also means "not configured".
- API docs: http://localhost:8000/docs
- The app: http://localhost:5173. Register an account and sign in.

## 5. The settings you must fill in

Most settings in `.env.example` already have working defaults. These are the ones you have to
set yourself:

| Setting | What to put | Why it matters |
|---|---|---|
| `DATABASE_URL` | The Supabase **session pooler** URL, port **5432**: `postgresql+psycopg://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require` | Port 6543 (transaction mode) is for the API only. Alembic, the content worker and the nightly jobs break on it. URL-encode special characters in the password (`python backend/tests/encrypt_pass.py`). |
| `JWT_SECRET` | A long random string | Signs sign-in tokens. Change it from `change-me`. |
| `CORS_ORIGINS` | `http://localhost:5173` (a comma-separated list or a JSON list) | The browser can only call the API from the addresses listed here. Add every port you run the frontend on. |
| `SEARCH_MODEL_PATH` | The absolute path of **your** E5 model folder | A path copied from a teammate's machine won't work. Without a model, search answers 503. |
| `SOCIAL_TOKEN_ENCRYPTION_KEY` | 32 random bytes, URL-safe base64 (the command is in `.env.example`). Use the team's shared key. | Encrypts stored social-media tokens. Every backend that shares the database must use the same key, or saved tokens can't be read. |
| `LLM_API_KEY` (Gemini), `LLM_FALLBACK_API_KEY` (Groq) | API keys | Optional. Without them, the AI features answer with template text. |

The full list of backend settings, with defaults, is in
[backend/SETUP.md](backend/SETUP.md#7-environment-variables-reference).

## 6. Feature switches: keep both sides in step

Several features are switched off by default and need a switch on **both** sides. The backend
switch turns on the API routes; the frontend switch shows the screens. If you set only one side,
you get either screens that call missing routes (404) or routes nobody uses.

| Feature | Backend (root `.env`) | Frontend (`frontend/.env.development.local`) |
|---|---|---|
| Matching v3.1 screens (D08 terms, E01–E05, B11/B12/B16) | `MATCHING_V2_ENABLED=true` | `VITE_MATCHING_V2_ENABLED=true` |
| E02 "In a sentence" AI summary, proposal drafts, brief parser | `AI_CHAINS_ENABLED=true` (also needs matching v2) | `VITE_AI_CHAINS_ENABLED=true` |
| E05 drafts through the LangGraph flow | `AI_WORKFLOW_ENABLED=true` (also needs AI chains and matching v2) | `VITE_AI_WORKFLOW_ENABLED=true` |
| Knowledge: ask your documents | `RAG_ENABLED=true` | `VITE_RAG_ENABLED=true` |
| AI sample guidelines in Knowledge | `RAG_SAMPLE_GUIDELINES_ENABLED=true` | `VITE_RAG_SAMPLE_GUIDELINES_ENABLED=true` |
| Saved Ask conversations in Knowledge | `RAG_CONVERSATIONS_ENABLED=true` (also needs RAG; migration `0023`) | `VITE_RAG_CONVERSATIONS_ENABLED=true` |
| Content-model summary on "What you create" | `CONTENT_ANALYSIS_ENABLED=true` (already the default) | `VITE_CONTENT_ANALYSIS_ENABLED=true` |

**Restart both servers after changing a switch.** Each server reads its settings only when it
starts.

**AI features and your data.** Switching on the AI features doesn't by itself make the app call
a model:
- Seeded or synthetic data goes to Gemini, and only if `LLM_API_KEY` is set.
- Real users' data goes only to Groq (`LLM_FALLBACK_*`), and only when
  `GROQ_ZDR_CONFIRMED=true`. That setting means the team has confirmed zero data retention on
  Groq's console; don't switch it on without that confirmation.
- Otherwise the feature answers with a template or the rule-based result. This is intended.

## 7. Ports, and running two copies

Default ports: frontend **5173**, backend **8000**.

To see what is already using them:

```bash
lsof -nP -iTCP:5173 -iTCP:8000 -sTCP:LISTEN
```

If another checkout of the project already uses those ports, either stop it, or run this copy on
other ports:

```bash
# backend on 8010, allowing the frontend on 5174
cd backend && CORS_ORIGINS=http://localhost:5174 .venv/bin/uvicorn app.main:app --reload --port 8010

# frontend on 5174, talking to that backend
cd frontend && VITE_API_BASE_URL=http://localhost:8010 npx vite --port 5174 --strictPort
```

A variable set in front of the command overrides the `.env` files for that run only.

**YouTube and Instagram sign-in only work on registered addresses.** Google and Meta accept only
the redirect URIs registered for them, normally
`http://localhost:5173/dashboard/setup/creator/accounts/connect/{youtube|instagram}` and the
brand versions. On any other port, connecting an account fails. Bluesky has no sign-in (it is a
public lookup), so it works on any port. Details:
[backend/SETUP.md](backend/SETUP.md#8-social-sign-in-youtube-instagram-bluesky).

## 8. The shared database: be careful

- The Supabase database is **shared by the whole team** and the published app. Treat it like
  production.
- Don't run `alembic upgrade` or `alembic downgrade` against it unless your change needs a
  migration and the team agreed. Test migrations on a local Postgres first: up, down, up again
  (the rules are in [AGENTS.md](AGENTS.md#backend-rules)).
- Tests never use Supabase:
  - Backend unit tests use in-memory SQLite.
  - Backend integration tests use the database in `TEST_DATABASE_URL`, which should be a local,
    throwaway Postgres.
  - Frontend tests mock every API call.

## 9. Running all the checks

CI runs the backend lint and tests and the frontend lint and build. Run all of these locally
before a pull request:

```bash
# Backend, from backend/
.venv/bin/ruff check .
.venv/bin/alembic heads                       # must show exactly one migration head
.venv/bin/pytest                              # add TEST_DATABASE_URL=... to include Postgres tests

# Frontend, from frontend/
npm run lint                                  # zero warnings allowed
npm test
npm run build
```

Commands for the PostgreSQL integration tests are in
[backend/SETUP.md](backend/SETUP.md#9-tests). Manual test steps for social sign-in and content
intelligence are in [TESTING.md](TESTING.md).

## 10. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| The app says it **can't reach the server** | The backend isn't running, runs on another port than `VITE_API_BASE_URL`, or the frontend's address is missing from `CORS_ORIGINS`. Check `curl <backend>/api/v1/health`. |
| You see the **old screens** for Discover, Opportunities or Search | The frontend feature switches are off. Set them in `frontend/.env.development.local` (section 6), then restart `npm run dev`. |
| An AI feature shows **template text** | Expected without `LLM_API_KEY`, or for real data without `GROQ_ZDR_CONFIRMED` (section 6). |
| **Search** answers 503 | `SEARCH_MODEL_PATH` doesn't point at the pinned E5 snapshot ([backend/SETUP.md](backend/SETUP.md#5-the-search-model-e5)). |
| **Alembic** or the worker fails on Supabase with prepared-statement or advisory-lock errors | `DATABASE_URL` uses port 6543. Use the session pooler on 5432. |
| Connecting **YouTube or Instagram** fails | You aren't on a registered redirect address (section 7), or the Google / Meta credentials aren't set. |
| `node` fails with `Library not loaded: libicu…` | Your Homebrew Node is broken. Run `brew reinstall node`, or use another Node install (for example from `/opt/homebrew/bin` on Apple silicon). |
| Many frontend tests fail with `localStorage.clear is not a function` | Node 25 or newer. Run `NODE_OPTIONS=--no-experimental-webstorage npm test`. |

## 11. Where to read next

- [docs/project-structure.md](docs/project-structure.md): the folders, explained
- [backend/README.md](backend/README.md) and [frontend/README.md](frontend/README.md): code layout and how to add an endpoint or a page
- [docs/](docs/README.md): architecture, matching, RAG, search, AI chains, content intelligence
- [CONTRIBUTING.md](CONTRIBUTING.md): branches, pull requests and reviews
