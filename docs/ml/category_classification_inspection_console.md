# Local Category Prediction and Inspection Console

Exploratory inference on team-supplied captions, separate from formal evaluation.
Uses the existing [frozen candidate register](category_classification_frozen_register.md)
and versioned [original_23 / reduced_12 scenarios](category_classification_comparison_guide.md).
No training, tuning, candidate selection, refitting, production integration or Test
access is part of this console. Existing model/data/report files remain unchanged.

## Start and use

From the repository root:

```bash
conda activate brandbridge
python scripts/run_category_inspection_console.py --port 8765
```

Open **http://127.0.0.1:8765**. The standalone FastAPI application never imports the
production application, database settings or database connection. It uses existing
FastAPI/Uvicorn/Pydantic and optional ML dependencies; no new framework is required.
An absolute script path also works from another working directory.

The console is loopback-only and rejects foreign browser origins. No arbitrary
server paths, model uploads or checkpoint choices are accepted through the UI.
Only candidates in the frozen register can execute. Report availability and model
inference readiness are displayed separately.

Single caption:

1. Keep the default Method 01 Logistic Regression, original_23 and CPU, or explicitly
   select other available candidates/device. No model is loaded during startup.
2. Paste a caption and click **Predict caption**. Blank inputs are rejected.
3. Inspect original category, mapped category, native score type/value, run identifier,
   actual device, truncation and batch timing. Expand details for long identifiers.
4. Change taxonomy view to remap the same stored original predictions. No model rerun
   or second-best label selection occurs. No cross-model confidence winner is shown.

CSV:

1. Choose a UTF-8 CSV, select its caption column and optional ID column, then **Preview CSV**.
2. Check the selected candidates, row count and sample rows, then **Predict CSV**.
3. Repeated supplied IDs remain metadata; session UUID + original row position creates
   unique stable row IDs. Input order, Hindi/Hinglish, emojis and multiline text survive.
4. Blank captions are explicitly skipped and never passed to the model. Completed
   results survive a later candidate failure. Uploaded label-like columns are ignored:
   this application never calculates accuracy or F1.
5. Download predictions CSV, exact-text predictions JSON and session metadata JSON.
   Reviews have separate CSV/JSON downloads.

Default limits: 2 MB CSV, 500 rows, 20,000 characters per caption, inference batch 1
(configurable in the UI up to 4). Administrators may choose stricter file/row limits:

```bash
BB_CONSOLE_MAX_ROWS=100 BB_CONSOLE_MAX_FILE_BYTES=1048576 \
  python scripts/run_category_inspection_console.py
```

These environment settings cannot exceed the conservative 500-row/2-MB caps. UTF-8
byte length is checked independently from character count. Oversize files/rows fail
with clear messages; no records are silently dropped.

## Native predictions and scenarios

The adapter uses preserved preprocessing separately for each method:

- Method 01 loads its trusted saved pipeline and calls the existing inference helper.
  Cleaning, vocabulary/IDF, word/character features and classifier `predict` stay intact.
- Method 02 uses the saved E5 configuration and exact pinned locally resident snapshot,
  existing `encoder_input` / E5 encoder, and registered classifier. New captions are
  encoded afresh; there is no training-cache lookup or caption matching. The explicit
  runtime device/batch/cache location may differ from the archived benchmark; runtime
  identity and actual device are recorded, without claiming benchmark equivalence.
- Method 03 uses its existing checksum-verified inference bundle and selected checkpoint,
  existing tokenisation/no-prefix recipe and transformer softmax inference.
- Method 04 uses its existing adapted encoder/classifier bundle; a missing adapted
  checkpoint is an unavailable candidate, never replaced by pretrained E5.

For sklearn classifiers `model.predict` supplies the original predicted label. Native
scores are looked up for that label; probabilities are not used for a homemade argmax
or a cross-model ranking. Method 01 SVM scores are decision margins; Logistic Regression
scores are predicted-class probabilities; Method 03 scores are transformer softmax.
Scores are uncalibrated and not directly comparable. Transformer extraction uses
inference/evaluation mode and disables gradients through the existing implementations.

