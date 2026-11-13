# Method 03 implementation and hardware feasibility

Status: **workflow implemented and fixture-verified; real full-size feasibility failed**.
This task did not launch a full baseline, tuning, Train+Development refit or Test
evaluation. No Method 03 category-performance score, trained inference bundle or
selected Development checkpoint exists. Fixture scores are not dataset results.

Read the [implementation and command guide](category_classification_method_03_TRANSFORMER_FINE_TUNING.md).
Open the private [feasibility report](../../experiments/category_classification/outputs/analyses/2026-11-12_method03_feasibility_541fef5c/report.html),
[resource plan](../../experiments/category_classification/outputs/analyses/2026-11-12_method03_feasibility_541fef5c/plan.json)
and [preservation check](../../experiments/category_classification/outputs/analyses/2026-11-12_method03_feasibility_541fef5c/preservation_verification.json).
All generated artifacts remain local and Git-ignored.

## Verified immutable data

The shared validator hashes raw Parquet bytes and checks exact saved assignments,
unique post IDs, pool-only roles, original labels, caption cleaning/alignment, and
Train/Development separation by creator, linked identity, independent group and
normalised exact caption. It did not regenerate or substitute data.

| Split | Posts | Creators | Independent groups | Categories |
|---|---:|---:|---:|---:|
| Train | 26,708 | 937 | 636 | 23 |
| Development | 6,986 | 234 | 234 | 23 |

* `dataset.parquet`: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`.
* `split_manifest.parquet`: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`.

## Pinned model and local environment

Model/tokenizer: `FacebookAI/xlm-roberta-base` at exact commit
`e73636d4f797dec63c3081bb6ed5c7b0bb3f2089`. Public model/tokenizer/config download
took 227.81 seconds, measured separately; no captions were uploaded. Downloaded files
remain in `experiments/category_classification/outputs/method03_models` for later reuse.

