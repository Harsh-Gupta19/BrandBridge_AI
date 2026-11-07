# Experiments

One folder per run: `experiments/<YYYY-MM-DD>_<short-name>/` (for example `2026-11-10_lr-baseline/`).
Each folder holds:

| file | content |
|---|---|
| `config.yaml` | what was run: copy `TEMPLATE_config.yaml` and fill it in **before** training |
| `metrics.json` | validation results (format below), written by the run |
| `artifacts/` | models, plots, predictions. Git-ignored, so keep them local or share them outside git |

Commit `config.yaml` and `metrics.json`. Never commit data, models, `.env` files or anything from `~/brandbridge_data`.

## What every run records

1. **Data:** `app.ml.bbdata.data_fingerprint()` (image tag `brandbridge-freeze:v1`, `splits_sha256`, T0,
   split seed / rules version, freeze dump sha256).
2. **Image ID:** `docker image inspect brandbridge-freeze:v1 --format "{{.Id}}"`.
3. **Code:** `git rev-parse HEAD`, and whether the working tree was dirty (`git status --porcelain`). Commit first.
4. **Features** used and **parameters** (model type, hyper-parameters, random seed, k values).
5. **Validation metrics:** NDCG@10, Precision@k and Recall@k, overall and per vertical.
6. **Low-data verticals:** `kids` and `lifestyle` have few validation campaigns (2 and 4). Report them, but flag
   them as low-data and don't select models on them.

```python
from app.ml import bbdata

fingerprint = bbdata.data_fingerprint()
train = bbdata.campaigns("train")
validation = bbdata.campaigns("validation")
bbdata.check_no_leak(train["id"], validation["id"], what="campaign ids")
candidates = bbdata.creators()               # every creator is a candidate
label_creators = bbdata.creators("pool")     # only these may carry training / validation labels
```

## Rules

- Train on `train`, tune and select on `validation`. Touch `test` (`allow_test=True`) and `pair_labels()` **once**,
  for the final reported numbers, in a run named `..._final-test`.
- `test_only` creators stay candidates but never appear in training or validation labels.
- Data comes only from the freeze (`BB_DATA`, default `~/brandbridge_data`). Never from Supabase, and never
  gold / human data.

## metrics.json format

```json
{
  "run": "2026-11-10_lr-baseline",
  "split": "validation",
  "k": [5, 10],
  "overall": {"ndcg@10": 0.0, "precision@5": 0.0, "precision@10": 0.0, "recall@5": 0.0, "recall@10": 0.0,
              "campaigns": 87},
  "per_vertical": {
    "beauty":    {"ndcg@10": 0.0, "precision@10": 0.0, "recall@10": 0.0, "campaigns": 18, "low_data": false},
    "kids":      {"ndcg@10": 0.0, "precision@10": 0.0, "recall@10": 0.0, "campaigns": 2,  "low_data": true},
    "lifestyle": {"ndcg@10": 0.0, "precision@10": 0.0, "recall@10": 0.0, "campaigns": 4,  "low_data": true}
  }
}
```
