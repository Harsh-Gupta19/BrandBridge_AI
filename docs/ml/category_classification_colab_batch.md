# Colab batch prediction and inspection (Step 4)

The new notebook is
[BrandBridge_Category_Batch_Prediction_Inspection.ipynb](../../notebooks/model_experiments/BrandBridge_Category_Batch_Prediction_Inspection.ipynb).
The [Step 3 notebook](../../notebooks/model_experiments/BrandBridge_Category_Readiness_Colab.ipynb)
remains unchanged as a diagnostic tool. All candidates are frozen; no training,
tuning, refitting, database access, reserved Test access or formal evaluation is
implemented in this workflow. Uploaded labels are user metadata only.

## Verified context and open information

The user reports successful Step 3 runs for all five registered candidates: Method
01 LR/SVM on CPU and Methods 02/03/04 on CUDA with float32. This establishes small
inference executability, not accuracy. Local implementation tests use synthetic data
and stub adapters. We have not independently inspected the live Drive results or
performed Colab batch inference from this development environment.

The Method 02 successful run was supplied as
`readiness_outputs/2026-11-14_105830_artifact_readiness_86b963ac` under the freeze root.
The exact earlier successful run folder for Methods 01, 03 and 04 must be supplied
in the notebook. Each candidate may reference a different successful run. A folder
name alone is insufficient: the notebook validates successful per-candidate flags,
registered candidate/run identities, preservation hashes and reference metadata.

## Upload and first run

Build the existing code-only transfer workflow with its new batch option:

```sh
python scripts/package_category_readiness_colab.py --workflow batch
```

The command prints the exact ZIP filename, SHA-256, size, revision and dirty-tree
status. Upload that ZIP unchanged into
`MyDrive/BrandBridge_category_classification_freeze_01/code/`. Open the new notebook
in Colab. Upload your exploratory CSV into `inputs/` under that same root, or choose
another explicit accessible path. No model or embedding-cache re-upload is needed
if the Step 3 sources remain available. No model weights are bundled or downloaded.
The bundle includes inference/audit/batch source, original import paths for custom
pickles, register, taxonomies, report template, minimal requirements, notebooks,
tests and a clearly marked synthetic CSV fixture. It excludes application services,
credentials, real datasets, model weights and embedding caches.

Choose Runtime → Change runtime type → T4 GPU (or available CUDA GPU). Run cells
1–12 top-to-bottom after editing cell 3:

| Setting | Required choice |
|---|---|
| `ARTIFACT_ROOT` | Actual mounted freeze root; suggested MyDrive location is configurable |
| `CODE_BUNDLE`, `EXPECTED_BUNDLE_SHA256` | Exact newly uploaded ZIP and printed hash |
| `INPUT_CSV`, `ENCODING` | Explicit exploratory CSV, normally UTF-8 |
| `CAPTION_COLUMN`, `ID_COLUMN` | Caption header and optional supplied ID header |
| `METADATA_COLUMNS` | Only fields explicitly selected here are exported; labels remain metadata |
| `ROW_LIMIT` | Default 100 parsed rows, including blank captions; `None` explicitly selects all |
| `CANDIDATES` | Any explicit subset of the five registered candidate IDs |
| `READINESS_RUNS` | Successful Step 3 folder per selected candidate; no automatic newest selection |
| `DEVICE` | `cuda` for transformers; choose `cpu` explicitly if desired; Method 01 always CPU |
| `BATCH_SIZE` | Default 1; operational batch setting only; no change to max length or precision |
| `PERSISTENCE_CHUNK_SIZE` | Default 25 rows; save each completed chunk before further prediction |
| `OUTPUT_ROOT`, `LOCAL_STAGE` | Persistent new batch runs and separate disposable local staging |
| `RESUME_RUN`, `RETRY_FAILED` | `None`/False for a new run; explicit path and retry policy for recovery |

Frozen register and scenario paths derive from the staged code root in cell 4 and
are passed explicitly to `BatchConfig`; adjust there for reviewed alternate versioned
mapping definitions. The suggested four method folders are siblings. Runtime source
paths come from verified Step 3 records, not a recursive Drive search. If moving
artifacts or changing accounts, use Step 3 to establish new verified bindings first.

Run the synthetic fixture first if desired:
`INPUT_CSV = CODE_ROOT / 'backend/tests/fixtures/category_batch/exploratory_fixture.csv'`
after code staging, `ID_COLUMN='supplied_id'`, `METADATA_COLUMNS=['note']`. The CSV
contains invented inputs and is not a benchmark. For a normal run configure your
Drive CSV in cell 3. Review the bounded input preview and execution plan before cell 9.
There are no predicted-duration promises; progress reports saved rows and elapsed time.

## Shared components and fixes

