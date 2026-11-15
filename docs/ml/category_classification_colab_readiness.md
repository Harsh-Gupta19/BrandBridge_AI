# Colab artifact audit and inference readiness

This implements Step 3 for the five candidates in the frozen register: Method 01
Logistic Regression and Linear SVM, Method 02 frozen E5 plus classifier, Method 03
fine-tuned XLM-R and Method 04 adapted E5 plus classifier. It predicts two ad hoc
captions per candidate. It does not measure accuracy, train, tune, access databases,
read reserved Test data or recompute Development predictions.

## Files to transfer

Open `notebooks/model_experiments/BrandBridge_Category_Readiness_Colab.ipynb` in
Colab. Build the small code-only ZIP from the repository root:

```sh
python scripts/package_category_readiness_colab.py
```

The command prints the exact ZIP path, SHA-256, size, code revision and dirty-tree
status. Upload that ZIP unchanged to this proposed destination (create `code` if
needed):

```text
MyDrive/BrandBridge_category_classification_freeze_01/code/<printed ZIP filename>
```

The ZIP contains reusable inference/audit modules, import dependencies under their
original Python module paths, the frozen register, versioned taxonomy definitions,
minimal requirements, fixture tests and this guide. Some training-package source
helpers are included because saved pipelines and inference modules import them;
no training entry-point script, datasets, model weights or credentials are bundled.
Each included file has a hash in `transfer_manifest.json`. Uncommitted source is
explicitly identified; this is a code snapshot, not a claim of a clean commit.

Keep the frozen artifacts in the four sibling folders already supplied by the user:

```text
BrandBridge_category_classification_freeze_01/
├── BrandBridge_Method01/
├── BrandBridge_Method02/
├── BrandBridge_Method03/
└── BrandBridge_Method04/
```

These Drive contents and their completeness have not been independently verified.
Method 01 nested inside Method 04 is obsolete. A cache of embeddings cannot replace
encoder weights. No dataset upload is needed for these two-caption checks.

## Run the notebook

Choose **Runtime → Change runtime type → T4 GPU** (or another available CUDA GPU).
Run cells A–K in order, including normal Google Drive authorisation in B. In C edit:

- `ARTIFACT_ROOT`: actual mounted freeze folder. The suggested
  `/content/drive/MyDrive/BrandBridge_category_classification_freeze_01` is unverified;
  a shared folder or shortcut may mount elsewhere.
- `CODE_BUNDLE`: exact uploaded ZIP path; replace the placeholder filename.
- `EXPECTED_BUNDLE_SHA256`: exact hash printed by the packaging command.
- `OUTPUT_ROOT`: new readiness results, separate from preserved run directories.
- `LOCAL_STAGE`: disposable local scratch, normally `/content/brandbridge_readiness`.
- `CANDIDATES`, `DEVICE` and `BATCH_SIZE`: defaults select all five, CUDA for
  transformers and batch size 1. Method 01 always uses CPU. CPU for transformers
  requires an explicit `DEVICE = 'cpu'`; CUDA failures never trigger an automatic switch.
- `METHOD_LOCATIONS`, search bounds and `ARTIFACT_PATHS`: adjust only if required.
  The register and scenario paths derive from the staged code root in D.

D verifies the ZIP and stages code safely. E installs the minimal inference
requirements while retaining Colab's installed Torch. If it reports that an already
imported dependency changed, restart the runtime and run B–K again. Compatible
sklearn/joblib versions are checked before unpickling; different recorded versions
use isolated worker environments inheriting Colab's Torch installation. Installing
Python dependencies is permitted. Model-hub downloads are disabled.

F reports RAM, disk, CUDA and package versions. G audits before model loading and
saves its findings. H stages only required inference files with verified hashes.
I runs separate sequential candidate workers, releasing each process before the next.
J displays readiness and predictions. K verifies persistence. A candidate failure
must not prevent checks for other candidates.

## Missing or ambiguous files

The bounded search uses registered run identities and preservation hashes; it never
chooses the first or newest checkpoint. Multiple plausible matches block that
candidate and show the paths. Set an explicit role mapping in C and rerun from G:

