# Content understanding — Colab runners

Thin notebooks, run on Google Colab from VS Code. Each one only:

1. installs `backend/requirements-colab.txt` (then restarts the runtime once);
2. mounts the private Drive folder that holds the frozen Parquet export and its manifest;
3. calls functions from `app.ml.training.content_understanding` and writes run outputs to Drive.

Logic and its tests live in the package, not here. Notebooks are committed **without outputs**:
the `nbstripout` git filter strips them (set up once per clone, see below), and
`backend/tests/unit/test_content_understanding_skeleton.py` fails if a committed notebook still
has outputs.

```bash
backend/.venv/bin/pip install nbstripout
backend/.venv/bin/nbstripout --install   # adds the filter to this clone's .git/config
```

Data, runs and models stay on Drive or local (git-ignored here: `data/`, `runs/`, `models/`,
`*.parquet`, `.ipynb_checkpoints/`). Plan and rules: `docs/ml/content-understanding/PLAN.md`.

## Notebooks

| Notebook | Runtime | What it runs |
|---|---|---|
| `00_setup.ipynb` | any | Drive and environment check |
| `01_embed_frozen_e5.ipynb` | GPU | frozen e5 vectors (`vectors/frozen_e5_v1`) |
| `02_train_c.ipynb` | GPU | model C trials, seeds, export (`runs_p4`) |
| `03_run_A.ipynb` | CPU High-RAM | approach A trials (`runs_p3_A`) |
| `04_embed_ablations.ipynb` | GPU | Phase 6 input-ablation vectors |
| `05_phase9_refit.ipynb` | CPU High-RAM | Phase 9 one-platform refit of the finalists, C1 from its bundle, throughput (`runs_p9`) |
| `06_phase9_test.ipynb` | CPU High-RAM | Phase 9 ONE-TIME test run, locked to selection record v1 (`runs_test`) |
