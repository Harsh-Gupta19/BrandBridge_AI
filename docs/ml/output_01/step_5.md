# Output 01 Step 5: LR baselines and multi-task MLP

Implemented head training uses **completed frozen Train/validation caches only**.
No encoder object is loaded, downloaded or fine-tuned. No Test evaluation or
production database operation exists in the training CLI/notebook. Local validation
fits only tiny synthetic fixtures; no real-data full run was launched.

## Inputs and source integrity

The head loader requires an explicit training package and the exact Train and
Validation cache directories. It validates package/completion/chunk/file checksums,
cache identity, 384-dimensional float32 finite unit vectors, input hashes,
embedding indexes and post order against each Parquet file. It checks creator and
identity-component disjointness and refuses missing, incomplete or mismatched
inputs. It does not select caches by date, filename recency or the first match.
Existing cache data and source labels remain read-only. Labels/split/taxonomy
hashes are bound to the new supervised run independently of the encoder cache.

The label IDs/order remain 14 categories, 74 subcategories, 90 subject tags,
16 editorial formats and 7 intents. The format target is `editorial_format`,
never `original_style`. Unknown labels never become negative examples. Assessed
empty multilabel sets remain eligible negatives; empty single-label fields skip
CE. True-parent conflicts or positive labels outside observed ownership masks
raise errors. Missing-parent child supervision is refused; complete cross-cutting
tag supervision remains possible independently of a missing category target.

Verified local mask counts (no real embeddings or models fitted locally):

| Head | Eligible TRAIN | Eligible Validation |
|---|---:|---:|
| Category | 75,346 | 9,150 |
| Subcategory | 50,630 | 6,089 |
| Subject tags | 69,719 | 8,994 |
| Editorial format | 59,419 | 7,467 |
| Intent | 48,075 | 5,854 |

The package contains 75,346 Train / 9,150 Validation rows. Head-specific human-
reviewed evaluation eligibility is zero in the current source. Workbook authority
and deferred conflict exclusions remain as previously agreed.

## LR bundle

Category/subcategory/intent use independent `LogisticRegression` with `lbfgs`,
`class_weight=balanced`, C=1, tolerance 1e-4, max_iter=2000 and seed42. Multiclass
LBFGS uses multinomial optimization. Subcategory uses a conditional LR family,
with one estimator per true parent fitted only to that parent's eligible TRAIN
children; predicted parent chooses the estimator at deployment. The binary case is its two-class logistic
equivalent. No learned scaler, PCA or Validation fitting is performed. Each
subject tag/format uses its own balanced binary LR, fitted only to that label's
observed eligible TRAIN rows/elements. Balance weights are consequently derived
only from that label's TRAIN observations.

Single observed classes use explicit portable constant estimators. No observations
means unavailable. Probabilities always align to the full fixed taxonomy, with
missing/unsupported classes visible in support/status metadata. All-negative or
all-positive observed binary labels use explicit constant 0/1 predictors, not a
failing fit. Convergence warnings are captured and saved. An interrupted LR run
resumes completed estimators; an estimator interrupted before its checkpoint is
refitted from its eligible TRAIN subset.

## MLP and losses

The MLP is 384 → Linear512 → LayerNorm → GELU → Dropout0.2, with raw-logit heads
14/74/90/16/7. Only trunk/head parameters enter AdamW: lr1e-3, weight decay1e-4,
batch256, up to40 epochs, patience5, seed42. Classifier math is float32, with no
encoder parameters, mixed precision, automatic device fallback or hyperparameter
search. CLI defaults to CPU; the Colab notebook explicitly selects CUDA.

Loss is categoryCE + subcategoryCE + 0.5tagBCE + 0.5formatBCE + intentCE. Every head
normalizes over its own observed eligible batch rows/elements. Empty heads yield
safe differentiable zero; an all-unsupervised batch skips optimizer stepping.
Counts and mean losses are saved each epoch. Single-label counts are rows;
multilabel counts are elements. Unsupported labels and constant-label support
remain visible, never removed from the taxonomy.

Single-label TRAIN weights are n/(number of observed classes × class count), zero
for unsupported classes, applied to unreduced CE followed by mean over observed
rows. Multilabel positive weights are observed TRAIN negatives/positives when
both exist, else1 for constants; finite unreduced BCE is computed on raw finite
logits before masking and averaging. Disallowed `-inf` logits never enter BCE.
Subcategory CE uses the **true parent** and observation mask; the target must be
allowed. Unobserved negatives do not affect fitting.

## Validation, thresholds and provenance

