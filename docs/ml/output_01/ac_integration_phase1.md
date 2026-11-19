# A+C runtime integration — Phase1 only

Current execution update: all15local assets now verify, and the approved50-caption CPU dry run completed50/50 with reload determinism. Reports are in `.local/output_01/runtime_phase1/dry_run_001/`. Use `.local/output_01/runtime_phase1/venv/bin/python` for the isolated pinned environment; existing project environment is unchanged. Independent Colab parity remains unavailable. See `.local/output_01/runtime_phase1/PHASE1_REPORT.md` for measured timings, memory, cache provenance and warnings. Earlier references below to missing assets describe initial implementation, not current staging status.

Implementation adds an optional offline runtime behind the existing injected service. It does not add routes, background jobs, SQL, ORM models, migrations, training, deployment or Test scoring. Historical loaders, data and bundles remain intact. The production database is not required. CPU is default; CUDA requires explicit configuration and availability, with no fallback.

## Source identity and local staging

Selected release `output01_aligned_v13_a92c9d58ccea`, workflow `aligned_eaca8ad3c39d40f79733`, bundle `per_head_296798695764e72e7db7382c` (AC).

Drive bundle: `/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1/aligned_selection/output01_aligned_v13_a92c9d58ccea/aligned_eaca8ad3c39d40f79733/selections/AC/per_head_296798695764e72e7db7382c/bundle`.

Drive encoder: `/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1/inference/encoder_assets/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98`.

Suggested local destinations, relative to repository root:

- `.local/output_01/runtime/AC/bundle/`
- `.local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98/`

The complete exact fifteen-file transfer list, with source/destination/expectedSHA256/size/status, is `.local/output_01/runtime_phase1/asset_audit/asset_transfer_list.csv`. Its generator uses the reviewed selection lock committed with the runtime, so it does not require private local manifests or network access. The two top manifest hashes are:

- Bundle: `a9776878734bbe4c5ce6ad93dedb904b3a5fdce782b46b1418afad097a5ffe87`
- Encoder: `a711c57d798f8a94b063e908a57096ef77568354247990cb21b356aae0664ab2`

Copy whole directories including manifests and the encoder reference, preserving names, without adding unlisted files. The runtime rejects missing, extra or mismatched files and unsafe manifest paths; it never downloads models. It checks all files before tensor loading, then model shape/epoch/head mapping, taxonomy ownership, thresholds and all47 suppressed IDs. Four checkpoints are loaded once:zero-based5,9,15,18. Display epochs category19/subcategory6/tags16/format10/intent6. Every head uses its matching trunk. Model version includes release/workflow/bundleID plus full manifest hash.

The small selection lock contains only expected metadata/hashes and label IDs, not real weights or credentials. Source manifests read from connected Drive are retained under `.local/output_01/runtime_phase1/source_metadata/`. Real local assets were missing at implementation; file verification and real execution remain PENDING until transferred. Metadata matches are not a claim that absent weight files were verified.

## Runtime and service

`backend/app/schemas/output01_ac.py`: Pydantic v2 input/output only; no ORM imports. Input has optional content_item_id, caption(string|null), platform(instagram/youtube, case-normalized) and optional stored_hashtags. Null/empty captions follow the exact frozen gate; invalid non-string input produces an individual failed row. Output preserves input index and usable content ID for every row, including failure. Scores are explicitly uncalibrated model scores, not correctness probabilities.

`backend/app/ml/inference/output01_ac_assets.py`: stdlib-only integrity verifier and typed `Output01InitializationError(code, message)`.

`backend/app/ml/inference/output01_ac_runtime.py`: verifies assets, reuses the frozen preprocessing/gate/FrozenE5 and v13 MLP/hierarchy code. Exact reused helpers are source-hash checked. No training method or database code is called. ML imports occur only when explicitly loading the optional runtime. Repository root must be importable (run CLI from root or include it in PYTHONPATH); this reuses the existing frozen code rather than silently copying it into application routes.

Encoding remains128tokens, attention-mask mean/L2,384float32, with exactly the preprocessing template's query prefix. Only nongated rows are encoded. Each caption is encoded once in a successful batch, then each unique matching trunk runs once. Recoverable batch inference errors retry individual rows to isolate failure; such retries can re-encode successful inputs. No fake zero embeddings represent gate rows. Predicted category constrains child outputs; styles cap2 with ID tie handling; suppression is immutable catalog unavailability, never inferred true-negative labels. The unavailable_tags list is bundle capability metadata echoed on all rows, not an annotation assertion about each caption.

Initialization failure prevents prediction. Invalid row/encoder/head failures are per-row `failed` with error_code, never Other/Unclear. Gated rows are rule Unclear with null score, gate_reason and all heads not_executed. Low-score flags are informational, never a second gate. Completed rows include version IDs, token count/truncation, typed scores and timing. timing_ms amortizes successful batch compute plus row preprocessing; whole-batch wall timing is reported separately in the dry-run tool. Sensitive input captions are not included in output schemas/log summaries.