Both views always start from the same original 23-label prediction. reduced_12 loads
the versioned mapping from disk. If a prediction maps to an excluded label, it remains
a successful inference and displays **Outside reduced taxonomy — original prediction:
&lt;category&gt;**. This is a mapping statement, not an OOD detector or a trained Other
class. Scores still belong to the original label, not to a merged category. No scores
are renormalised or aggregated. No new caption has a true label for evaluation exclusion.

## Lifecycle, memory, cancellation

One isolated Python worker handles one candidate at a time, with batches processed
sequentially. When that process exits, its model memory is released by the OS; the
server never retains all encoders or claims that garbage collection guarantees release.
Large encoder loading checks for at least 2.8 GB available RAM. It does not lower
precision, shorten token limits, change weights or disable memory safeguards after
failure. Memory/device errors are returned per candidate and other candidates continue.

CPU is the default. Auto and explicit Apple MPS are available where the preserved
implementation supports them; unsupported devices fail clearly. No silent retry on
another device occurs. Preserve float32, 512-token policies and original feature recipes.

**Cancel between batches** creates a session cancellation marker. A current forward
pass/checkpoint load may finish before observing it. **Stop / restart worker** terminates
the current owned worker immediately and stops the request; already appended results
remain on disk. New requests create fresh workers. Ctrl+C stops the server; its shutdown
also requests worker termination. Only one request can be active in this server process.

Timing fields separate model loading, synchronised caption-to-prediction batch time,
scenario mapping and total request time. Batch timing includes tokenisation/features,
encoding and native prediction/scoring; it is repeated on its rows and must not be
summed across rows as independent latency. Cold loading and Python-worker startup
are not hidden inside a claimed warm inference rate. Worker metadata records runtime
versions and observed devices; session metadata includes registry/artifact references,
scenario definition hash/version, device request, batch size, timestamps and inputs.

## Verified local readiness, 14 November 2026

Smoke inputs were two ad hoc English and Hindi/Hinglish captions, not any Test records.
They are functionality checks, not accuracy evidence.

| Candidate | Registered | Locally resident artifacts | Load verified | Real inference | Actual device |
|---|---|---|---|---|---|
| Method 01 TF-IDF + LR | Yes | Yes | Yes | Both captions succeeded | CPU |
| Method 01 TF-IDF + SVM | Yes | Yes | Yes | Both captions succeeded | CPU |
| Method 02 frozen E5 + LR | Yes | Yes | No: RAM safeguard | Attempt blocked before model load | None |
| Method 03 balanced baseline | Yes | No: weights/tokenizer are cloud placeholders | No | Not run | None |
| Method 04 tuned adapted E5 + LR | Yes | Classifier present; adapted encoder missing locally | No | Not run | None |

Method 01 LR loaded in ~0.363 s; its two measured prediction batches took ~0.0114 s
and ~0.0022 s. SVM loaded in ~0.347 s; prediction batches took ~0.0088 s and ~0.0022 s.
These are single-caption CPU batches, exclude worker startup, and are not accuracy or
cross-hardware performance comparisons. They call the existing preserved Method 01
inference path directly. Fixture coverage additionally checks that sklearn `predict`
is respected when an argmax of probabilities would choose another label.

Method 02's small real attempt stopped because less than 2.8 GB RAM was available.
Close other memory-heavy applications yourself before explicitly retrying; the console
does not stop them or weaken safeguards. Method 03 files have zero resident allocation
and cloud-placeholder flags: the console refuses to open their model bytes. No weights
were downloaded. Method 04's bundle still points to a Colab-only adapted checkpoint.
Providing fully resident preserved artifacts is separate future work; this task does
not alter frozen bundles to mask the missing paths or substitute another encoder.