The constructed sequence classifier has **278,061,335 total/trainable parameters**,
explicit 23-label mappings and a reproducibly new classification head. The four missing
head tensors are expected. The pinned checkpoint's unused masked-LM head and base
pooler were inspected and explicitly accounted for; other loading discrepancies fail.
See the official [model card](https://huggingface.co/FacebookAI/xlm-roberta-base) and
[architecture source](https://github.com/huggingface/transformers/blob/v4.57.6/src/transformers/models/xlm_roberta/modeling_xlm_roberta.py).

Actual hardware: macOS 26.7 arm64, eight logical CPUs, **8,589,934,592 bytes RAM (8 GiB)**,
MPS available, CUDA unavailable. Installed Torch 2.15.0, Transformers 4.57.6,
tokenizers 0.22.2, NumPy 2.5.4, scikit-learn 1.9.1, safetensors 0.8.0.
No dependency installation, external compute provisioning or data upload was performed.

## Actual XLM-R token audit

No E5 prefix was added. Counts use this pinned tokenizer, original case, shared minimal
cleaning and special tokens. Metadata preserves every eligible ID and truncation flag.
Full category breakdowns and per-caption metadata are in the report's
[token audit](../../experiments/category_classification/outputs/analyses/2026-11-12_method03_feasibility_541fef5c/token_audit.json)
and `token_metadata.parquet` alongside it.

| Split / record provenance | Posts | Median | p90 | p95 | Maximum | Over 512 |
|---|---:|---:|---:|---:|---:|---:|
| Train, all | 26,708 | 61 | 95 | 108 | 686 | 32 (0.120%) |
| Development, all | 6,986 | 72 | 101.5 | 114 | 645 | 36 (0.515%) |
| Train public-observable | 2,244 | 77.5 | 308.7 | 413 | 686 | 32 (1.426%) |
| Train synthetic | 24,464 | 61 | 91 | 98 | 149 | 0 |
| Development public-observable | 469 | 126 | 477 | 583.8 | 645 | 36 (7.676%) |
| Development synthetic | 6,517 | 71 | 97 | 104 | 157 | 0 |

Overall 68/33,694 captions (0.202%) exceed 512 tokens. All are public-observable.
They are retained and truncated during model batching, with dynamic padding. The
audit's untruncated tokenizer warning is expected; no overlength tensor is sent to
the model. Token counts differ from Method 02 and were measured independently.

## Real disposable benchmark: what passed and what failed

Final attempt:
`2026-11-12_185326_category_classification_method_03_TRANSFORMER_FINE_TUNING_smoke_e693d919`.
It used two Train captions with untruncated lengths 514 and 90: the first produced
an actual 512-token model input. Microbatch 1, float32, eager attention, all encoder/head
parameters trainable, gradient checkpointing enabled. It was a partial accumulation
window of two captions, not a claimed full effective batch of 16.

| Measurement | Observed |
|---|---:|
| Local model load/construct/device transfer | 2.253 seconds |
| Two forwards, including loss | 3.801 seconds |
| Two backwards | 2.246 seconds |
| Weighted loss | 3.202506 |
| Nonzero encoder and classifier-head gradients | Both verified |
| Gradient clipping / global norm finite | Verified |
| Completed optimiser steps | **0** |
| Real encoder/head parameter-update verification | **Not completed** |
| Real full-checkpoint save/reload verification | **Not reached** |
| Failed attempt wall time | 195.235 seconds |

AdamW's first step failed asynchronously at accelerator synchronisation with
`torch.OutOfMemoryError: MPS command buffer execution failed: Insufficient Memory`.
No partially updated disposable weights were saved or used to start a baseline.
The smoke-only optimiser had warmup=0 to make a first-step update observable; the
future baseline still uses warmup=.1. This difference did not reduce trainable parameters.

Largest sampled MPS allocation was 4,474,733,312 bytes (4.47 GB); largest driver
allocation was 6,125,535,232 bytes (6.13 GB). MPS recommended maximum was
5,726,633,984 bytes (5.73 GB), which is a recommendation, not a claim that this was
the allocator's hard cap. Process peak RSS was 1,374,322,688 bytes, excluding GPU-driver
accounting. Samples are **not true hardware peak counters** and should not simply be
added together on unified memory. Allocator safeguards remained unchanged.

Earlier retained attempts establish the diagnosis:

1. An initial token audit could not serialize Hugging Face `AddedToken` settings;
   primitive token properties are now recorded and the audit reran successfully.
2. The first model-load check rejected the checkpoint's two unused pooler tensors;
   installed/official sequence-classifier construction was inspected before accepting them.
3. Strict deterministic MPS execution rejected `embedding_dense_backward_mps` before
   optimisation because the kernel has no deterministic implementation.
4. The explicit local YAML then enabled warning-only deterministic requests with fixed
   seeds. Forward/backward reached finite gradients, but the AdamW step failed on memory.

The strict-mode error, warning-mode configuration, failures and elapsed work are retained
in [attempts.csv](../../experiments/category_classification/outputs/analyses/2026-11-12_method03_feasibility_541fef5c/attempts.csv)
and the original run folders. The OOM classifier was corrected to recognise typed
`OutOfMemoryError`/“Insufficient Memory”; original failed JSON records were retained
beside corrected records. No attempt is ranked as a completed model.

No silent CPU/precision fallback, shortened input, frozen layers, adapters or allocator
bypass was used. The warning-only policy is explicit in config/environment/checkpoint
identity and does not promise bitwise reproducibility.

## Resource estimates and next steps

Proposed settings remain microbatch **1 × accumulation 16**, effective batch 16,
max_length 512, FP32 and gradient checkpointing. They are **not validated as feasible
for a full update on this 8GB Mac**. Further reduction of microbatch is unavailable.

The three-epoch baseline has at most 1,670 optimiser steps/epoch, 5,010 total; the
four-configuration search at most 20,040 before early stopping or verified baseline reuse.
Each epoch also evaluates all Train captions diagnostically and all Development captions.
Full checkpoint state includes model, two AdamW moments and small scheduler/RNG metadata.

| Storage item | Approximate bytes |
|---|---:|
| Float32 fine-tuned model weights | 1,112,245,340 |
| One full resumable checkpoint, model plus AdamW moments | 3,336,736,020 plus metadata |
| Peak free space required for one run's configured atomic retention | **10.55 GB** |
| Conservative peak free space for four retained candidate runs | **30.56 GB** |

The pretrained download is additional if absent. Estimates allow selected improving
epoch checkpoints (at most three), latest resumable state and temporary replacement
overlap. Tokenizer files, report/prediction metadata and a margin also consume storage.
Available local disk fluctuated around 2.6–3.9 GB after download/memory pressure and
was insufficient. Full execution checks storage before model construction and again
against actual parameter count. No preserved earlier artifacts were deleted.

**A reliable full-baseline runtime is not established:** the optimiser step failed.
Measured cold forwards/backwards for two differently sized captions cannot establish
steady-state epoch speed, complete update cost or evaluation/checkpoint overhead.
The planner explicitly returns `baseline_runtime_seconds: null` with the failure,
rather than fabricating a completion estimate or extrapolating cached-vector speed.

Use a machine with more memory and sufficient private storage, then rerun this same
disposable benchmark before deciding on full training. A separately configured CPU
benchmark is an option after restoring resource headroom, but was not attempted here
and is not validated as a solution. A private external output disk can address storage,
not insufficient RAM. No machine purchase, cloud job or data transfer was performed.

For a later explicit decision, the exact first full-baseline command from the repository
root, with Conda `brandbridge` active, is:

```bash
python scripts/train_category_classifier.py baseline \
  --config experiments/category_classification/configs/category_classification_method_03_TRANSFORMER_FINE_TUNING.yaml \
  --allow-full-training
```

Do not treat the failed smoke checkpoint as a warm start. Full baseline/search always
initialise from the pinned pretrained model; exact resume requires a compatible full
training checkpoint. Hyperparameters/resources are edited in that YAML. Future
checkpoints/reports go under unique `experiments/category_classification/outputs/<run-id>/`
directories; see the guide for resume, future tuning, evaluation and prediction commands.

## Verification and preserved earlier work

**42 focused tests passed, one optional Method 02 real-encoder test skipped**. Normal
tests construct tiny local XLM-R/tokenizer fixtures without network, GPU, database or
large weights. They validate weighted/unweighted accumulation across different class
mixtures, Train-only class weights, full encoder/head updates, exact compatible
checkpoint/RNG/optimiser continuation, selected-checkpoint reload and saved prediction
consistency, token alignment/padding/truncation, protected data, fixed/supported macro
definitions, explicit full-execution gates and stopping future search after OOM.
These prove fixture behavior; they do not prove full-size real checkpoint feasibility.
Focused Ruff passed. The earlier whole-backend suite had 34 unrelated social-integration
failures; it was not rerun here or presented as clean.

Read-only comparison plumbing checked matching archive dataset/split/taxonomy and
checksums for both earlier methods, including 69 saved per-category rows. Method 01/02
were not rerun, rescored, overwritten or promoted based on this feasibility task.
Method 02 E5 versus Method 03 XLM-R compares complete approaches, not an isolated
frozen/trainable ablation. No Method 03 Development performance is available yet.

Before/after SHA256 checks verified **1,051 protected files with zero differences**:
original shared dataset/splits, Method 01/02 source packages and runs, both archives,
the E5 model files and embedding cache. Production APIs/frontend, databases and Test
were unchanged; no protected Test data, campaigns or pair labels were read. No commits,
pushes, deployment or Method 04 implementation occurred.

The handoff manifest retains the final implementation source snapshot and installed
package inventory. Existing limitations remain: synthetic-heavy data, unknown label
provenance, cross-split template overlap, tiny rare-category supports and sequential
Development selection. No reviewed Hindi/Hinglish subgroup claim or production approval.
