# POC Testing Checklist

## 1. Start FastAPI

```powershell
cd C:\BrandBridgeAI\BrandBridge_AI\backend
uvicorn app.main:app --reload --port 8000
```

Open:

```text
http://localhost:8000/docs
```

Confirm the `social-oauth` routes appear.

## 2. Open the UI

```text
http://localhost:8000/api/v1/integrations/social/ui
```

You should see three independent cards:

- YouTube — Public lookup + Connect with Google
- Instagram — Public lookup + Connect with Meta
- Bluesky — Public lookup + Connect with Bluesky

## 3. YouTube

Enter a handle or channel URL.

- Public lookup should return the channel information.
- Connect with Google should open the Google OAuth authorization page.
- After authorization, the callback verifies the selected channel and writes combined data.

## 4. Instagram

Enter the Professional Instagram handle.

- Public lookup returns an explicit `not_available` result under the current Instagram Login setup.
- Connect with Meta opens the Meta OAuth authorization page.

For the current local tunnel, configure the exact callback URI:

```text
https://YOUR-NGROK-HOST/api/v1/integrations/instagram/callback
```

## 5. Bluesky

Enter a handle such as `creator.bsky.social`.

- Public lookup calls the public Bluesky profile API.
- Connect opens the public profile in a new tab.

No OAuth is used for Bluesky in this POC.

## Content intelligence

The commands that produced the counts in
[docs/content_intelligence/TEST_REPORT.md](docs/content_intelligence/TEST_REPORT.md). Run from
`backend/` in the project environment unless stated.

### Backend unit tests

```bash
pytest tests/unit -q
```

The model runtimes are stubbed; no model bundle is needed. The three ML-fixture test files
(`test_output01_ac_runtime.py`, `test_output02_commercial.py`, `test_output03_language.py`) are
collected only when torch and pyarrow are installed (`requirements-ml.txt`); the pytest header says
when they are left out. With the staged model bundles configured, the real-bundle checks run too:

```bash
set -a; source ../.local/runtime.env; set +a   # OUTPUT0x_* paths, see docs/content_intelligence/RUNBOOK.md
pytest tests/unit -q
```

### Backend integration tests (PostgreSQL + pgvector)

They need an **empty** database (each test migrates its own schema and rolls back; a `public` schema
that already holds tables makes them fail). A throwaway container:

```bash
docker run -d --name bb-test-db -e POSTGRES_USER=bbtest -e POSTGRES_PASSWORD=<throwaway> \
  -e POSTGRES_DB=bbtest -p 127.0.0.1:<port>:5432 pgvector/pgvector:pg16
docker exec bb-test-db psql -U bbtest -d bbtest -c "CREATE DATABASE bbtest_it"
TEST_DATABASE_URL=postgresql+psycopg://bbtest:<throwaway>@127.0.0.1:<port>/bbtest_it \
  pytest tests/integration -q
docker rm -f -v bb-test-db
```

### Lint, migrations

```bash
ruff check .
alembic heads          # single head: 0015_content_intelligence
```

Models against migrations (on a database at head; expect 0 differences):

```python
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
import app.models  # noqa: F401
from app.database.base import Base

with sa.create_engine("<database at head>").connect() as conn:
    ctx = MigrationContext.configure(conn, opts={"compare_type": True})
    print(compare_metadata(ctx, Base.metadata))   # []
```

### Frontend

From `frontend/`:

```bash
npm run lint
npm test
npm run build
```

### Local end-to-end check (real models, throwaway database)

1. Fetch and stage the models and create the three environments
   ([RUNBOOK](docs/content_intelligence/RUNBOOK.md) sections 1–2).
2. Start a throwaway database (for example a container from the freeze image on a free localhost
   port) and confirm `alembic_version` is `0014_search_representations`; then `alembic upgrade head`.
3. With `DATABASE_URL` pointing at it and the runtime paths loaded:

```bash
python -m scripts.content_intelligence register-models --trained-at-01 <date>
../.local/venvs/output01/bin/python -m scripts.content_intelligence worker --creator <id> --creator <id> --creator <id>
python -m scripts.content_intelligence refresh-summaries --model-ids <3 candidate ids> --creator <id> ...
python -m scripts.content_intelligence build-clusters --role passage --model-ids <3 candidate ids> --creator <id> ...
```

4. Check predictions per output type, the summaries, the clusters and
   `GET /api/v1/creators/{id}/content-analysis`; delete one creator and confirm the content tables
   keep only the other creators' rows; remove the throwaway database. Report counts and label ids
   only, never captions.
