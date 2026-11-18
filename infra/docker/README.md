# Docker Infrastructure

Docker Compose is currently the local development target.

The stack includes:

- React frontend
- FastAPI backend
- PostgreSQL with pgvector

Do not add Kubernetes or extra infrastructure until the project has a concrete need.

## Model development: freeze and work databases (local only)

| Container | Image | Port | Use |
|-----------|-------|------|-----|
| `freeze` | `brandbridge-freeze:v1` | 127.0.0.1:5433 | Read-only `trainer` login (`FREEZE_DATABASE_URL`) |
| `brandbridge-work` | `pgvector/pgvector:pg17` | 127.0.0.1:5435 | Writable copy of the freeze (`WORK_DATABASE_URL`) |

Neither is Supabase. To create the work database, set `WORK_POSTGRES_PASSWORD` and
`WORK_DATABASE_URL` in the root `.env`, then run:

```powershell
.\scripts\restore_work_db.ps1          # or: scripts/restore_work_db.sh
```

It starts `docker-compose.work.yml`, and restores `brandbridge_freeze_v1.dump`, checking its sha256
first (never the raw dump). It applies the freeze's `clamp_t0.sql` and `splits` schema and records the
image and splits sha in `public.work_meta`. Last, it checks the row counts and `alembic_version`
against the freeze. Pass `-Reset` / `--reset` to recreate it. `GET /health` reports `work_db` and
`freeze_db`.
