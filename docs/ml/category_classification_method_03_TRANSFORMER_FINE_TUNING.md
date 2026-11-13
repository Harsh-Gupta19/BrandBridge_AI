# Method 03: full XLM-R sequence classification

For the later CUDA handoff, use the [Colab notebook and transfer guide](category_classification_method_03_colab.md).
The notebook reruns GPU feasibility before the user manually enables a new baseline.

Exact identifier: `category_classification_method_03_TRANSFORMER_FINE_TUNING`.
Offline research only. Read the [working agreement](category_classification_working_agreement.md)
and [methodology](category_classification.md).

**Execution boundary for this implementation:** fixture tests, immutable input checks,
token audit and a disposable Train-only feasibility benchmark. No real full baseline,
hyperparameter search, Development checkpoint selection or Test evaluation is authorised
by this task. `baseline`, `train`, `resume` and actual `tune` execution require an explicit
`--allow-full-training` flag; it is deliberately absent from all commands executed here.
The [feasibility handoff](category_classification_method_03_feasibility.md) records actual
measurements and any incomplete validation, not trained-model performance.

## Source files

The implementation lives in
`backend/app/ml/training/category_classification/category_classification_method_03_TRANSFORMER_FINE_TUNING/`.

| File | Responsibility |
|---|---|
| `config.py` | Strict typed configuration, pinned identity and bounded resources |
| `runtime.py` | Device/determinism, public-model download, tokenizer, full model, AdamW/scheduler |
| `data.py` | Post alignment, caption-only dynamic batching, token audit and deterministic epoch order |
| `loss.py` | Train-only weights and correct effective-batch loss normalisation |
| `checkpoint.py` | Atomic full checkpoints, RNG/cursor state, compatible exact resume and owned retention |
| `training.py` | Train-only updates, epoch metrics, early stopping, selected-epoch reload and reports |
| `evaluation.py` | Common metrics, provenance/truncation breakdowns and verified earlier archives |
| `inference.py` | Trusted saved-model loading and new-caption prediction |
| `benchmark.py` | Disposable real-model forward/backward/AdamW and save/reload feasibility |
| `cli.py` | Existing-script dispatch, inspect/planner, explicit execution gates and bounded future tuning |

Shared `data_contract.py` verifies the original saved dataset/splits; shared
`evaluation/category_classification.py` supplies the fixed-label metrics and report.
No Method 01/02 implementation, dataset, run, archive, model or embedding cache is modified.
Only the established `scripts/train_category_classifier.py` entry point is extended.
Tests: `backend/tests/unit/test_transformer_classification.py`; optional dependencies:
`backend/requirements-transformer-classification.txt`. Existing Torch/Transformers from
the brandbridge environment are reused; APIs do not gain these optional dependencies.

## Inputs, cleaning and pinned model

The existing immutable pool snapshot and assignments are reused. Hashes are SHA256
over raw `dataset.parquet` and `split_manifest.parquet` file bytes:

* Dataset: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.
* Split: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

Expected and verified: 26,708 Train posts, 6,986 Development posts, original 23 sorted
categories. Validation checks unique IDs, pool-only roles, exact saved split assignments,
creator/linked-identity/group/exact-caption separation, original labels and caption alignment.
Protected Test captions, campaigns and pair labels are never inputs. No database fallback
or split regeneration exists for Method 03.

Only caption text enters the model. Original text/case is retained; shared NFC,
whitespace, URL (`BBURL`) and mention (`BBMENTION`) cleaning is reused. No translation,
stemming, lowercasing, topic/profile/engagement features, TF-IDF or E5 vectors are used.
**There is no `query: ` prefix.** A literal phrase already in the caption is left alone.