Uses Step 3 `ReadinessConfig`, environment/resource checks, exact preservation hashes,
`Source`/`stage_candidate`, verified staging manifests, `worker_python`, `StagedCatalog`
and strict `_check_model_keys`, including the narrow Method 02 position-ID exception.
That exception verifies saved/regenerated buffer shape, dtype and values; no general
missing-key exemption is introduced. Existing `CandidateAdapter` and method loaders
keep prefixing, cleaning, tokenizer limits (512), mean pooling, normalisation, eval
mode and disabled gradients. Optional runtime batching defaults to the existing 1.

The Colab dependency repair is now reusable: venv creation does not call `ensurepip`;
host pip targets the isolated sklearn/joblib cohort with `--python`/`--no-deps`, then
checks the actual versions. Colab Torch is retained. Dependency stderr appears in
candidate failures. Installing compatible dependencies is permitted; model downloads
are offline-disabled. If changing code bundles or imported dependencies, restart the
Python session before re-staging code. The original readiness notebook remains usable.

## Input identity and purpose

CSV uses strict standard-library text parsing, not pandas NA inference. `NA`, `nan`,
Unicode, emojis and multiline captions remain exact text. A malformed row or duplicate
header is rejected. Each row ID combines the exact source-byte SHA-256 and zero-based
parsed data-row position; duplicate supplied IDs and repeated captions stay separate.
Blank/whitespace-only rows are `skipped_blank` and never enter a model. Every selected
row remains in exports. The default input safety bounds are 50 MB and 100,000 parsed
rows, configurable in `BatchConfig`; larger reports require appropriate RAM/disk.
Configuration purpose must be exploratory; explicit reserved Test path names and
purpose/split/creator-role markers are rejected. This is not automatic verification
that an arbitrary uploaded file is free of protected data; choose inputs responsibly.

The input snapshot stores only the selected population and selected metadata. Original
captions remain exact in JSONL. CSV exports prefix formula-like user values with an
apostrophe for spreadsheet safety; use JSONL when exact text is required. No unrelated
CSV columns are persisted. A CSV label is never used as ground truth or a model input.

## Execution, saving and failure handling

Each candidate runs in a separate process and processes all remaining valid rows
before the next candidate starts. Transformers use the explicitly configured device
and float32. Operational load/inference/persistence/elapsed timings are separate;
CUDA is synchronized. Native LR probabilities, SVM margins and transformer softmax
scores retain their types and are not calibrated/comparable across models. Token
counts/truncation flags are recorded where the existing adapter supports them.

A worker sends each completed persistence chunk to its parent and waits for a durable
save acknowledgement before starting the next chunk. Each chunk has immutable JSON,
a SHA-256 and a completion record verified by readback. Unacknowledged local prediction
files remain in the printed recovery directory. Only completed durable chunks count
as successful. Failed or missing predictions never become category labels. Load/OOM
failure records settings and affected rows, preserves earlier chunks, releases the
worker and permits other candidates to continue. There is no automatic OOM retry or
change to precision, max length, preprocessing or device.

On KeyboardInterrupt, completed chunks survive and unprocessed work is marked
interrupted/cancelled where possible. A hard runtime loss cannot execute cleanup;
explicit resume reconstructs successful work from committed Drive chunks and treats
uncommitted work as pending. Mounted Drive readback/rename is best effort, not a
transactional database or a guarantee against account disconnection/cloud loss.
Do not run two writers against one run. If persistence fails, inference stops and
local recovery paths are displayed. Download local files before deleting the runtime.

## Resume and corruption recovery

Set `RESUME_RUN` to the exact existing batch directory, not a report subdirectory.
Resume checks input bytes/hash, parsing, selected row IDs, columns/metadata, candidate
and artifact identities, device/precision and code/bundle identity. Incompatible
settings require a new run. Taxonomy identity is report metadata, so saved originals
can be remapped without inference. Smaller inference/persistence batches are explicitly
allowed, recorded as a new attempt, and do not mix different model identities.

Explicit resume retries pending/interrupted work and skips verified successes.
Previously failed candidates are skipped unless `RETRY_FAILED=True`. Set that after
reviewing the failure and, for OOM, explicitly reducing `BATCH_SIZE`. All historical
chunks and report generations remain intact; there is no automatic latest-run resume.

Missing/corrupt committed chunks, duplicate row predictions, orphan finalized chunk
files and lost previously recorded successes block resume. `.pending_*` writes never
count as committed. Inspect the error and local recovery files first. For a damaged
or orphan chunk, explicitly quarantine the named JSON and its completion marker:

```python
from app.ml.inference.colab_batch.persistence import recover_chunk
recover_chunk(Path(RESUME_RUN), '<candidate ID>', '<exact chunk basename>.json')
```

Quarantine is an explicit recovery operation, not automatic acceptance of partial
results. If it removes formerly committed rows, the durable-count guard will still
block resume. Start a new run for those inputs, or restore the original valid chunk
from a verified backup. Do not manually disable checksum/count checks. An orphan that
never committed can be quarantined and then resumed normally. Keep the quarantine
and logs for inspection; frozen source artifacts are never changed by recovery.

