# Intent diagnostics first; controlled v1.2 model experiments

The annotation/mask contract stays `complete_within_detailed_finalized_v1.1`; taxonomy stays v1.0. Original labels, source databases, frozen datasets, embeddings, v1.1 runs, selection and historical Test results are preserved. Model/training-contract variants are separately versioned as v1.2 experiments. No real-data fitting or per-epoch recovery has yet run in this new workflow.

## Completed read-only findings

The saved historical and v1.1 MLP histories, selections and TRAIN support/weight files were read from Drive. Independent LR intent confusion tables use the same 5,851 eligible v1.1 validation examples, including 380 true Unclear labels.

| Diagnostic | Historical | v1.1 |
|---|---:|---:|
| Intent-Unclear TRAIN count | 1,902 | 1,902 |
| Intent-Unclear balanced weight | 3.610861 | 3.609809 |
| LR Unclear predictions | 857 | 864 |
| LR intent macro-F1 | 0.592778 | 0.593391 |
| MLP selected epoch, human numbering | 16 | 10 |
| Epochs retained in history | 21 | 15 |
| Intent TRAIN loss at matched epoch 10 | 0.634654 | 0.638748 |

Materially changed numerical class weights do not explain the regression. Stable LR behaviour supports an MLP-specific pathway but does not prove a unique cause. Shared-trunk interaction and checkpoint selection both remain hypotheses. Similar average TRAIN losses do not prove equivalent validation decisions.

The old logs did **not** save per-epoch validation intent F1 or Unclear counts. Every epoch has a saved checkpoint generation, so CPU inference can recover those values without fitting. Native combined checkpoint scores used different historical mask populations and must not be compared as if identical metrics.

Evidence and local report:

`.local/output_01/ablation_v12/intent_log_diagnostic_20261119/`

Files include `read_only_findings.json`, `intent_diagnostic.html`, histories, selections, actual saved weight files, LR confusion tables and `epoch_log_inventory.csv`. No captions/Test were needed for this read-only inspection.

## Stage 1: CPU per-epoch reconstruction

`brandbridge_output01_v12.intent_diagnostics` loads the saved **current-epoch model**, never its retained `best_state`, and evaluates intent on the common frozen v1.1 validation masks. It reports all-eligible and public-observable scores/counts, selected checkpoint flags and diagnostic best-intent epochs. It does not replace a selected model or change early stopping retrospectively.

Source/cache/model/code/runtime identities are checked. Each completed epoch is saved independently; interrupted runs resume verified cached results. Missing epochs are disclosed and block the later fitting workflow. Finished diagnostics are sealed; incompatible sources/code need a new output directory. No encoder loading, fitting, threshold changes or Test access.

Expected real generations: historical 21 epoch checkpoints plus final generation; v1.1 15 epoch checkpoints plus final generation. Human epoch 16 is saved zero-based epoch 15; human epoch 10 is saved zero-based epoch 9.

## Predeclared training experiments, separately enabled

All are MLP variants against frozen `mlp_v11_20261119T083901Z_0ce41602`. Historical MLP remains a benchmark. Encoder, 128-token vectors, labels, masks, splits, seed42, architecture, optimizer and bounds stay fixed except the single declared factor.

| Variant | Single factor |
|---|---|
| I | Intent loss coefficient 1.0 → 2.0; no private layer or other architecture change |
| A | Cross-cutting negative TRAIN cell weight 0.3 → 1.0 |
| B | Tag BCE positive-class balancing disabled; cell weight remains 0.3 |
| C | Deployment suppression of every tag with <20 validation positives; no training |
| D | Intent weights become square-root inverse frequency, normalized to mean eligible TRAIN row weight 1 |
| S | Exclude explicitly SYNTHETIC TRAIN rows; keep unknown provenance and disclose counts |

D is a general over-prediction mitigation experiment, not an explanation of a changed class-frequency distribution. Its normalized Unclear weight is approximately 2.0844 on the full v1.1 Train population, versus balanced 3.6098. Unsupported intent classes retain zero class weight. This normalization keeps the average intent TRAIN weight at 1, avoiding an implicit head-coefficient change.

I/A/B/C/D/S retain the v1.1 all-eligible-validation checkpoint criterion, threshold fitting and mean-five-head selection score. Public-observable metrics are reported first, synthetic separately. No seed search or unplanned parameter sweep. Every new training epoch also logs intent macro-F1 and Unclear counts by all/public population, without using the extra diagnostic metrics to change selection.

### C suppression details

C transforms the saved v1.1 MLP bundle: exact weights/checkpoint/numeric thresholds are retained. Only emitted tags are suppressed. Full taxonomy targets and observation masks remain; missed positives count as false negatives. Ranking diagnostics retain the original full constrained probabilities, separately from emitted-label scoring.

The manifest records tag ID, validation positive count, support population and:

`suppressed: insufficient validation support (<20)`

