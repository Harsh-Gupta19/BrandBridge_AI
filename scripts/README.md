# Scripts Guide

This folder contains small local helper scripts.

Current scripts:

- `seed_data.py`: prints development sample creator and campaign JSON.
- `train_model.py`: placeholder showing planned ML feature names.
- `run_eligibility.py`: runs the deterministic eligibility rules (`app/services/eligibility.py`)
  for one campaign or every published campaign and writes `eligibility_exclusions`.
  `--dry-run` evaluates without writing.
- `build_representations.py`: embeds every creator (or `--creator <id>`, `--limit N`) with
  sentence-transformers and writes `creator_representations`, keeping old rows as history.
  Needs `pip install -r backend/requirements-ml.txt`.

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

`seed_data.py` and `train_model.py` do not touch the database. `run_eligibility.py` and
`build_representations.py` write to the database named by `DATABASE_URL` in the root `.env`
(the shared Supabase database unless you point it elsewhere), so run them from the backend
virtualenv and read their output before running again:

```bash
backend/.venv/Scripts/python scripts/run_eligibility.py --published --dry-run
backend/.venv/Scripts/python scripts/build_representations.py --limit 20
```