Model and tokenizer: `FacebookAI/xlm-roberta-base`, resolved through the official public
model API to commit `e73636d4f797dec63c3081bb6ed5c7b0bb3f2089`.
See [model card](https://huggingface.co/FacebookAI/xlm-roberta-base) and
[sequence-classification documentation](https://huggingface.co/docs/transformers/v4.57.1/en/model_doc/xlm-roberta).
Only that safetensors snapshot/tokenizer/config is downloaded; no remote code or data
upload is used. Later actions use local files only.

`AutoModelForSequenceClassification` has 23 labels, explicit bidirectional mappings and
single-label multiclass configuration. Exactly four classification-head tensors are
newly initialised reproducibly. Unused masked-LM tensors and the pinned checkpoint's
two base-pooler tensors are explicitly accounted for; other loading discrepancies fail.
The [installed architecture](https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/models/xlm_roberta/modeling_xlm_roberta.py)
constructs sequence classification without the base pooler. Loading information and
parameter counts are retained. All actual encoder/head parameters are trainable.

Use the model's own fast tokenizer, special tokens and dynamic longest-in-microbatch
padding. Default max length is 512 **including special tokens**. `max_length` can be
explicitly configured from 8 to 512 for separately identified experiments; it is never
shortened after an error. Length auditing is untruncated and intentionally may emit the
tokenizer's overlength warning. Actual model batches truncate safely and retain all rows.
Metadata includes post IDs, split/category/provenance, original/cleaned/input hashes,
token lengths and truncation flags. Audits group by split, provenance and category.
There is no persistent token-ID cache; each batch is freshly tokenised, so Method 02
token counts/embeddings and stale tokenizer caches cannot be substituted.

## Commands from the repository root

```bash
conda activate brandbridge
# Only if optional dependencies are missing:
python -m pip install -r backend/requirements-transformer-classification.txt
CFG=experiments/category_classification/configs/category_classification_method_03_TRANSFORMER_FINE_TUNING.yaml

python scripts/train_category_classifier.py inspect --config "$CFG"
python scripts/train_category_classifier.py plan --config "$CFG"
python scripts/train_category_classifier.py download --config "$CFG"
python scripts/train_category_classifier.py token-audit --config "$CFG"
python scripts/train_category_classifier.py smoke --config "$CFG"
```

Smoke creates a fresh disposable model and uses only Train captions, including an
actual max-length example. It records finite losses/gradients, encoder/head changes,
component timings, memory, model loading and save/reload results. The smoke uses zero
warmup solely so the first AdamW update has a nonzero LR and can demonstrate parameter
changes; the baseline retains its configured warmup ratio .1. Its tiny partial batch
is explicitly identified rather than claimed to be a full effective batch of 16.
Its checkpoint carries a disposable-purpose identity incompatible with baseline resume.

If there is room for weights but not a full real AdamW-state checkpoint, smoke explicitly
saves/reloads a **model-only disposable checkpoint**, records
`resumable_checkpoint_saved: false`, and marks `partial_checkpoint_validation`. This
does not validate real full-resume state; normal fixtures separately test full resume.
If even that is impossible, or any update fails/OOMs, the attempt remains failed with
its stage/timings and memory. No fallback changes the model, length, trainable layers or dtype.

Use the printed `benchmark.json` path to add measured estimates to a later dry-run:

```bash
python scripts/train_category_classifier.py plan --config "$CFG" \
  --benchmark /absolute/path/to/benchmark.json
```

Only completed update benchmarks on the configured actual device provide estimates.
Timings are qualified by their small long/short sample; training estimates exclude
full Train/Development evaluation each epoch, I/O, loading, checkpointing and reporting.
Failed benchmarks instead produce a diagnosed feasibility limitation with no baseline
runtime estimate. Search stops on OOM and marks remaining candidates `not_run`, rather
than continuing in a potentially failed accelerator context or ranking unrun candidates.

## Future full baseline — do not launch as part of this task

First ensure sufficient storage and a successful feasibility benchmark on the target
device. Full-run checkpoint storage is preflighted; the current Mac's free disk is
insufficient. Do not delete preserved Methods 01/02 to make room automatically.

The exact first full-baseline command, for a later explicit decision, is:

```bash
python scripts/train_category_classifier.py baseline \
  --config experiments/category_classification/configs/category_classification_method_03_TRANSFORMER_FINE_TUNING.yaml \
  --allow-full-training
```

Edit hyperparameters/resources in that YAML. Initial baseline: LR 2e-5, maximum three
epochs, AdamW weight decay .01, warmup .1, clipping norm 1, balanced loss, seed 42,
512 tokens, microbatch 1 × accumulation 16 = target effective batch 16. Gradient
checkpointing is explicitly enabled for this 8GB machine and tested on tiny XLM-R.
FP32, eager attention, no autocast/scaler, no frozen layers/LoRA/adapters. AdamW excludes
biases and LayerNorm weights from decay; beta1=.9, beta2=.999, epsilon=1e-8,
foreach/fused disabled for bounded temporary memory. Linear schedule uses the fixed
maximum step budget; optimiser groups and scheduling state are checkpointed.

Balanced weight for category c is `N_train / (23 * N_train_c)`. Weights use Train
labels only; no weighted sampling is combined with weighted loss. Each microbatch
backpropagates its **sum** of weighted CE divided by the weight sum of the entire
actual accumulation window. It does not average separately normalised microbatch
means. The last partial window has its own true denominator and gets one update.
For 26,708 Train captions: 1,670 optimiser steps per epoch, at most 5,010 for three epochs.

Every epoch evaluates Train diagnostically and Development without gradients. Best
fixed-23 Development macro-F1 wins, exact epoch ties retain the earlier checkpoint;
patience is two non-improving evaluation rounds. Final reporting reloads the selected
checkpoint explicitly. No fitting/adaptation uses Development and no Train+Development
refit occurs. Train diagnostics are never presented as generalisation performance.

`auto` chooses supported MPS, then CUDA, then CPU, and records that choice. Runtime
errors do not trigger fallback. Use `--device cpu` only as an explicit separately
benchmarked numerical configuration. Implicit MPS fallback and disabling the MPS
allocator safeguard are rejected. Deterministic algorithms/seeds are recorded;
bitwise reproducibility is not promised across hardware/library changes. Mixed
precision is not implemented in this initial FP32 workflow; unsupported dtype values fail.

The installed Torch 2.15.0 MPS `embedding_dense_backward_mps` kernel has no
deterministic implementation. A real strict-mode attempt failed before an optimiser
update. The local YAML therefore **explicitly** sets `deterministic_warn_only: true`:
fixed seeds/deterministic-algorithm requests remain, unsupported kernels warn visibly,
and the actual policy is part of checkpoint identity. This is not a numerical-device
fallback or a bitwise reproducibility claim. The schema default remains strict False;
set it to False and explicitly benchmark CPU if strict deterministic execution is required.

## Checkpoint resume and inference loading are different

Full checkpoints atomically publish model safetensors, tokenizer, optimiser/scheduler,
FP32 scaler=None, Python/NumPy/Torch/device RNG state, label/config/data/environment/source
identity and epoch/next-post/global-step cursor. A deterministic per-epoch permutation,
zero workers and completed-update-only checkpoints allow exact next-window continuation.
Pending gradients are never checkpointed. Resuming starts a new run directory linked
to its parent checkpoint; it preserves history, best prior checkpoint and early-stop state.
Different data, length, model, weighting, numerical configuration, source or environment
is rejected rather than silently treated as an exact resume or another candidate.
“Exact resume” restores saved optimisation/RNG/cursor state and data order; under the
explicit MPS warning policy it cannot guarantee a bitwise-identical future trajectory.

```bash
python scripts/train_category_classifier.py resume --config "$CFG" \
  --checkpoint /absolute/path/to/run/checkpoints/step_XXXXXXXX_suffix \
  --allow-full-training
```

`latest_checkpoint.json` points to the latest published full checkpoint. Latest retention
defaults to one full checkpoint and only removes superseded checkpoints owned by that
run after a replacement succeeds. Selected improving checkpoints are kept separately
(at most the three epoch evaluations); they are never removed by latest retention.
Atomic replacement temporarily needs old and new full states on disk. Partial/failed
attempts remain identifiable and completed runs are never overwritten.

For new-caption inference, only the selected model/tokenizer/label/cleaning bundle is
loaded; optimiser/RNG state is unnecessary. Load only trusted local artifacts, including
full resume's Python pickle state. No confidence threshold or Other class is implemented.

```bash
python scripts/train_category_classifier.py predict --config "$CFG" \
  --bundle /absolute/path/to/run/inference_bundle_manifest.json \
  --caption 'आज की यात्रा बहुत अच्छी रही 🙂'
# Or: --caption-file /path/to/captions.json (JSON array of strings)
```

Python API: `load_bundle(path, device)` and
`predict_captions(model, tokenizer, manifest, captions, device, batch_size)` in Method 03
`inference.py`. Empty lists return []; blank strings fail. Outputs contain one of the
23 categories and probabilities explicitly ordered by the saved label map. Softmax
does not establish calibration. Case, Hindi and emojis survive shared cleaning.

## Future tuning, evaluation and reports

```bash
# Planner only; no training, including when using the tune action without the flag:
python scripts/train_category_classifier.py tune --config "$CFG"
# Future explicitly requested four-candidate search:
python scripts/train_category_classifier.py tune --config "$CFG" --allow-full-training
# New Development report from an existing selected bundle, without fitting:
python scripts/train_category_classifier.py evaluate --config "$CFG" \
  --bundle /absolute/path/to/run/inference_bundle_manifest.json
# Locate existing completed reports:
python scripts/train_category_classifier.py report --config "$CFG" --run-dir /path/to/run
python scripts/train_category_classifier.py compare --config "$CFG" --run-dir /path/to/run
```

Search order: learning_rate `[1e-5, 2e-5]` × class_weight `[balanced, null]`, four
configurations maximum. Each new candidate starts from the same pinned pretrained
checkpoint and seeded head, never another candidate's trained weights. A completed
baseline may be reused only with identical training identity and verified artifacts.
Only complete attempts enter ranking; failures/OOMs are retained. Ties keep the first
declared candidate. Length, epoch cap, effective batch and optimiser policy stay fixed.

Outputs use unique date/method/action/UUID directories under ignored `outputs/` or an
explicit external private output root. They include config/manifest, token audit and
per-caption metadata, Train-derived weights, epoch history, best and latest checkpoints,
metrics/per-category/provenance/truncation CSVs, private predictions with IDs/text/token
flags/class-ordered probabilities, confusion matrices/PNG, inference bundle, summary
and escaped self-contained HTML. Search adds attempts and `tuning_results.csv`.

Overall macro-F1 always includes the fixed 23 categories with zero-division=0.
Provenance/truncation reports additionally name both `macro_f1_fixed_23` and
`macro_f1_true_supported_categories`, list represented categories and retain supports.
Report creator-average accuracy, Nutrition precision/recall/F1 and FP/FN separately.

Earlier archive manifests/comparison tables are checksum-verified and must match
dataset/split/taxonomy. Method 03 later compares complete approaches: Method 02 E5
versus Method 03 XLM-R is **not** an isolated frozen-versus-trainable ablation. Raw-caption
inference timings record warmup, batch/device/sample and exclude loading; cached-vector
prediction is never equated with raw inference. Benchmark scopes are not silently matched.

Limitations persist: synthetic-heavy data, unknown label provenance, 1,576 cross-split
heuristic template signatures affecting 48.78% of Development, tiny rare supports and
sequential Development selection. No reviewed Hindi/Hinglish subgroup accuracy claim,
Test result, production approval or Method 04 implementation is implied.

## Tests

```bash
cd backend
pytest tests/unit/test_transformer_classification.py tests/unit/test_frozen_embeddings.py \
  tests/unit/test_category_classification.py tests/unit/test_category_audit.py -q
ruff check app/ml/training/category_classification/category_classification_method_03_TRANSFORMER_FINE_TUNING \
  tests/unit/test_transformer_classification.py ../scripts/train_category_classifier.py
```

Fixtures construct a tiny local XLM-R and tokenizer; no large weights, network, GPU or
database are needed. They exercise exact weighted/unweighted accumulation with different
class mixtures, Train-only weighting, full encoder/head updates, padding/truncation and
post alignment, compatible optimizer/RNG resume, selected-model reload, prediction order,
subset metric definitions, protected-data gates and explicit full-execution guards.