Existing `Output01Adapter.load(...)` retains the historical loader. New `load_ac(...)` uses the selected matching-trunk runtime. `load_ac_from_env()` requires both OUTPUT01_BUNDLE_DIR and OUTPUT01_ENCODER_DIR, with CPU defaults. No global model is loaded at import. `Output01InferenceService` remains an injected, generic typed prediction wrapper without SQL or commits. Schema editorial_format never overwrites platform content_formats, original_style or source labels. Language and commercial intent are not outputs.

Example, from repository-root Python environment (import paths use `backend.app`; backend deployment can use `app` with repo root in PYTHONPATH):

```python
from pathlib import Path
from backend.app.ml.inference.output01 import Output01Adapter
from backend.app.services.output01_inference import Output01InferenceService

predictor = Output01Adapter.load_ac(
    Path('.local/output_01/runtime/AC/bundle'),
    Path('.local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98'),
    device='cpu', batch_size=64,
)
service = Output01InferenceService(predictor)
rows = service.predict_batch([
    {'content_item_id': 'demo', 'caption': 'आज योग सीखें',
     'platform': 'instagram', 'stored_hashtags': ['yoga']},
])
```

The example is illustrative, not a claim it ran on real assets. Optional pinned ML dependencies are in `backend/requirements-output01-ac.txt`; install only into the chosen ML environment. Base API import/startup does not require those extras. The runtime does not silently install packages or download weights.

## Verification and dry run

From repository root:

```sh
/opt/anaconda3/envs/brandbridge/bin/python scripts/output01_ac_runtime.py verify-assets --bundle .local/output_01/runtime/AC/bundle --encoder .local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98 --output .local/output_01/runtime_phase1/asset_audit
```

After all files verify, run the approved sample only:

```sh
/opt/anaconda3/envs/brandbridge/bin/python scripts/output01_ac_runtime.py dry-run --bundle .local/output_01/runtime/AC/bundle --encoder .local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98 --output .local/output_01/runtime_phase1/dry_run_001
```

The tool validates the original50-row selection package before reading captions, joins JSONL identities/platform metadata, and checks CSV formula-escaping without changing the canonical JSONL caption. Recorded audit excludes all95877 study rows and original protected/Test creators;25synthetic Instagram and25public-observable YouTube captions from36creators. They overlap development creators, so are functional examples, not independent accuracy evaluation. It does not fetch external unseen data or read the internal-Test package. Existing old predictions are historical single-checkpoint predictions, not A+C references.

The dry run saves typed predictions without input captions, edge statuses, explicit save/reload determinism, CPU wall timings for input batches1/32/256 and process peakRSS. Batch256 repeats50unique captions and declares this. Encoder chunks stay64; timing is a single wall-clock observation, not production latency. Process high-water memory includes reload checks and is not isolated per-batch memory. Preprocessing code is reused exactly; token-ID, embedding and prediction comparisons against genuine Colab references remain UNAVAILABLE unless such references are supplied. Save/reload determinism does not establish Colab parity. No metrics are calculated against invented labels.

Current reports under `.local/output_01/runtime_phase1/`: asset_audit/, sample_provenance.json, source_parity.json, implementation_status.json. No actual inference results or CPU timings are claimed before assets are staged.

## Tests and Phase2 boundary

Unit tests use tiny fixture weights and fake encoders, not real model binaries in Git. Coverage includes selected mapping, schema states, gates, stored hashtags, truncation, constraints/suppression/cap, failed-row identity, source preservation, typed initialization failures, environment configuration and CPU-only reload. A guarded subprocess starts the actual FastAPI app and checks /health while blocking ML imports; it uses an in-memory test configuration and disables .env loading. This simulates missing ML extras without altering the user's environment.

Commands:

```sh
/opt/anaconda3/envs/brandbridge/bin/python -m pytest backend/tests/unit/test_output01_*.py -q
/opt/anaconda3/envs/brandbridge/bin/ruff check backend/app/ml/inference/output01.py backend/app/ml/inference/output01_ac_assets.py backend/app/ml/inference/output01_ac_runtime.py backend/app/services/output01_inference.py backend/app/schemas/output01_ac.py backend/tests/unit/test_output01_ac_runtime.py scripts/output01_ac_runtime.py
```

Phase2 remains unstarted. Before it, resolve persistence/version history, which outputs may drive matching, explicit unavailable-tag representation, creator aggregate structure and review policy for weak formats. A schema decision would follow normal migration rules; this phase introduces none. Asset staging and a successful real dry run are still needed before describing the runtime as operational on the actual selected model. No production deployment or full backend-suite success is implied.
