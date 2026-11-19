# Annotation v1.1: implemented training and matched validation comparison

Policy: `complete_within_detailed_finalized_v1.1`; taxonomy v1.0. Only head supervision and its declared loss weighting change. Use the original 128-token frozen E5 embeddings. Historical database, datasets, encoder caches, head modules, runs, selection and Test results remain unchanged.

## Completed locally

- Separate versioned namespace: `experiments/output_01/portable_v11/brandbridge_output01_v11/`. Historical modules are copied with explicit upstream source hashes; original modules remain untouched. The old package namespace is also included in the code ZIP solely for loading historical pickle classes.
- Strict Train/validation package, cache completion and post-ID/input/order verification. New supervision is explicitly bound to the old feature cache; old supervised-cache references do not become the new label contract.
- LR uses TRAIN raw-count class balancing multiplied by the v1.1 cell weights. Class balancing is explicit so newer sklearn behavior cannot cancel the 0.3 negative weight.
- MLP uses finite elementwise BCE with weighted-mean reduction for observed cells. Existing architecture, seed, optimizer, dropout, coefficients, batch size, early stopping and threshold protocol remain unchanged. Shared-trunk effects can change even category predictions despite category supervision being unchanged.
- Atomic verified checkpoint generations, complete-run resume and release/config/data/cache/environment binding. Exact resume tested on tiny synthetic data.
- Persisted validation predictions; same-mask unweighted metrics; home/cross-cutting tag reporting; per-label CSV/JSON; full single-label confusion CSVs; language/platform/provenance/hashtag/word-bucket breakdowns with n<30 suppression.
- Old LR/MLP retain saved thresholds. New LR/MLP use only validation-fitted thresholds. All four are evaluated on the same v1.1 validation population. Paired component bootstrap uses 1,000 resamples/seed42 and retains coverage caveats. New winner selection is highest eligible point score among the two NEW runs, with deterministic tie handling and a near-tie caveat; historical selection is preserved.
- Separate frozen new head bundle with hashed model, thresholds, taxonomy and bindings. This does not deploy or replace the historical portable inference bundle.
- Training-only starter ZIP and thin Colab notebook. No internal Test rows, dumps, credentials, .env, unrelated application files or encoder downloads.

## Artifacts

Release version: `output01_annotation_v11_678478a9ec34`.

Starter ZIP:
`.local/output_01/annotation_v11/training_release_20261119T081609772409Z/output01_annotation_v11_678478a9ec34_starter.zip`

Starter SHA256:
`6cb69f49be9bf2fe8510a55ab295389551428f945395963701f8037f16fe33a3`

Release manifest SHA256:
`729ec17607e8d79f465d1a261e9a8495782c69764c571e9287b91de490a4f7f2`

Notebook:
`notebooks/model_experiments/BrandBridge_Output01_Annotation_v11_Training.ipynb`

The new labels/masks are taken from:
`.local/output_01/annotation_v11/snapshot_20261119T075103514088Z/train_validation/`.

`TRAINING_LATEST.json` outside frozen directories identifies the ready release. Earlier preparation releases remain historical and must not be substituted based on directory dates.

## User-run Colab execution

1. Upload the starter ZIP directly into the existing `MyDrive/BrandBridge_Output01_FrozenE5_v1/` project root. No need to manually extract it: the notebook config cell extracts only its own version folder into the explicitly configured `project/code/` destination if absent.
2. Open the linked new notebook in VS Code with a Colab Python3.12 GPU kernel, or directly in Colab. Run All. LR, MLP and final comparison are enabled for the requested workflow. Audit assertions run before fitting. Set flags False only for an audit-only session.
3. The isolated virtualenv stages code/data/caches under `/content/brandbridge_annotation_v11/<release>/`. Global Colab packages are not uninstalled or modified; kernel restart is unnecessary.
4. New models/checkpoints save under `project/runs_annotation_v11/<release>/`. New reports and the selected head bundle save under `project/reports_annotation_v11/<release>/`. The final cell prints exact paths.
5. Kernel interruption: rerun setup/staging then training. The notebook state records run IDs before fitting and resumes verified generations. An existing run without any committed generation is retained and requires a fresh explicitly chosen run ID, never a destructive reset.

Prefilled immutable existing caches:

- Train: `caches/777a1fe4fa81d219484a1c95c63a9de2e56ca61b7fa4f54c3396f58a7d202e34/train`
- Validation: `caches/e1b69be7c8f8015faeee957fe161054720b522880f7bdd5bbb3ce64ecba63a59/validation`

Prefilled historical models:

- `runs/lr_20261118T164218841437Z_46ecf904`
- `runs/mlp_20261118T164904369933Z_0a2f4ca4`

Both cache and run folder identities were confirmed via read-only Drive tools. Their actual vector/model bytes are not available in the local workspace; local Drive project mounts were absent. This API session has no Colab execution connection. **Real retraining, baseline re-scoring and final comparison have not been executed.** Fixture tests and static notebook checks are not real model results.

## CLI and reproducibility

Local entry point: `scripts/train_output01_annotation_v11.py` (requires explicit local package/cache paths). Portable entry point: `python -m brandbridge_output01_v11.head_cli` with the code ZIP on PYTHONPATH.

Commands: `audit-inputs`, `train-lr`, `train-mlp`, `compare-validation`. All require `--package`, `--train-cache`, `--validation-cache`. Training additionally requires `--execute-full-run`, `--local-root`, `--save-root`, with `--run-id` for a new planned ID or `--resume-run-id` for a committed run. Comparison requires exact `--old-lr`, `--old-mlp`, `--new-lr`, `--new-mlp`, and a separate `--save-root`; it never fits. No internal Test CLI command exists.

Rebuild release (without training):

```bash
/opt/anaconda3/envs/brandbridge/bin/python scripts/prepare_output01_v11_training.py \
  --package .local/output_01/annotation_v11/snapshot_20261119T075103514088Z/train_validation \
  --output-root .local/output_01/annotation_v11
```

Pinned hosted stack: torch2.6.0, numpy2.2.6, pyarrow26.0.1, sklearn1.6.1, scipy1.15.3, joblib1.4.2, PyYAML6.0.3, threadpoolctl3.6.0, regex2024.11.6. Isolated environment bootstrap: virtualenv20.29.1. No model/encoder training or 256-token experiment is part of this comparison.

## Verified populations and checks

All **84,496 actual Train/validation rows** passed the new target decoder against stored targets/masks/weights without fitting or opening internal Test:

| Head | Train | Validation |
|---|---:|---:|
| Category | 75,346 | 9,150 |
| Subcategory | 50,630 | 6,089 |
| Subject tags | 52,852 | 6,477 |
| Editorial format | 52,852 | 6,477 |
| Intent | 48,061 | 5,851 |

**221 Output01 regression tests passed**, including ten v1.1 training/release tests; final focused tests also passed after notebook/bootstrap and runtime-binding refinements. Scoped Ruff passed. A fixture-only end-to-end run fitted tiny synthetic LR/MLP heads, resumed a checkpoint, generated four aligned reports and froze a selection. Portable code imported from an extracted ZIP without the repository; no encoder imports were present. Actual release/package checksums and ZIP CRCs passed; the upload ZIP contains Train/validation only.

No new accuracy claims can be made yet. Tag/format references remain proxy: rule-derived from human annotations, with negatives = absence within detailed-finalized. Internal Test was previously explored under the historical experiment; future new-model validation selection and any later Test reporting must retain that history. External unseen confirmation remains untouched.
