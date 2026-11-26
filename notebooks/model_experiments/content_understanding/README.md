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
