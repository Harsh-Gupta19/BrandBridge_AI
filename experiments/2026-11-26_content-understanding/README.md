# 2026-11-26 content understanding

Research experiment: classify captions into category, subcategory, subject tags, editorial
format, intent, commercial intent and language (taxonomy `1.1-draft`, encoder
`intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98`). Plan and rules:
[docs/ml/content-understanding/PLAN.md](../../docs/ml/content-understanding/PLAN.md).

## Data source

This experiment does **not** use the freeze described in [../README.md](../README.md). Its data
is **human and AI annotations exported from the local PostgreSQL database** (the local-only
`annotation` schema joined to `public.creator_content_items`). The export is a frozen Parquet
file plus a manifest: row counts, SHA-256 hashes, source revision, split version
(`creator_profiles.ml_split`). AI-finalised labels are recorded as such and are not treated as
human verification.

## Where runs happen

Full runs happen on Google Colab, with data and outputs in a private Drive folder
(pseudonymised creator ids; no handles or names). This folder in git keeps only what describes
a run: `config.yaml` (filled in before training) and `metrics.json` per run, as in
[../README.md](../README.md). The test split is read once, in a run named `..._final-test`.

Never committed: data, Parquet files, models, checkpoints, `.env` or credentials
(`data/`, `runs/`, `models/`, `artifacts/`, `outputs/` and `*.parquet` are git-ignored).