Deployed validation uses the model's **predicted category** to restrict child
probabilities and zero invalid home tags, retaining cross-cutting tags. MLP child
logits are masked before softmax. LR child probabilities are masked and
renormalized; if a predicted parent has no supported LR children, no fabricated
uniform child prediction is emitted. Oracle-parent results are separate secondary
metrics and never select the checkpoint.

Checkpoint score is the equal mean of category fixed14 macro-F1, subcategory
fixed74 macro-F1, tags micro-F1, format fixed16 macro-F1 and intent fixed7 macro-F1.
Formats already have the max2 rule during fixed0.5 checkpoint validation. Missing
an entire primary head/population makes the combined score unavailable. No mean
of fewer heads or training-loss proxy substitutes for it. If selection is
unavailable, the checkpoint/status is retained and no false "best" bundle is
selected. Strict score improvement selects the earliest tied best checkpoint.
Epoch numbers are stored zero-based.

After selecting the best MLP checkpoint (or finishing the single LR baseline),
thresholds are tuned **once** on eligible Validation rows for each tag/format:
0.05…0.95 in0.05 steps, highest threshold on F1 ties, fallback0.5 below20 eligible
positives or unavailable head. Label-wise threshold tuning precedes the format
cap. Outputs use probability ≥ threshold; formats keep at most2 by probability,
then lexicographic ID on ties. Tag thresholds use predicted-parent-constrained
probabilities. Fixed and post-threshold scores, selected epoch, thresholds/support,
per-head `n_eval` and provenance population are explicitly recorded in
`selection.json`. Resuming a completed run does not refit or retune.

Primary selection defaults to **`non_human_reference`**: eligible non-human proxy/
weak labels. Human-reviewed rows are excluded from that population and reported
separately. Additional strata are `human_reviewed`, `weak_reference`,
`nonweak_proxy` and `cleaner_proxy`. They are explicitly named, with per-head
availability/denominators, not silently pooled as human gold. A configured
human-only primary population with no evidence remains unavailable. Source
finalized/direct flags do not establish human review.

Fixed-label macro metrics retain the whole taxonomy and zero-support classes.
Supported and support≥10 diagnostics have separate denominators. Multilabel
metrics use the stored observation-element masks; unknown out-of-scope negatives
are never fabricated. A wrong parent can suppress a true home-tag positive;
outputs outside an unobserved scope are not secretly counted as known negatives.

## Commands and configuration

Prepare the local manual release without real training:

```sh
export BRANDBRIDGE_OUTPUT01_HEAD_RELEASE_ROOT="$PWD/.local/output_01/step5"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-head-training
```

The portable module has independent CLI commands:

```sh
python -m brandbridge_output01.head_cli audit-inputs \
  --package /explicit/train_validation \
  --train-cache /explicit/cache_id/train \
  --validation-cache /explicit/cache_id/validation

python -m brandbridge_output01.head_cli train-lr \
  --package /explicit/train_validation \
  --train-cache /explicit/cache_id/train \
  --validation-cache /explicit/cache_id/validation \
  --config /explicit/head_training.yaml \
  --local-root /content/head_runs --save-root /explicit/Drive/project/runs \
  --execute-full-run
```

Use `train-mlp` for MLP. Inside the repository the thin equivalent is
`scripts/train_output_01_heads.py`; it adds only the portable module root and
preserves canonical estimator import paths. Training requires an explicit
`--execute-full-run`. No Test command exists. There is no automatic search.
Config validates finite declared bounds (epochs≤40, patience≤5 and fixed seed42).
Future bounded experiments need explicit config changes/new run identity.

## User-run VS Code/Colab notebook

The head starter contains code, dependency pins, YAML, a thin notebook, instructions
and a checksummed provenance manifest; no captions, cache vectors, learned model,
credentials, DB code or encoder/download implementation is included. Existing
Step 3 data and Step 4 caches are reused without re-upload/re-embedding.

Upload the extracted starter contents under the new
`<project>/code/<heads_bundle_version>/`. Keep older code/caches intact. Open a
working copy of `BrandBridge_Output01_Heads_Training.ipynb` in VS Code connected to
your Python3.12/L4 Colab server. Restart the **kernel** once to clear the embedding
bundle, keeping the server and Drive caches. The notebook's default dataset path
includes your confirmed extra `training_upload` directory.

