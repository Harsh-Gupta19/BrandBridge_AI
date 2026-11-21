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
- `build_representations.py`: embeds every creator (or `--creator <id>`, `--limit N`) with
  `intfloat/multilingual-e5-small`, adds the language profile, and writes
  `creator_representations`, keeping old rows as history. Needs PyTorch, so it runs in the ML
  container: `docker compose --profile ml run --rm ml python scripts/build_representations.py`
  (see `docs/matching/README.md`, section 13).
- `probe_brief.py`: read-only. Encodes a campaign brief (or `--text "..."`) and lists the
  closest creators by embedding, eligible ones only unless `--all`. Same container.
- `probe_categories.py`: read-only. Which categories a bio or post belongs to, from the
  category centroids and the nearest creators of the current vectors (`--text`, `--creator`,
  `--evaluate` for a leave-one-out table). Same container; the same logic backs
  `POST /ml/category-probe` and the dev page `/dashboard/dev/category-probe`.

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
