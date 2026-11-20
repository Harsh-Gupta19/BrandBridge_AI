# Scripts Guide

This folder contains small local helper scripts.

For the Global Search schema changes and manual Supabase deployment steps, use the
[database handover](../docs/search/SUPABASE_HANDOVER.md).

Current scripts:

- `local_search.py`: configures Docker search, pins E5, migrates and writes database
  representations, tests actor-ID scenarios and starts the read-only API. Its `opportunities`
  subcommand accepts a creator profile ID for read-only campaign recommendations with separate
  brand/creator fit, harmonic ranking and a default creator-fit gate of 0.5. See
  [global search](../docs/search/README.md) and
  [manual opportunities testing](../docs/search/README.md#manually-test-creator-opportunities).
  Existing commands default to Docker; `--database supabase` before the subcommand selects
  root `.env` with enforced read-only transactions. Supabase indexing/migration is not permitted
  through this CLI.

- `seed_data.py`: prints development sample creator and campaign JSON.
- `train_model.py`: placeholder showing planned ML feature names.
- `run_eligibility.py`: runs the deterministic eligibility rules (`app/services/eligibility.py`)
  for one campaign or every published campaign and writes `eligibility_exclusions`.
  `--dry-run` evaluates without writing.

## Rules For Scripts

- Keep scripts small and easy to read.
- Do not put production business logic only in scripts.
- Do not commit secrets.
- Do not make scripts depend on real external APIs unless clearly documented.

## Running Scripts

From the repository root:

```bash
python3 scripts/seed_data.py
python3 scripts/train_model.py
```

`seed_data.py` and `train_model.py` do not touch the database. `run_eligibility.py` writes to
the database named by `DATABASE_URL` in the root `.env` (the shared Supabase database unless you
point it elsewhere), so run it from the backend virtualenv and read its output before running
again:

```bash
backend/.venv/Scripts/python scripts/run_eligibility.py --published --dry-run
```
