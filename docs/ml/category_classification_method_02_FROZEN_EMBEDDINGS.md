# Method 02: frozen multilingual E5 + Logistic Regression

Exact identifier: `category_classification_method_02_FROZEN_EMBEDDINGS`.
Offline research only; no production integration, database access or Test evaluation.
Follow the [working agreement](category_classification_working_agreement.md).
The real experiment is complete; see [measured results and local artifacts](category_classification_method_02_results.md).
It is now independently [archived with its cache and pinned encoder](../../experiments/category_classification/archives/method_02_v1_20261112T181414Z_72947b67/README.md).
Keep both original outputs and the complete archive payload; new methods use separate outputs.

## Data and encoder contract

Reuse `experiments/category_classification/datasets/freeze_v1_caption_v1` unchanged:
26,708 Train posts (937 creators, 636 independent groups) and 6,986 Development posts
(234 creators/groups), original 23 sorted categories. SHA256 is over **raw file bytes**:

* `dataset.parquet`: `fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05`
* `split_manifest.parquet`: `c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4`

Validation checks exact saved assignments, record counts, pool-only roles, unique IDs,
creator/identity/group/exact-caption isolation, original labels and shared cleaning.
No new records, splits, topic/profile features or Test encoding are allowed.

The one encoder is `intfloat/multilingual-e5-base`, resolved to commit
`d128750597153bb5987e10b1c3493a34e5a4502a` through the public Hugging Face API.
The [official model card](https://huggingface.co/intfloat/multilingual-e5-base)
requires `query: ` for classification features, including non-English inputs;
it specifies 768 dimensions, attention-mask-aware mean pooling and L2 normalisation.
Sentence Transformers' pooling is checked at runtime, parameters are frozen, and
execution uses evaluation/inference mode, float32 and deterministic Torch algorithms.
Tokenizer and encoder use the same exact revision; no remote model code is trusted.

Shared cleaning preserves originals and applies NFC, whitespace and `BBURL`/`BBMENTION`
placeholders. It does **not** lowercase: Method 01's `cleaning.lowercase` configuration
belongs to its TF-IDF vectorizer. Existing leading `query: ` prefixes are treated as
pipeline markers and collapsed so the encoder receives exactly one. No labels are added.
Long captions are tokenizer-truncated to 512 tokens including prefix/special tokens;
records are retained. No chunking, translation, stemming or stopword removal occurs.

## Commands from the repository root

```bash
conda activate brandbridge
python -m pip install -r backend/requirements-frozen-embeddings.txt
```

Use the following configuration argument for every command:

```bash
CFG=experiments/category_classification/configs/category_classification_method_02_FROZEN_EMBEDDINGS.yaml
python scripts/train_category_classifier.py inspect --config "$CFG"
python scripts/train_category_classifier.py download --config "$CFG"
python scripts/train_category_classifier.py token-audit --config "$CFG"
python scripts/train_category_classifier.py encode --config "$CFG"
```

`smoke` and `audit` perform the same tokenizer audit/smoke; `resume` performs the
same validated encoding action. Download is explicit; all later actions load only
the local pinned snapshot. No caption text is sent to Hugging Face. The smoke uses
deterministic length/provenance/script/emoji coverage and records speed, memory and
an approximate full-run estimate. Script heuristics do not establish language labels.

The encode command prints a hash-named cache directory. Substitute that exact path:

```bash
CACHE=experiments/category_classification/outputs/method02_embedding_cache/REPLACE_WITH_PRINTED_HASH
python scripts/train_category_classifier.py resume --config "$CFG" --cache "$CACHE"
python scripts/train_category_classifier.py baseline --config "$CFG" --cache "$CACHE"
python scripts/train_category_classifier.py tune --config "$CFG" --cache "$CACHE"
python scripts/train_category_classifier.py report --config "$CFG" --run-dir /absolute/path/to/run
python scripts/train_category_classifier.py compare --config "$CFG" --run-dir /absolute/path/to/run
```

Resume recomputes the expected identity from config/data, then resumes only matching
chunks under that identity; its `--cache` flag is unnecessary. A complete cache is
validated and reused without encoding again. Partial caches retain failure status.
Never repair corrupted chunks by overwriting them: diagnose the error first.

Outputs, local model snapshot and caches are private under ignored `outputs/` by
default. Configurable alternative paths must be outside Git or inside that ignored root.
Run directories are unique. Keep them and the model snapshot for repeatability.

## Configuration, search and devices

Edit the tracked YAML for batch/device/resources, storage paths and classifier search.
Default encoder batch is 8, Torch CPU threads 2, atomic cache chunk 256. `auto` chooses
available MPS, then CUDA, then CPU, and records the actual choice. A runtime error
does not trigger fallback. If smoke fails, explicitly select a smaller batch or CPU
and rerun smoke; this creates a different cache identity. Do not enable implicit
`PYTORCH_ENABLE_MPS_FALLBACK=1`. A device change requires revalidation and a new cache.

Baseline is L2 Logistic Regression, C=1, balanced weights, lbfgs, tolerance .0001,
max_iter=1000, seed 42, one numeric thread. The bounded grid is
`C: [0.1, 1.0, 10.0]` × `class_weight: [null, balanced]`, in declared ParameterGrid
order (C first). Highest Development macro-F1 wins, ties retain the first candidate.
Only converged candidates qualify; warnings/failures remain in the attempt log.
The matching completed baseline is reused at candidate 3 only when data/cache,
source, environment and fitting settings match. Finish source edits before running
baseline/tune if you want this reuse. No learned transform or encoder is fitted on
Development, and no Train+Development refit occurs.

Metrics use all 23 categories in fixed sorted order; absent-category scores and
undefined precision/recall/F1 are zero, with supports recorded. Creator-average
accuracy averages creator-level accuracies equally. Every candidate has aggregate,
provenance and nutrition metrics and inspectable Development predictions. The selected
run adds provenance per-category metrics and truncated/non-truncated results.

## Files and outputs

Under `backend/app/ml/training/category_classification/`:

| File | Responsibility |
|---|---|
| `data_contract.py` | Shared immutable dataset/split and leakage validation |
| `category_classification_method_02_FROZEN_EMBEDDINGS/config.py` | Strict configuration and resource limits |
| `.../encoder.py` | Pinned download, exact input preparation, frozen encoder |
| `.../cache.py` | Token audit, smoke, checksummed atomic chunks and ID alignment |
| `.../runner.py` | Train-only baseline/search, metrics, runtime and archived comparison |
| `.../inference.py` | Trusted bundle save/load and raw-caption predictions |
| `.../cli.py` | Dispatch through the existing training script |

Common `app/ml/evaluation/category_classification.py` provides metrics and report
rendering; Method 01 was not copied. Tests are in `backend/tests/unit/test_frozen_embeddings.py`.

Cache stores `.npy` float32 chunks plus Parquet post-ID mapping, split/provenance,
token length/truncation and original/cleaned/exact-input hashes. String hashes use
shared SHA256 `digest()` over JSON-encoded UTF-8 strings; dataset hashes use raw bytes.
Manifests record full encoder/library/device/text/data identity, chunk checksums and
status. Explicit ID lookup aligns embeddings with requested data, even if reordered.

Run outputs include resolved config, manifest/checksums, cache reference, candidate
attempts and artifacts, ordered metrics, provenance/truncation breakdowns, nutrition
FP/FN, private predictions, count/normalised confusion matrices and figure, summary,
`report.html`, `comparison.html`, `method_comparison.csv`, classifier, label map and
`inference_bundle_manifest.json`. HTML captions are escaped and report assets embedded.
Comparison reads both verified Method 01 finalists from their archive; it does not
rerun them. Runtime comparisons disclose different sample sizes/devices/boundaries:
cached-vector classification is not end-to-end inference. Model download, loading,
embedding generation, classifier fit/search and warm raw-caption inference are separate.

## Predict new captions

```bash
python scripts/train_category_classifier.py predict --config "$CFG" \
  --bundle /absolute/path/to/run/inference_bundle_manifest.json \
  --caption 'आज का खाना बहुत अच्छा है 🙂'
```

Alternatively use `--caption-file /path/to/captions.json`, a JSON array of strings.
Python API: import `load_bundle` and `predict_captions` from the Method 02
`inference` module; load the manifest, then pass classifier, encoder and caption list.
Empty lists return no predictions; blank captions fail. Only load trusted local
joblib artifacts. The bundle checks classifier/label hashes and restores the exact
encoder pipeline. Preserve its pinned model files too: the classifier alone is not
a deployable pipeline. Different device/library configurations require explicit
revalidation. Outputs select one of 23 classes with class-ordered, uncalibrated
probabilities; no Other class or rejection threshold is implemented.

## Verification and interpretation

```bash
cd backend
pytest tests/unit/test_frozen_embeddings.py tests/unit/test_category_classification.py tests/unit/test_category_audit.py -q
ruff check app/ml/training/category_classification tests/unit/test_frozen_embeddings.py
# Optional real encoder test, after explicit model download:
BB_REAL_ENCODER_SMOKE=1 pytest tests/unit/test_frozen_embeddings.py -k real_encoder -q
```

Normal tests use deterministic fake vectors without network/GPU/database access,
including interrupted-cache resume, reordered IDs, protected roles, prefix/truncation,
Train-only fitting, baseline reuse and trusted-bundle probability consistency.
Fixture scores never represent the real experiment.

Development has 6,517 synthetic and 469 public-observable records (93.28% synthetic).
Unknown label provenance prevents treating public-observable labels as verified gold.
The existing 1,576 template signatures span final Train/Development and affect 3,408
Development captions (48.78%); they are heuristic template groups, not semantic-dedup
certification. Rare supports (sports: one Development post), sequential Development
tuning and absent reviewed language labels limit conclusions. Method 02 does not
use protected Test data; prior separately authorised creator inspection is not used
here and is not erased by this claim. No production approval follows from these scores.