Mount/configure Drive, verify data/code/dependency hashes and inspect the printed
completed-cache candidates. Set the two **exact** `CACHE_DIRS` explicitly. The
notebook never selects the newest candidate. Install the head-only pins, restart
the kernel afterward, rerun setup/hash cells and skip the installation cell. This
avoids stale NumPy/SciPy/sklearn modules. The target includes Torch2.6.0,
NumPy2.2.6, sklearn1.6.1, SciPy1.15.3, joblib1.4.2 and existing data-interface pins;
it does not install Transformers or any encoder. Actual Colab installation and
training remain user-run, not proven by static local checks.

Run staging/alignment and check the head counts above. Then explicitly enable
`RUN_LR=True` or `RUN_MLP=True` and run the corresponding cell. Both default False.
Notebook configs load the supplied YAML and record the release's source/Git
provenance. Progress and support/metrics logs contain aggregates, not validation
IDs/captions. Saved outputs are under `<project>/runs/<unique_run_id>/`.

## Checkpoints, saves and resumption

Every run uses a unique ID. Each verified save is an immutable generation with
file hashes and a manifest; `latest.json` is published only after every copy has
passed readback verification. Incomplete/orphan generations never count and are
not overwritten by a later generation. Local files use temporary writes,
flush/fsync and atomic replace. Labels, source order, cache completion hashes,
taxonomy, config, code and library versions bind resumption strictly.

MLP saves model, optimizer, CPU/CUDA/Python/NumPy RNG states, completed epoch,
best state/epoch, early-stopping counter, losses and observation counts. Resume
continues from the last fully committed epoch; unfinished epoch work is repeated.
LR saves after each completed estimator. Set `RESUME_RUN_IDS[kind]` or CLI
`--resume-run-id` to the exact existing ID, keeping source/config/version identity.
A completed generation is checksum-verified before any deserialization. Own
checksummed joblib/torch artifacts are trusted executable serialization; unrelated
untrusted pickle/checkpoint files must not be loaded as model bundles.

Local fixture validation covers no-NaN losses/empty heads, ignored unobserved
negatives, missing/true-parent/cross-cutting cases, class constants/full mapping,
unsupported classes/convergence warnings, predicted-vs-oracle hierarchy, style
cap/ties, threshold fallback/highest ties, provenance denominators, input/cache
alignment, explicit execution guard, CLI, serialization and epoch resume. An
interrupted/resumed CPU fixture reproduced the uninterrupted weights/history.
This is not a claim of bitwise reproducibility across different GPU hardware.

## Verified local release — 18 November 2026

Authoritative starter:
`.local/output_01/step5/heads_release_20261118T153208961676Z/`.
Bundle version: **`output01_heads_v1_e10c26681596`**.
The [caption-free audit](step_5_audit_2026-11-18.json) binds its manifest/code/dependency
hashes and the real Parquet mask audit. The parent `LATEST.json` names this release;
earlier implementation-check releases remain historical, not the upload target.

`heads_starter.zip` is 29,123 bytes, SHA256:
`0b8ffd27611bef2ee11e0c110fbf26b8b0cbc6aa4c04fe23a3c6d1d63cb3cdbd`.
Extract and upload its contents into:
`<project>/code/output01_heads_v1_e10c26681596/`.
Open a working notebook copy locally in VS Code with the Colab kernel. The CLI
commands above run from the extracted directory containing `brandbridge_output01`
(or with that directory explicitly on `PYTHONPATH`).

**115 tests passed; Ruff passed.** This includes canonical custom-estimator pickle
reload in a separate process outside the repository, tiny CPU LR/MLP fits, exact
CPU epoch-resume comparison, conditional true-parent LR, finite empty losses and
Validation-only threshold/provenance tests. Release ZIP/hash/static-cell checks
passed. No encoder was imported by the isolated head-bundle smoke.

No real-data head fitting, Colab dependency installation or Colab head-training
notebook execution was performed locally. The user's cloud embedding caches were
reported complete by the user; this local release does not claim to have read or
independently verified those Drive artifacts. The notebook verifies them before
any user-enabled fitting. No internal/external Test input was accessed/scored.

### Colab auxiliary dependency repair

The user-run head environment reported missing IPython Jedi, Numba0.60 requiring
NumPy<2.1, and torchvision0.26 requiring Torch2.11 instead of the pinned Torch2.6.
For this dedicated head-only runtime, remove unused torchvision/fastai/timm and
install Jedi0.19.2 and Numba0.61.2, then require `pip check` to pass. This leaves
all embedding/training pins and caches unchanged. The generator includes the
repair for future releases; existing checksummed releases remain immutable and
the running session can apply the explicit repair cell. Success is not assumed
until the user's runtime reports it.
