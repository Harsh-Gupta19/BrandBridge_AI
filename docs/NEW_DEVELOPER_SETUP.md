# New Developer Setup Checklist

Things a developer must take care of after a fresh clone, so the app runs locally against Supabase.
Keep this file updated whenever a new gotcha is found (see "Log" at the bottom).

## 1. Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Python | **3.12** | `pyproject`/Dockerfile target 3.12. The system Python may be 3.13; use `uv venv --python 3.12`. |
| Node / npm | 20+ | Frontend is Vite 5. |
| uv (optional) | any | Fast venv + pip. |
| Docker | optional | Only for local Postgres / work DB / worker images. Not needed when using Supabase. |

## 2. Files that are NOT in git (you must supply them)

| Item | Where | How to get it |
|---|---|---|
| Root `.env` | `./.env` | Copy `.env.example`, then fill in values (see section 3). Ask a teammate for the shared secrets. |
| `backend/.env` | `backend/.env` | Small override file (DATABASE_URL, JWT_SECRET, CORS_ORIGINS, feature flags). |
| Frontend env | `frontend/.env.development.local` | Created automatically from `frontend/.env.example` by `npm run dev` (predev script) if missing. `.env.example` holds the new-UI flags (all `true`). Edit the copy to override, e.g. `VITE_API_BASE_URL`. |
| Search / embedding model (E5) | any folder; set `SEARCH_MODEL_PATH` | Pinned snapshot `encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98` of `intfloat/multilingual-e5-small`. Must match the revision used for the vectors stored in Supabase. Expected under `.local/models/output01/`. |
| Content-model release (Output01/02/03) | `.local/models/<release>/` | Only for content-intelligence worker work. `python -m scripts.fetch_models <release>`; see `docs/content_intelligence/RUNBOOK.md`. |
| YouTube OAuth client JSON | `backend/app/integrations/youtube/oauth/client_secret_web.json` | Google Cloud Console, or set `GOOGLE_CLIENT_ID/SECRET`. Only for the YouTube connect flow. |
| Freeze/work data (`BB_DATA`) | e.g. `~/brandbridge_data` | Only for model development. **Not needed to run the app.** |

## 3. Environment variables to check

- `DATABASE_URL`: Supabase **session pooler, port 5432** (`...pooler.supabase.com:5432/postgres?sslmode=require`).
  Port 6543 (transaction mode) breaks workers and Alembic. URL-encode special characters in the password.
- `JWT_SECRET`: set a real value (not `change-me`).
- `CORS_ORIGINS`: must include the frontend origin (JSON list or comma list), e.g. `http://localhost:5173`.
- `SEARCH_MODEL_PATH`: absolute path on **your** machine. A path copied from another dev (Windows or another folder) will not work.
- `BB_DATA`: only for model dev. A Windows path (`C:\Users\...`) is harmless for running the app.
- `SOCIAL_TOKEN_ENCRYPTION_KEY`: 32 random bytes, URL-safe base64. Changing it makes stored social tokens unreadable.
- `LLM_API_KEY` (Gemini), `LLM_FALLBACK_API_KEY` (Groq): needed for AI chains / RAG answers. Without them the app uses templates.
- Feature flags (backend): `MATCHING_V2_ENABLED`, `AI_CHAINS_ENABLED`, `RAG_ENABLED`. Frontend counterparts: `VITE_MATCHING_V2_ENABLED`, `VITE_AI_CHAINS_ENABLED`, `VITE_RAG_ENABLED`. Keep both sides in sync.
- Never commit `.env` files or keys.

## 4. Install and run

```bash
# Backend (from backend/)
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt -r requirements-ml.txt
.venv/bin/alembic current              # sanity check: connects to Supabase, expect 0023_rag_messages (head)
.venv/bin/alembic upgrade head         # only if behind
.venv/bin/uvicorn app.main:app --reload --port 8000

# Frontend (from frontend/)
npm ci
npm run dev                            # http://localhost:5173
```

Health check: `curl localhost:8000/api/v1/health` (`work_db`/`freeze_db` showing `down` is expected unless local model-dev DBs run).
API docs: `http://localhost:8000/docs`.

## 5. Gotchas

- **Port clash**: 8000 / 5173 may be taken by another checkout (e.g. an old copy of the project). Check with
  `lsof -nP -iTCP:8000 -iTCP:5173 -sTCP:LISTEN`. Either stop it or run on other ports:
  backend `--port 8001`, frontend `VITE_API_BASE_URL=http://localhost:8001 npm run dev -- --port 5174 --strictPort`.
  5174 is already in `CORS_ORIGINS`; other ports must be added.
- **Social OAuth (YouTube/Instagram)** redirect URIs are registered for `http://localhost:5173`. Using another port will fail the connect flow.
- **requirements-ml.txt** pulls PyTorch (large download); needed for search/embeddings.
- **Migrations touch the shared Supabase DB.** Don't run `alembic upgrade/downgrade` casually; the database is shared.
- Pooler 6543 is for the API only; workers, watcher, nightly jobs and Alembic need 5432.
- `frontend/tests`, `backend/tests`: `pytest` (in-memory SQLite) and `npm test`, no Supabase needed.

- **Old UI on Discover / Opportunities / Search**: the new screens are behind `VITE_*` flags that default to `false` in
  `frontend/.env.example`. Without `frontend/.env.development.local` you get the old UI. Set `VITE_MATCHING_V2_ENABLED=true`,
  `VITE_AI_CHAINS_ENABLED=true`, `VITE_CONTENT_ANALYSIS_ENABLED=true`, `VITE_RAG_*=true`, and **restart Vite** (env is read at startup).
  `frontend/.env.deployment.local` (committed) holds the full set of flags to copy from.

## 6. Log of setup findings

| Date | Finding |
|---|---|
| 2026-12-02 | Matching v2 is now on by default (`matching_v2_enabled=True` in `config.py`, `.env.example`). Fresh clone worked with Python 3.12 venv + `npm ci`. Supabase reachable, Alembic at head `0023_rag_messages`. `SEARCH_MODEL_PATH` pointed at the old `Project2Backup/.../.local/models/output01/encoder_fd15...` folder, which exists on this machine. Ports 8000/5173 were occupied by the Project2Backup app, so Project3 ran on 8001/5174. |