## Outputs and report interpretation

Unique run folders contain `session_manifest.json`, `environment.json`,
`input_manifest.json`, selected `input_snapshot.json`, `status.json`, immutable
`chunks/<candidate_id>/` and `logs/`. The manifest records code revision/dirty state,
bundle hash, input selection, exact candidates/artifacts, readiness references,
scenario definitions and execution attempts/settings. No former run is overwritten.

Each report generation is under a unique `reports/<generation>/` with:

- `predictions_long.csv` and exact-text `predictions_long.jsonl`.
- `predictions_wide.csv` with candidate columns.
- `scenario_summaries.json` with completion and descriptive counts.
- Self-contained, paginated `report.html`.
- `report_manifest.json` with mapping definitions/hashes and output checksums, plus
  `COMPLETE` only after output readback. This marker does not imply all candidates passed.

The report includes caption/metadata searches, scenario/category/candidate filters,
pair/any disagreement, outside-reduced and incomplete filters. It safely embeds JSON,
uses DOM text rather than injected HTML and renders at most 25 table rows per page.
The complete selected population is retained in both views. Reduced mappings reuse
versioned definitions: Beauty/Fashion merge, Lifestyle stays separate, Fitness/Sports/
Yoga merge, and Food/Nutrition merge. Excluded predictions display their original
label, remain visible and never trigger second-best prediction or renormalisation.

Agreement is descriptive, not accuracy. Each pair and all-selected summary states
participants, numerator, denominator and missing-result count. The denominator
requires successful predictions from every participating candidate and substantive
mapped categories. Outside-mapping rows are separately counted; two outside outcomes
do not create a substantive agreement. Blank/failed rows are unavailable, not agreement.
Disagreement is not an error without reviewed ground truth.

## Regenerate reports without a GPU

After staging code/dependencies in a CPU session, use an explicit saved run and
current reviewed versioned definitions. No readiness preflight or model loading is
needed for this path:

```python
from pathlib import Path
from types import SimpleNamespace
from app.ml.inference.colab_batch.preflight import scenarios
from app.ml.inference.colab_batch.report import regenerate

definitions = scenarios(SimpleNamespace(scenario_paths=SCENARIO_PATHS))
new_report = regenerate(
    Path('/content/drive/MyDrive/.../batch_prediction_outputs/<exact run>'),
    definitions,
    Path('/content/brandbridge_readiness/report_recovery'),
)
print(new_report / 'report.html')
```

This checks chunk hashes and saved input identity and creates another report generation.
It never repeats inference or replaces the original report. A new mapping must have
its own versioned definition and hash; do not rewrite archived scenario definitions.

## Verification

Run from the repository root in the project Python environment:

```sh
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest --confcutdir=backend/tests/unit backend/tests/unit/test_category_batch.py backend/tests/unit/test_category_readiness.py backend/tests/unit/test_category_console.py backend/tests/unit/test_frozen_embeddings.py -q
ruff check backend/app/ml/inference/colab_batch backend/app/ml/inference/colab_readiness backend/app/ml/inference/category_console/adapters.py backend/tests/unit/test_category_batch.py backend/tests/unit/test_category_readiness.py scripts/package_category_readiness_colab.py
```

Tests use the synthetic fixture/stub models, including a real lightweight worker
process to exercise chunk acknowledgements. They cover strict input parsing, row
identity, resume rejection/reuse, interrupted/corrupt/missing/duplicate chunks,
candidate failure isolation, remapping, denominators and CSV/HTML safety. Notebook
cell syntax is compiled. A fixture HTML artifact and its JavaScript are inspected
locally. Real candidate batch behavior, uploaded readiness records, available Colab
resources and mounted Drive persistence remain pending live execution.

Local implementation validation: the combined focused suite passed 72 tests with
one optional-dependency skip. The new batch suite passed 25 tests. A generated
seven-row/two-stub-candidate HTML report retained all 14 status records. Its
JavaScript was exercised with a lightweight DOM harness for caption search,
incomplete rows, scenario switching and pair disagreement. This is structural and
interaction validation, not a claim of a visual browser review or real model quality.
The transfer ZIP was also extracted in isolation, with every bundled file hash
verified and the batch/readiness fixture suites run against the extracted code.

### Input eligibility versus execution status

Historical snapshots/chunks use `input_status: pending` to mean a nonblank caption
was initially eligible for prediction; this field was never an execution-completion
indicator. Consolidated views and new report generations now expose that as
`input_validation_status: valid_caption` (or `skipped_blank`) and omit the ambiguous
`input_status` field. `execution_status` remains the authoritative per-candidate
outcome. A valid input may still have pending or failed execution for one candidate.
Historical input snapshots/chunks retain their original bytes and checksums.
Regenerate a new report from saved predictions to apply this presentation correction;
no inference, GPU, model changes or modification of previous reports is needed.
