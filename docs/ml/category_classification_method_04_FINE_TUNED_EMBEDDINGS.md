# Method 04: fine-tuned E5 embeddings + Logistic Regression

Exact method: `category_classification_method_04_FINE_TUNED_EMBEDDINGS`.
Implementation and feasibility handoff, 13 November 2026. Read the
[working agreement](category_classification_working_agreement.md) and
[methodology](category_classification.md). This work authorises implementation,
sampling, fixtures and a disposable GPU smoke only. Full metric training, extraction,
classifier baseline/search and Test have **not** been executed.

## Model and objective

Start from `intfloat/multilingual-e5-base`, model **and tokenizer** revision
`d128750597153bb5987e10b1c3493a34e5a4502a`, verified against the checksummed Method 02
archive and its original baseline manifest. Existing local safetensors: 1,112,201,288
bytes, SHA256 `a18a44fad1d0b46ded15928144138cff1135d5cc8233bdd90be5f18822de09a7`.
No new model download was required. The snapshot's original pooling configuration
has only mean-token pooling enabled and dimension 768.

AutoModel loads that E5 transformer without adding a projection/classification head.
Shared caption cleaning preserves case, NFC, emojis, Hindi/Hinglish, hashtags,
punctuation/numbers and existing URL/mention placeholders. Method 02's prefix helper
supplies exactly one `query: `; labels, category descriptions and identities are never
encoder inputs. Attention-mask-aware float32 mean pooling and L2 normalisation produce
768 dimensions. Dynamic padding and truncation at 512 include prefix/special tokens;
no caption is dropped for length. This follows the [official E5 input/pooling
recipe](https://huggingface.co/intfloat/multilingual-e5-base).

Loss per triplet is `relu(cos(a,n) - cos(a,p) + 0.2)`, equivalent to the requested
cosine-distance margin loss. Category labels choose explicit positives and negatives;
they do not establish perfect semantic equivalence. Triplets work with small
microbatches and require no large in-batch-negative pool. Gradient accumulation
increases optimisation batch size; it does not create extra in-batch negatives.
No category cross-entropy, class weights, retrieval objective or weighted sampler is used.

Training mode is used for metric learning; all backbone parameters are trainable.
One forward pass concatenates all anchors, then positives, then negatives in each
microbatch. Thus microbatch 1 is **three sequences**, not one. For each optimiser
window, summed losses are divided by its actual triplet count; the final partial
window has the same per-triplet mean. Initial settings are FP32, seed 42, AdamW
LR 1e-5, weight decay .01, linear warmup/decay (ceil of 10% of updates), clipping 1,
one epoch, microbatch 1, accumulation 8, gradient checkpointing with non-reentrant
checkpointing. There is no silent device/dtype/layer fallback. CUDA is required for
real training and smoke; CPU inference is explicitly selectable after training.

## Immutable data and sampling

The existing `freeze_v1_caption_v1` dataset is reused. Raw-byte SHA256:

| Artifact | SHA256 |
|---|---|
| dataset.parquet | `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05` |
| split_manifest.parquet | `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4` |

Shared validation checks saved file checksums/assignments, post uniqueness, exact
cleaned labels, pool-only membership, original 23 categories, creator/group/identity
and exact-caption isolation. Train = **26,708**; Development = **6,986**.
No database, Test, campaigns or pair-label source is consulted.

Every Train caption is attempted once in seeded epoch-specific order. Positives use
another same-category post in a different independent group, identity and creator.
Negatives use a different category and differ from both partners' groups/identities.
Normalised exact captions and the existing `template_key` signatures are rejected
pairwise. Selection uses bounded uniform rejection and an exact filtered fallback;
there is no hard-negative mining, exhaustive all-pairs construction, oversampling or
same-group fallback. Development is never passed to the sampler.

Measured initial audit (seed 42, epoch 0):

| Quantity | Count |
|---|---:|
| Attempted anchors | 26,708 |
| Valid triplets | 26,702 |
| Skipped: no valid positive | 6 |
| Unique posts used in any role | 26,707 |
| Independent groups used | 636 |
| Optimiser updates at effective batch 8 | 3,338 |
| Encoder input sequences across one epoch | 80,106 |

All six skipped anchors are Sustainability. It receives no metric-training anchors;
some captions can still appear as negatives. All 26,708 Train captions, including
these six, remain in later classifier fitting. This limitation is explicit rather
than hidden by weakened positive constraints. Finance, Pets, Gaming and Sports also
have small support. See the aggregate [sampling table](category_classification_method_04_sampling.csv).
Initial sampling took about 12.65 seconds; subsequent audits may vary.

Observed candidate-check rejections: 9,375 same creator/identity/group, 207 template
matches, 30 same-post checks; six exact fallback scans. These are attempted candidate
checks, not counts of all invalid pairs, nor all duplicates in the dataset. First
failure wins, so counts overlap conceptually and are not an exhaustive pair census.
Audit manifests also save provenance combinations, category/provenance/group outcomes,
positive/negative reuse counts and reconstruction identity. Private manifests contain
post IDs; keep the entire output/transfer ZIP out of Git and public sharing.

Full training stops if fewer than 50% of anchors are valid, fewer than two categories
have valid anchors, or fewer than three independent groups are represented. The
current audit passes these declared feasibility checks. Passing does not make
Sustainability independently learnable or establish semantic label quality.

## Files

Package: `backend/app/ml/training/category_classification/category_classification_method_04_FINE_TUNED_EMBEDDINGS/`.

| File | Responsibility |
|---|---|
| config.py | Strict initial settings, pinned revision, separate output/cache paths |
| sampling.py | Deterministic Train-only triplets and audited exclusions |
| encoder.py | Trainable E5 backbone, stable pooling and cosine-margin loss |
| training.py | Actual-window accumulation, finite-gradient checks, CUDA smoke and resume |
| stages.py | Frozen adapted extraction, Train-only LR, inference bundle and shared reports |
| cli.py | Input/archive verification, stage gates, sampling outputs and comparisons |

`train_method04.py` is a thin script. Shared Method 02 input/cache implementations and
Method 03 runtime/checkpoint helpers are imported without modifying their source.
Normal tests use tiny deterministic models. `requirements-fine-tuned-embeddings.txt`
is optional; application requirements are unchanged.

## Commands and output locations

Run from repository root with `conda activate brandbridge`:

```bash
CFG=experiments/category_classification/configs/category_classification_method_04_FINE_TUNED_EMBEDDINGS.yaml
python scripts/train_method04.py inspect --config "$CFG"
python scripts/train_method04.py audit --config "$CFG"
python scripts/package_method04_colab.py
```

The measured private audit is under
`experiments/category_classification/outputs/method04/2026-11-13_121639_category_classification_method_04_FINE_TUNED_EMBEDDINGS_audit_f5520ee8/`.
New audits always get a unique directory. Full configuration is the YAML above;
resolved config and source/runtime evidence accompany each executed stage.

GPU handoff: open [BrandBridge_Method04_Colab.ipynb](../../notebooks/model_experiments/BrandBridge_Method04_Colab.ipynb).
Select a T4 GPU, upload the generated private Method 04 ZIP to your own Drive,
edit its `ZIP` path and run through **Disposable GPU smoke** only. The notebook
checks every transfer member, installs only offline ML dependencies, verifies data,
runs fixtures/audit, explicitly downloads/resolves the single pinned E5, and invokes:

```bash
python scripts/train_method04.py download --config "$CFG"
python scripts/train_method04.py smoke --config "$CFG"
```

No Colab runtime is connected to this workspace. Local Torch reports CUDA unavailable;
therefore no real GPU timing, peak VRAM or real pretrained encoder update is claimed.
The smoke must demonstrate finite updates and changed encoder parameters, checkpoint
save/reload including optimiser/scheduler/RNG, and natural 512-token inputs. On success
its owned model/optimiser checkpoints are discarded and only audit/history/manifest
remain. A failed smoke retains diagnostic evidence/checkpoints for inspection and is
never a valid full-training or embedding input. Do not enable later cells before
reviewing the GPU smoke results.

The following are **future commands, not executed in this task**:

```bash
# Fresh pretrained encoder, never resume Method 02/03/smoke weights.
python scripts/train_method04.py train --config "$CFG" --allow-full-training

# Interrupted real metric run only; substitute actual absolute paths.
RUN=/absolute/path/to/printed_metric_train_run
CKPT=/absolute/path/to/that_run/checkpoints/step_NUMBER_SUFFIX
python scripts/train_method04.py resume --config "$CFG" --run-dir "$RUN" \
  --checkpoint "$CKPT" --allow-full-training

python scripts/train_method04.py encode --config "$CFG" --run-dir "$RUN" --allow-full-encoding
CACHE=/absolute/path/to/printed_adapted_cache_hash
python scripts/train_method04.py baseline --config "$CFG" --run-dir "$RUN" \
  --cache "$CACHE" --allow-classifier-fit

# Separate later six-candidate decision; not implied by baseline.
python scripts/train_method04.py tune --config "$CFG" --run-dir "$RUN" \
  --cache "$CACHE" --allow-classifier-fit
CLASSIFIER_RUN=/absolute/path/to/printed_classifier_run
python scripts/train_method04.py report --config "$CFG" --run-dir "$CLASSIFIER_RUN"
python scripts/train_method04.py compare --config "$CFG" --run-dir "$CLASSIFIER_RUN"
python scripts/train_method04.py predict --config "$CFG" \
  --bundle "$CLASSIFIER_RUN/inference_bundle_manifest.json" --device cpu \
  --caption 'आज पहाड़ों की यात्रा #Travel'
```

Checkpoints are atomic, checksummed and owned by the run. Retention keeps the latest
resumable checkpoint after a new save succeeds; the completed last checkpoint is the
final one-epoch encoder. Resume requires the same source, package versions, numerical
environment, device, config, dataset and deterministic triplet manifest. It restarts
at the last completed optimiser boundary; uncheckpointed updates are lost. A run
lock prevents simultaneous writers. Bitwise cross-hardware reproducibility is not
promised. No pending gradients are saved. Future multi-epoch experiments need a
predeclared Development classifier-based selection policy; triplet loss is not proof
of category quality.

After training, extraction freezes the encoder and uses eval/inference mode. A new
checksummed chunk cache records adapted-weight SHA256, source revision, tokenizer,
cleaning/pooling/prefix/dtype/software identity, dataset/split, explicit IDs and token
length/truncation flags. Interrupted extraction resumes only compatible chunks; it
cannot reuse frozen Method 02 vectors. All classification records remain present.

## Evaluation, comparison and inference

Initial LR: C=1, balanced, lbfgs, tolerance .0001, max_iter 1000, seed 42, one numeric
thread. Optional grid is exactly `[.1, 1, 10] × [null, balanced]`, maximum six fits,
converged candidates only, highest Development fixed-23 macro-F1, earlier exact ties.
No scaling/PCA, calibration, encoder head or Train+Development refit is introduced.

Completed classifier runs write predictions, ordered per-category/provenance tables,
fixed-23 and true-supported-category subset macro-F1 (with category lists), nutrition
FP/FN, truncation/template-overlap subsets, confusion CSVs/figure, HTML, classifier,
label map, inference-bundle manifest and verified comparisons. Template-overlap means
Development signature also appears among Train captions; this is a heuristic.
The shared HTML is supplemented by CSV breakdowns. Public-observable and synthetic
results remain distinct; record provenance is not a human-label-quality guarantee.

Method 02's original **baseline** metrics are read from checksummed archived artifacts,
not rerun. Method 01 finalists use the existing verified archive reader. Original
Method 03 artifacts are not currently available at their previously recorded local
location; no Method 03 result is invented or re-evaluated. Fixed-LR representation
comparisons and later independently tuned results are labelled separately. Different
package versions and sequential Development selection remain comparison limitations.

Bundle loading verifies classifier, label order and adapted encoder/tokenizer files.
The encoder path is explicit; copying only `classifier.joblib` is insufficient.
Probabilities are uncalibrated, in saved class order, without Other/rejection rules.
CPU inference is supported explicitly; it does not change the training experiment.
Total inference footprint includes encoder weights. Cached-vector prediction speed
is reported separately from cleaning/tokenisation/encoding/probability inference,
model loading, sampling, metric updates, checkpoint I/O and fresh encoding.

## Resource estimates and verification

Measured local facts: no CUDA; E5 weights 1.11 GB; the machine has 8 GB unified RAM and
roughly 2 GB free disk at inspection. Full encoder training is blocked locally.
Plan **at least 10–15 GB free storage** on the GPU runtime/Drive for the pretrained
snapshot, final ~1.1 GB encoder, ~2.2 GB Adam moments plus RNG/checkpoint data, atomic
old/new checkpoint overlap, private transfer/data and ~104 MB of FP32 vectors.
Runtime memory also includes gradients, activations and three padded sequences per
triplet; real T4 feasibility must be measured, not assumed from weights alone.

There are 3,338 effective updates / 80,106 encoded training sequences. A planning-only
T4 budget is several hours (roughly 3–8 hours), based on the previous XLM-R experience,
**not measured E5 throughput**; fresh embedding extraction and I/O add time. This
range can be wrong with long-input padding, software/hardware differences or slow
Drive writes. Use the smoke's synchronised seconds/triplet × 26,702 and its separate
encoding sample estimate, then add encoder loading, token audit, checkpoint I/O,
classifier fitting and reporting. Smoke estimates disclose their small, long-anchor
sample and exclude download/other-stage costs. No compute-unit price or guarantee is
claimed and no infrastructure was provisioned.

Focused checks from repository root:

```bash
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest \
  --confcutdir=backend/tests/unit backend/tests/unit/test_fine_tuned_embeddings.py \
  backend/tests/unit/test_frozen_embeddings.py backend/tests/unit/test_transformer_classification.py -q
ruff check backend/app/ml/training/category_classification/category_classification_method_04_FINE_TUNED_EMBEDDINGS \
  scripts/train_method04.py scripts/package_method04_colab.py backend/tests/unit/test_fine_tuned_embeddings.py
```

Fixtures cover protected data, deterministic cross-group sampling/template rejection,
no-positive handling, known triplet loss, partial-window gradients/parameter updates,
checkpoint restore, adapted cache invalidation/ID alignment, Train-only classifier
fit, bundle prediction consistency and label/subset metric ordering. GPU smoke is a
separate explicit notebook action. Previous method sources, datasets, models, caches,
databases, Test and root AGENTS.md remain unchanged.

## Later authorised six-configuration classifier tuning

After the fixed classifier has completed, the notebook's **Optional bounded classifier
tuning** cell runs the already implemented `tune` action. Set
`RUN_CLASSIFIER_TUNING = True` in that cell only, with the existing `CFG`, `ENCODER_RUN`
and actual complete adapted `CACHE` still defined. No replacement ZIP, encoder
training or embedding extraction is needed: the original transfer already contains
this action. Keep other execution flags false and avoid Run all.

The six fits use C=.1/1/10 crossed with null/balanced class weights. This invocation
fits six candidates, including the baseline setting again; it reuses embeddings,
not the previous fitted classifier. Train-only fitting, fixed-23 Development macro-F1
selection, converged candidates only and first-declared exact ties remain unchanged.
Earlier post-hoc category merges/exclusions are not the tuning objective.

A new immutable classifier run preserves the fixed baseline and all encoder/cache
artifacts. Its `candidate_attempts.json` and `tuning_results.csv` contain every trial;
`manifest.json` records `selected_settings`. Selected predictions, metrics, bundle,
report and comparison are saved together. The encoder is loaded only for a small raw
inference benchmark after cached-feature fitting; this is why the existing CUDA
runtime is still useful. No full encoder model download is needed for that benchmark
when the completed adapted checkpoint is available.

The previous measured baseline fit took about 4.79 seconds; six similar fits suggest
roughly 30 seconds of fitting, plus Drive reads, checkpoint verification, inference
benchmark and report generation. Allow a few minutes; this is an estimate, not a
measured tuning runtime. The search has not been executed locally.