```python
ARTIFACT_PATHS = {
    '<candidate ID shown by the audit>': {
        '<role shown by the audit>': 'BrandBridge_MethodXX/exact/run/path/file'
    }
}
```

Paths are relative to `ARTIFACT_ROOT`. For an explicitly configured method ZIP,
member overrides use `relative/archive.zip::member/path`. Configure that method's
`METHOD_LOCATIONS` entry to the ZIP itself. Archives are read without extracting
unrelated history. Missing weights, missing shards, unverifiable identities or
incompatible classifier dependencies require supplying the exact preserved files;
there is no download or replacement-model fallback. Source/copy integrity and
independently verified preservation identity are separate findings.

## Interpret results

Readiness columns separately report registration, resolution, identity, complete
files, staging, loading, English inference and Hindi/Hinglish inference. Empty/null
means unexecuted. A successful row requires the applicable checks to pass, not just
finding a folder. Load failures and partial results remain visible with log paths.
Strict weight-key checks reject newly initialised/missing/unexpected components.
Original source manifests are unchanged. Where relocation requires it, new staging
metadata records runtime path bindings and the hashes of both source and derived
bundles.

The two inputs are `My morning gym session 💪` and
`Aaj gym mein strength training ki 💪 आज की अच्छी शुरुआत!`. Each is predicted once;
existing versioned mappings produce `original_23` and `reduced_12` displays.
Lifestyle stays separate. Excluded predictions display “Outside reduced taxonomy —
original prediction: <category>”; that is a mapping status, not a failure or an
out-of-distribution detector. No alternate category or score renormalisation occurs.
Probabilities, transformer softmax scores and SVM margins retain their native meaning
and are not calibrated or directly comparable. Timings cover this smoke check only.

## Outputs and interruption recovery

Each attempt creates unique local and Drive run directories. Expected outputs are
`readiness_summary.csv`, `artifact_inventory.json`, `artifact_validation.json`,
`smoke_predictions.csv`, `smoke_predictions.json`, `session_manifest.json`,
`environment.json` and worker logs. Audit results are persisted before loading;
each worker's success or failure is saved afterwards. Completion means the configured
checks finished, not that every candidate passed. Check `drive_save_verified` and
read-back verification in K before assuming results are persistent.

If Drive saving fails, local files are retained and the notebook prints the exact
recovery directory. Download those report files through Colab's Files panel before
ending the runtime; local scratch does not survive runtime deletion. If interrupted,
inspect the latest saved run first, then rerun B–K with only unfinished candidates
selected. This creates another unique run; it never resumes training or overwrites
the previous reports. Staged weights can be copied again from frozen Drive sources.

## Local verification versus live verification

Local verification uses tiny fixtures and stub adapters, including ambiguity,
missing shards, source/copy hashes, isolated failures, taxonomy mappings, persistence
and notebook syntax. It does not establish that uploaded models load on Colab.
Drive path resolution, completeness, exact dependency availability, memory capacity,
strict real-model loading and both captions remain pending live execution. Share the
new readiness summary, artifact validation and relevant logs to resolve failures.

Reproduce the focused checks from the repository root:

```sh
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest --confcutdir=backend/tests/unit backend/tests/unit/test_category_readiness.py backend/tests/unit/test_category_console.py backend/tests/unit/test_frozen_embeddings.py -q
ruff check backend/app/ml/inference/colab_readiness backend/tests/unit/test_category_readiness.py scripts/package_category_readiness_colab.py backend/app/ml/inference/category_console/adapters.py backend/app/ml/training/category_classification/category_classification_method_02_FROZEN_EMBEDDINGS/encoder.py
```

### Legacy Method 02 position-index buffer

Some preserved E5 snapshots include `embeddings.position_ids`, while the current
Transformers backbone regenerates it as a non-persistent buffer, omitting it from
`state_dict()`. The worker permits this one Method 02 discrepancy only when the
saved tensor and the registered runtime buffer match exactly in shape, dtype and
values. It verifies the small tensor from the hash-verified staged safetensors file
and records `model_key_compatibility`. Every other key discrepancy still fails.
No learned weights, source artifacts, precision or preprocessing are changed.
