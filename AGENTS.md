# AGENTS.md

BrandBridge AI is an IIT Bombay capstone project for an AI-powered creator-brand collaboration platform.

Rules for AI coding assistants:

1. Read `README.md` and relevant documentation before modifying code.
2. Do not add unnecessary frameworks.
3. Maintain the modular monolith architecture.
4. Do not introduce microservices without explicit approval.
5. Never commit secrets.
6. Use environment variables.
7. Use Pydantic schemas for FastAPI input/output.
8. Use SQLAlchemy 2 style.
9. Add tests for new backend behavior.
10. Keep notebooks separate from production code.
11. ML experiments belong under notebooks or training modules.
12. Do not directly place experimental notebook logic into production APIs.
13. LangGraph nodes should remain small and testable.
14. Prefer deterministic code over LLM calls where deterministic code is sufficient.
15. RAG should be used only for unstructured knowledge.
16. PostgreSQL should remain the source of truth for structured marketplace data.
17. Human approval is required for important collaboration actions.
18. External social APIs must not become mandatory dependencies for the base application.
19. Preserve backward compatibility where practical.
20. Prefer simple solutions appropriate to a five-person, 2-3 month academic project.


## Where the detailed rules are

- Frontend: `frontend/AGENTS.md` (styling with SCSS modules and `mergeClassProp`, themes, i18n,
  routing, API calls, forms, creator setup flow).
- Backend: the "Backend rules" below.

## Backend rules

1. **Layers.** Routes (`app/api/v1/endpoints`) translate HTTP and call one service method.
   Services (`app/services`) hold the business rules and own the transaction (`commit`).
   Repositories (`app/repositories`) hold all SQL and never commit. Schemas (`app/schemas`) are
   Pydantic and never import SQLAlchemy models.
2. **Database.** The shared database is Supabase Postgres (`DATABASE_URL` in the root `.env`).
   Change the schema only with an Alembic migration in `backend/alembic/versions`, with a working
   `downgrade`. Test it up → down → up on a local Postgres before running it on Supabase, and keep
   the models and migrations identical (autogenerate must show no difference). Update
   `tests/unit/test_migration_contract.py` with the new head.
3. **Creator profile API.** `GET /creators/me`, `POST /creators`, `PUT /creators/{id}` (each setup
   step sends only its own sections), `GET /creators/{id}/content`. A creator only reads or writes
   their own profile (403 otherwise). No setup step can be saved until at least one social account
   is connected (409). Completeness and the next step are computed on the server
   (`app/services/creator_setup.py`, mirrored by the frontend's `setupFlow.ts`).
4. **Social connections.** Connecting goes through `social_connections`
   (`app/services/social_connection.py`): the OAuth state, PKCE verifier and progress live in the
   database, never in process memory, so the callback can arrive on any backend. The browser only
   ever sends a `connection_id`; the server saves the account, metrics and posts it read itself,
   through the platform adapters in `app/adapters/<platform>/social_data_adapter.py`.
5. **Adapters write the social tables.** `social_accounts`, `social_metric_snapshots`,
   `creator_content_items` (with typed `view_count`, `like_count`, `comment_count`, `share_count`;
   NULL means the platform doesn't share it) and `integration_sync_logs` are written only by the
   adapters. Keep raw provider data in `metrics_json`.
6. **Tokens.** OAuth tokens are encrypted with `SOCIAL_TOKEN_ENCRYPTION_KEY` (AES-256-GCM, see
   `app/integrations/social_oauth/token_crypto.py`), never returned by an API, never logged. Every
   backend that serves an OAuth callback must use the same key.
7. **OAuth redirect URIs follow the site in use.** When starting a YouTube / Instagram
   connection, the frontend sends `redirect_uri` = its own connect dialog,
   `{origin}/dashboard/setup/creator/accounts/connect/{platform}` for creators and
   `{origin}/dashboard/setup/brand/accounts/connect/{platform}` for brands (local:
   `http://localhost:5173/…`, published: `https://brandbridge-ai.com/…`). The API accepts it only
   when `{origin}` is in `CORS_ORIGINS` and the path is exactly the dialog for that profile kind
   (`CONNECT_DIALOG_PATHS`), keeps it on the
   `social_connections` row (`payload.oauth_redirect_uri`) and sends the same one in the token
   exchange; the dialog posts the code to `/integrations/{platform}/oauth/complete`. Without
   `redirect_uri` the `.env` fallback (`YOUTUBE_OAUTH_REDIRECT_URI`, `INSTAGRAM_OAUTH_REDIRECT_URI`)
   is used, e.g. the API callback through ngrok. Platforms listed in `OAUTH_REDIRECT_FROM_ENV`
   (local only, e.g. `INSTAGRAM`, since Meta rejects `http://localhost`) always sign in with the
   `.env` redirect, normally the published creator connect page. The row keeps the profile's own
   dialog (`payload.oauth_return_to`); the page the platform returns to asks
   `GET /integrations/{platform}/oauth/return-to?state=` and, when that is another site, forwards
   the code to that creator or brand dialog
   (`frontend/src/features/creators/setup/OAuthReturn.tsx`), so the backend that started the
   sign-in finishes it, saves the account and writes the raw JSON. Both backends must share the
   database. Every site's URI must be registered exactly with Google / Meta (no extra
   `/callback`; Meta needs HTTPS). A new frontend domain needs its origin in the backend's
   `CORS_ORIGINS` and its four redirect URIs registered (creator and brand, YouTube and
   Instagram).
8. **Errors.** Services raise domain errors; routes map them to HTTP. Messages shown to users are
   plain language; details go to the log only.
9. **Tests.** New behaviour gets tests in `backend/tests/unit` (in-memory SQLite with JSONB compiled
   as JSON; see `tests/unit/test_creator_api.py`). Run `pytest` and `ruff check` before finishing.

## Content understanding experiment

Research work that classifies captions into seven dimensions (plan:
`docs/ml/content-understanding/PLAN.md`). It runs alongside the application and must not
change it.

1. **Summarise before editing.** Read the plan and the relevant code, write a short summary of
   what will change, and wait for approval before editing files.
2. **Production stays untouched.** No changes to the worker, the API, the Output01/02/03
   runtimes (`backend/app/ml/inference/output0*`), `experiments/output_0{1,2,3}/`, and no
   `model_versions` rows. Deploying a selected model is a separate, later plan.
3. **No writes to application tables or Supabase.** Read the local database only. Annotation
   changes are made only as new versions in the local `annotation` schema, never in place.
4. **The test split is never read before the one-time final test run.** The split is
   `creator_profiles.ml_split`. Tune and select on validation only.
5. **No data, models or credentials in git.** Exports, runs and checkpoints stay local or in the
   private Drive folder (pseudonymised creator ids; no handles or names).
6. **Notebooks are thin runners.** They install `backend/requirements-colab.txt`, mount Drive
   and call `app.ml.training.content_understanding`; the logic and its tests live in the
   package. Notebooks are committed without outputs.
7. **Reuse existing modules** instead of copying them: `PinnedContentEncoder`
   (`app/ml/inference/content_encoder.py`), the encoder pin in `app/core/content_policy.py`,
   the Output01 preprocessing (`app/core/output01_inputs.py`), `app/ml/evaluation/metrics.py`,
   the creator split (`app/services/creator_split.py`) and `app/ml/training/prose_groups.py`.