All tags are considered, not just cross-cutting tags. Re-enabling is automatically recomputed when a **new frozen validation/model version** supplies enough support; an existing immutable bundle never hot-enables itself from live DB counts. v1.1 output code does not know this new suppression metadata; use the v1.2 prediction functions for these bundles.

## Later phases and selection

After the isolated runs:

1. Train `PUBLIC_SELECTION`: baseline factors unchanged; only early stopping, threshold fitting and selection use public-observable validation.
2. Predeclared combination criterion: each isolated factor whose **all-validation mean-five-head score strictly exceeds the frozen v1.1 MLP** is included. This respects the existing A–D selection rule; public reporting alone does not silently change that rule. A and B can both qualify. This criterion is specified before seeing results, with no tolerance/parameter/seed search.
3. Train the combined configuration as one model under the new public-selection protocol. Its performance is measured, never estimated by adding individual gains. If no factor qualifies, retain the public baseline rather than run an identical duplicate.
4. Choose between the public baseline and combined candidate by public-observable mean-five-head validation score; ties retain the simpler public baseline. Historical selection roles are preserved. Paired public-component bootstrap intervals (1,000 resamples, seed42), full masks and coverage caveats are saved.

The plan and selection rules are serialized in `experiment_plan.json` before fitting. Training subsets, provenance counts, exact config/code/data/cache identities, weights, checkpoint generations, per-label public tables and all/public/synthetic reports remain traceable. Partial report attempts are preserved; completed reports can resume without refitting. The fitting workflow requires a complete diagnostic matching the exact baseline/data identities.

Deferred: E (intent abstention requires its own design), 256-token embeddings, Test evaluation, external unseen confirmation and production integration. No database/schema/label write or deployment occurs.

## Colab operation

New notebook:

`notebooks/model_experiments/BrandBridge_Output01_Intent_Diagnostics_and_Ablations_v12.ipynb`

Upload the latest small starter ZIP to `MyDrive/BrandBridge_Output01_FrozenE5_v1/`, then open this notebook in VS Code/Colab Python3.12 and Run All. Defaults:

- `DEVICE = "cpu"` for setup/diagnostics; no GPU required.
- `RUN_DIAGNOSTICS = True`.
- `RUN_EXPERIMENTS = False`: no new fitting begins initially.
- `EXPERIMENT_DEVICE = "cuda"` is used only after separately enabling the experiment stage; explicit CPU is also supported.

The code-only ZIP reuses the exact existing data archive:

`code/output01_annotation_v11_678478a9ec34/training_v11.zip`

Its SHA256 and the training-package manifest are checked; there is no source fallback. Existing Train/validation caches and model paths are prefilled. Data and embeddings need not be uploaded again. The same isolated pinned environment strategy avoids global Colab dependency conflicts.

CPU output: `<project>/ablation_v12/<release>/intent_epoch_diagnostic/summary.json` and `epoch_intent_diagnostics.csv`.

Only after inspecting those diagnostics, setting `RUN_EXPERIMENTS=True` enables the already-authorized controlled fitting sequence. It runs/resumes without per-batch approval prompts. Outputs stay under the new release's `workflow/` folder.

Actual recovery and fitting require user-run Colab execution; the API session cannot launch that kernel. Local unit tests use tiny synthetic fixtures only. Static notebook checks do not prove real cloud execution.

## Local commands and files

Preparation only:

```bash
/opt/anaconda3/envs/brandbridge/bin/python scripts/prepare_output01_v12_ablations.py \
  --package .local/output_01/annotation_v11/snapshot_20261119T075103514088Z/train_validation \
  --output-root .local/output_01/ablation_v12
```

Portable commands:

- `python -m brandbridge_output01_v12.intent_diagnostics --package ... --validation-cache ... --old-run ... --new-run ... --output ...`
- `python -m brandbridge_output01_v12.workflow --package ... --train-cache ... --validation-cache ... --baseline ... --historical ... --local-root ... --save-root ... --epoch-diagnostics ... --config ... --device cuda --execute-full-run`

Code is isolated under `experiments/output_01/portable_v12/brandbridge_output01_v12/`. Original v1.1/historical modules are hash-checked and untouched. The annotation v1.1 dataset is not rebuilt.

## Verified preparation — 19 November 2026

Release: `output01_ablation_v12_ba4595f0a57b`.

Starter: `/Users/mohitgupta1989/local_projects/GITHUB_BBAI/BrandBridge_AI/.local/output_01/ablation_v12/training_release_20261119T094145443977Z/output01_ablation_v12_ba4595f0a57b_starter.zip`.

SHA256: `a483563f27ba78ba2ea3c1c684139e96aee740b62aa949dd15cf81d085ea8c89`.

Starter size: 93685 bytes (code-only; no data re-upload).

232 Output01 tests passed, including 11 v1.2 fixtures; scoped Ruff passed. Portable imports and notebook compilation passed. Saved log/LR diagnostics are complete; actual per-epoch CPU recovery and all new real-data experiments remain pending hosted execution. No source DB, dataset, historical artifact or Test was changed.
