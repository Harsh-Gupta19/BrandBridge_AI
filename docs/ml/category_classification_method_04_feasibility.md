# Method 04 implementation and feasibility record

13 November 2026. Exact method: `category_classification_method_04_FINE_TUNED_EMBEDDINGS`.
See the [implementation guide](category_classification_method_04_FINE_TUNED_EMBEDDINGS.md)
for configuration, design, outputs, execution gates and every next-stage command.

## Executed locally

- Verified raw dataset SHA256 `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`
  and split SHA256 `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`
  using the existing immutable-input contract. Train 26,708; Development 6,986;
  original 23 labels; pool-only eligibility and creator/identity/group isolation.
- Verified Method 02 archive checksums, encoder/tokenizer revision
  `d128750597153bb5987e10b1c3493a34e5a4502a`, and resolved the already-present E5
  snapshot. Its 1,112,201,288-byte safetensors matches the archived SHA256. No
  download, real encoder training or large-model load was needed on this Mac.
- Audited seed-42 epoch-0 triplets twice. Both produced identity
  `8adce821dd63413168bff3a570192491cfd82a2147c59e28bae4d5045f3292b6`.
  Initial audit took 12.65 s; repeated audit 14.69 s.
- Sampling: 26,702 valid / 26,708 attempted anchors; six Sustainability anchors have
  no valid positive, with no relaxed fallback. Unique posts used in any role:
  26,707. Independent groups: 636. Sustainability has no metric anchors; all its
  original captions remain available for classifier fitting.
- Latest audit directory:
  `experiments/category_classification/outputs/method04/2026-11-13_121639_category_classification_method_04_FINE_TUNED_EMBEDDINGS_audit_f5520ee8/`.
  Sampling outputs and post IDs remain private in ignored outputs. The tracked
  [per-category aggregate](category_classification_method_04_sampling.csv) has no captions/IDs.
- Focused Method 01/02/03/04 and audit tests: **64 passed, 1 skipped**, 42.94 s.
  The skip belongs to an existing test. New Method 04 coverage includes complete
  tiny-model classifier orchestration and reports, plus full/partial accumulation.
- Ruff: all checks passed. `git diff --check`: passed.
- Transfer ZIP verified: 76 members, all SHA256s checked; every Python member and
  notebook code cell compiles. Notebook outputs are empty.

Exact commands included:

```bash
python scripts/train_method04.py audit
python scripts/package_method04_colab.py
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 MPLCONFIGDIR=/tmp/brandbridge-method04-matplotlib \
  python -m pytest --confcutdir=backend/tests/unit \
  backend/tests/unit/test_fine_tuned_embeddings.py \
  backend/tests/unit/test_frozen_embeddings.py \
  backend/tests/unit/test_transformer_classification.py \
  backend/tests/unit/test_category_classification.py \
  backend/tests/unit/test_category_audit.py -q
ruff check backend/app/ml/training/category_classification/category_classification_method_04_FINE_TUNED_EMBEDDINGS \
  scripts/train_method04.py scripts/package_method04_colab.py backend/tests/unit/test_fine_tuned_embeddings.py
git diff --check
```

These used `/opt/anaconda3/envs/brandbridge/bin/python` and the corresponding Ruff.

## GPU blocker and private handoff

Local Torch 2.15.0 reports `torch.cuda.is_available() == False`. The 8 GB Mac is not
an authorised full-training target. No connected Colab execution tool is available;
**no real GPU smoke timing, peak VRAM, or real E5 gradient update is reported**.
Tiny fixture updates are correctness checks, not hardware feasibility evidence.

Open [the Colab notebook](../../notebooks/model_experiments/BrandBridge_Method04_Colab.ipynb),
select T4, and upload this **private** bundle to your own Drive inputs folder:

`experiments/category_classification/outputs/colab_bundles/BrandBridge_Method04_Colab_20261113T121732Z_b2835dc3.zip`

Bytes: 259,517,059. SHA256:
`49c64f522f70b897e2633c3b200a3a89a468d09782cc5cf68a9591fbdf76bad2`.

Edit the ZIP path and run through the disposable GPU smoke only. No uploading or
external compute provisioning has been performed by this task. The ZIP carries the
unchanged pool dataset and minimal archived comparison evidence; it is not a complete
backup of earlier models/caches. Keep your existing backups.

Full training, full extraction, LR baseline/search, Test, database access and
production integration have not run. No commit, push or deployment was performed.
Previous model/data/cache sources and root AGENTS.md were not changed.

## Qualified next-stage budget and interpretation

One real epoch would use 26,702 triplets = 80,106 text sequences and 3,338 optimiser
updates, including the partial final window. Plan 10–15 GB free runtime/storage space;
actual FP32 peak GPU memory must be measured with three dynamically padded sequences
per triplet. The provisional T4 planning range is several hours, roughly 3–8 hours
for metric learning, **not an E5 measurement or guarantee**. Loading, extraction of
33,694 embeddings, checkpoint I/O, fitting and reporting add time. Use the smoke's
synchronised timing and caveats before committing compute units.

Unknown label quality, synthetic-data dominance, cross-split heuristic template
overlap, small public-observable/rare-category support, same-label heterogeneity and
cross-category semantic overlap remain material. No embedding result, classifier
improvement, campaign retrieval benefit or final Test score is claimed.