Private smoke evidence:
`experiments/category_classification/outputs/inspection_sessions/c019f6f9-9532-46bc-b85c-007f3a436ffb/`.
The readiness sidecar caches observed outcomes against the current registry hash;
resource availability can change and runtime readiness remains explicitly qualified.

## Reviews, persistence and privacy

Sessions live only under ignored
`experiments/category_classification/outputs/inspection_sessions/<session_uuid>/`:

- `inputs.json`: exact UTF-8 captions, original positions/IDs and caption hashes.
- `session.json`: metadata/status and recorded artifact/scenario identities.
- `candidate_*.jsonl`: append-only completed result records; interrupted final lines
  are ignored as incomplete rather than reported as successful predictions.
- `worker_*.json` / `.log`: lifecycle, timing and candidate-specific failures.
- `reviews/<review_uuid>.json`: separate optional review records.
- `cancel`: cancellation marker, when requested.

The UI offers preferred **original** category, ambiguity, insufficient information,
outside intended taxonomy, notes and optional reviewer. Reviews associate session/row,
caption hash, scenario hash/version, prediction reference and timestamp. They never
modify labels, model predictions, datasets or frozen experiment outputs. The UI states:
**Exploratory review only. Model predictions may influence reviewer judgement.**
No automatic learning or independently annotated ground-truth claim is made.

CSV exports prefix user text beginning with potentially executable spreadsheet markers
(`=`, `+`, `-`, `@`, including after leading whitespace) with an apostrophe. The JSON
exports preserve exact original UTF-8 content without this display escape. Browser
text is escaped and a same-origin content security policy disallows inline scripts.
There is no database upload or shared-server export. Keep caption sessions private.

## Files, tests and browser checks

Reusable code is in `backend/app/ml/inference/category_console/`:

| File | Responsibility |
|---|---|
| catalog.py | Registered candidates, scenario loading, artifact/residency/dependency checks |
| adapters.py | Existing model inference wrappers, actual device and native scores |
| worker.py | Isolated model lifecycle, sequential batches and partial results |
| service.py | One active job, cancellation, remapping and orchestration |
| storage.py | Private sessions, separate reviews, CSV validation/escaping |
| web.py | Standalone FastAPI routes and Pydantic request/response schemas |
| static/ | Local HTML/CSS/JavaScript UI, no build/CDN/backend database dependency |

Thin launcher: `scripts/run_category_inspection_console.py`.
Focused tests: `backend/tests/unit/test_category_console.py`.

```bash
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest \
  --confcutdir=backend/tests/unit backend/tests/unit/test_category_console.py \
  backend/tests/unit/test_category_frozen_comparison.py -q
ruff check backend/app/ml/inference/category_console \
  scripts/run_category_inspection_console.py backend/tests/unit/test_category_console.py
```

Executed: 39 tests passed; Ruff passed; JavaScript syntax and `git diff --check` passed.
Fixtures use adapter stubs and cover registry allowlisting, missing dependencies,
identity/order, blank rows, scenarios, preserved excluded predictions, native score
labels/predict ties, partial failure/cancellation, separated reviews, Unicode and safe
CSV/HTTP/HTML handling. Browser verification used isolated headless Chrome with real
Method 01 inference: single caption, remapping without another inference session,
CSV preview/repeated IDs/blank row, exports and saved separate review. Zero JavaScript
runtime exceptions were observed and screenshots were inspected.

This is a local research tool, not production approval. No training, tuning, refitting,
weight download, database access/modification or reserved Test evaluation occurred.

## Scenario catalogue update

Current console choices are **original_23** and **reduced_12**. Lifestyle stays
separate; Beauty/Fashion still merge. Definitions come from the same shared catalogue
as the frozen reports. Historical reduced_11 remains supported for stored sessions
and explicit API requests, but is not a default menu choice. Restart a running server
and refresh the page to load the new catalogue. This update does not run models.
The earlier real browser smoke documented above used the historical reduced_11 view;
new reduced_12 checks use saved predictions and adapter stubs, not new inference.
