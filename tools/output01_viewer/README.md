# BrandBridge Content Model Review — Outputs 01, 02 and 03

Private, read-only development tool. Stored Phase4 summaries are separate from its loaded-post charts. No production routes,
schema changes, model activation, training, DB writes, Test access or deployment.

Open **http://127.0.0.1:8765** while the server is running.

## Start

From the repository root, first ensure the existing dev container is running:

```sh
docker start bb-output01-phase3-dev-20261119-c39b
```

Do not recreate, reset or change its persistent volume.

An ignored, mode-0600 local configuration was prepared during implementation. It
contains only the explicit local dev URL and offline asset/runtime settings:

```sh
source .local/output_01/viewer_runtime.env
.local/output_01/runtime_phase1/venv/bin/python tools/output01_viewer/server.py
```

The second line is the single server command, after loading the environment. Stop with
Ctrl+C. The server accepts `--port` but always binds to **127.0.0.1**, never 0.0.0.0.

For manual setup instead of sourcing the local file, export these exact settings,
replacing only the local password placeholder with your local dev password:

```sh
export OUTPUT01_DEV_DATABASE_URL='postgresql+psycopg://bb_output01_dev:YOUR_LOCAL_DEV_PASSWORD@127.0.0.1:55440/bb_output01_phase3_dev'
export OUTPUT01_BUNDLE_DIR="$PWD/.local/output_01/runtime/AC/bundle"
export OUTPUT01_ENCODER_DIR="$PWD/.local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=4
export MKL_NUM_THREADS=4
export HF_HOME="$PWD/.local/output_01/viewer/hf_cache"
.local/output_01/runtime_phase1/venv/bin/python tools/output01_viewer/server.py
```

There is no `DATABASE_URL` fallback and no `.env` loading. Only the Phase3 dev DB on
55440 is accepted. The startup path verifies the existing 15 assets and loads the
unchanged Phase1 runtime once on CPU; missing/mismatched assets cause a fatal error.
Neither FastAPI nor uvicorn was installed in the isolated venv, so this uses the stdlib
HTTP server. No new dependencies were installed for the viewer. If rebuilding that
environment later, the optional dependency command is:

```sh
.local/output_01/runtime_phase1/venv/bin/python -m pip install -r backend/requirements-output01-shadow.txt
```

## Three modes

1. **Single caption:** type caption and optional comma-separated stored hashtags. Predict,
   or use Ctrl/Cmd+Enter. Predictions stay in memory.
2. **Creator batch:** paste 1–50 captions. Choose blank-line separation for multi-line
   captions, or one caption per non-empty line. Alternatively search the creator list
   and use its existing current-revision predictions.
3. **Unseen creator:** choose among **14 creators / 393 posts** with no source category
   anywhere in their posts in the allowed local copy. This is not held-out Test data
   and is not a claim that these creators were unseen during model development.

Source categories are the preserved `metrics_json.content_category` and
`metrics_json.content_categories` fields. Both are checked; blanks/null/empty arrays
are absent. Non-empty Unclear/Other values are still assigned categories. Malformed
non-empty category metadata is treated conservatively as assigned. YouTube
`metrics_json.category_id` is the provider's video category (confirmed from the
existing YouTube adapter), so it does not count as a BrandBridge annotation.

The whole-creator category check uses all its posts present in this allowed local copy,
not claims about excluded source posts that the tool never reads. The Phase3 allowlist
and excluded creator/post/role metadata are re-read before listing or loading a creator;
a denied creator is refused before fetching any caption text. A current prediction
matches `source_input_revision_v1` for the current caption and stored hashtags. Missing
current revisions are shown as pending; the viewer does not backfill them.

Category percentages use **completed posts only**. Gated/failed/pending counts are
separate. Scores are uncalibrated, not accuracy or calibrated confidence. Labels/names
come from the verified taxonomy v1.0 catalog, including full subcategory paths.
Stored inference timings were not persisted in Phase3, so those timings are explicitly
unavailable; live typed/pasted results retain the Phase1 timing values.

## Reports and endpoints

The export button writes self-contained, escaped static HTML only to:

`.local/output_01/viewer_reports/<creator-or-batch>_<UTC timestamp>.html`

Reports contain private captions. Do not commit or share them unintentionally. An
in-memory view token selects server-held results; clients cannot supply HTML, output
paths or model outputs to the export endpoint. The last ten views are retained; reload
an expired view before exporting. Files open offline without JS, CDNs or network calls.

- `POST /api/predict`: `{"captions":[{"caption":"Your caption"}]}`; max 50 rows.
  `rows[].prediction` is the Phase1 typed output; additional summary metadata is separate.
- `GET /api/creators?mode=all|uncategorised&q=...&limit=5000`.
- `GET /api/creator/<uuid>`; add `?mode=uncategorised` for the stricter mode.
- `POST /api/export`: `{"view_id":"<view token>"}`.
- `GET /api/meta`: model identity, taxonomy and suppressed-tag display names.

These are standalone tool endpoints, not application/API routes. No CORS access is
granted. Host/Origin checks require loopback/same-origin requests. No credentials,
captions or search text are logged. Every DB connection opens a repeatable-read
**READ ONLY** transaction, asserts `SHOW transaction_read_only = on`, then rolls back.
No persistence, human-label, queue, registry, activation or aggregate services are used.

## Files

- `server.py`: loopback-only stdlib HTTP server and request/error boundary.
- `repository.py`: explicit local URL guard, read-only SQL and source/category exclusions.
- `viewer.py`: existing runtime adapter, name mapping, summaries and safe private export.
- `static/index.html`: three-tab page with inline CSS/JS, bars, sorting and filtering.
- `backend/tests/unit/test_output01_viewer.py`: fixture tests for endpoints, summaries,
  exclusions, no fallback, read-only connections and export confinement.

## Verification

```sh
PYTHONPATH=backend:. OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  /opt/anaconda3/envs/brandbridge/bin/python -m pytest \
  backend/tests/unit/test_output01_viewer.py -q
/opt/anaconda3/envs/brandbridge/bin/ruff check \
  tools/output01_viewer backend/tests/unit/test_output01_viewer.py
```

The real local smoke report is `.local/output_01/viewer/smoke_report.json` (no captions).
It records a typed example, emoji gate, invalid input, truncation, an ordinary creator,
an uncategorised creator, an opened HTML export, and before/after counts of eight DB
tables. All counts were unchanged. A Chrome headless rendering check and JavaScriptCore
syntax check also passed; screenshot/logs are private under `.local/output_01/viewer/`.
The Chrome check used a temporary isolated profile and a proxy blocking non-local web
access; no personal browser profile was read. No claim of exhaustive browser testing.

## Output03 language view

The viewer can also run the selected Output03 model in memory for single captions,
pasted batches and the current captions of allowed local creators. This does not
load saved training rows, Test data or labels, and does not backfill a database.
Language runs in its own CPU Python process so the frozen A+C environment stays
unchanged. No new dependencies are installed into that environment.

Before starting the viewer, also set:

```sh
export OUTPUT03_PYTHON='/opt/anaconda3/envs/brandbridge/bin/python'
export OUTPUT03_BUNDLE_DIR="$PWD/.local/output_03/releases/output03_v1/bundle"
```

The prepared private `viewer_runtime.env` includes these values. Restart an older
viewer process after updating code/configuration, then reload the page.

Language cards include predicted group, script, RULE/MODEL source, uncalibrated
score (unavailable for rules), ISO compatibility mappings and review flags. Full
language evidence is expandable. HTML exports include language results too.
Provisional script-derived ISO codes are not verified campaign eligibility.
Output03 scores and A+C scores belong to different models. A language failure
is shown as failed/unavailable and does not erase the A+C result. Neither configured
Output03 path falls back to a different model or database.

Creator batch opens directly with the local creator selector. The page requests all
eligible creators (up to 5,000 metadata rows), retaining search and source exclusions.
The 50-caption limit applies only to pasted prediction batches.


## Combined model review

The page groups the selected A+C content model (Output01), frozen rules + full LR
commercial model (Output02), and approved language/script v1 (Output03). Single
caption mode uses three labelled sections. Creator/batch mode keeps grouped
columns, independent commercial/language summaries and per-component statuses.
Exports include commercial fields as well as language and script. Category
percentages continue to use completed Output01 posts only.

Configure Output02 explicitly in the private viewer environment:

```bash
export OUTPUT02_PYTHON="$PWD/.local/output_02/runtime_v1/bin/python"
export OUTPUT02_SELECTION_DIR="$PWD/.local/output_02/runs/output02_20261120T052014625384Z_f8b957a0"
```

The adapter verifies the historical validation-selected LR/full bundle identity.
Its selection was largely against AI-derived references; the label-filtered audit
has only four confirmed Validation rows. No new selection or accuracy guarantee
is implied by displaying its predictions. Thresholds remain frozen.

Commercial inference runs in its pinned CPU subprocess, with no encoder/DB in the
worker. Creator views reuse only stored current-input-revision E5 vectors read
from the same guarded Phase3 DB; missing vectors stay pending unless a rule
decides. For typed captions, a viewer-local encoder tap captures the original
Output01 encoder call and shares the vector, avoiding a second encoding pass.
This does not change encoder weights, preprocessing or Output01 production code.
Private vectors are removed before returning HTTP results or caching views.
Rules can decide on gated captions such as #ad without a vector. A component
failure never erases another component's result or invents a classification.

Commercial bands are routing bands, not calibrated probabilities or proof of
payment. Rule results have empty probabilities. All inference is in memory;
no predictions, queues, aggregates, model registries or source rows are written.
No Test/external/frozen-source reads, fitting, threshold tuning or production API
integration is added. The all-creator picker retains its5000 limit.

Verification:20 focused viewer tests passed, Ruff passed, inline JavaScript syntax
passed. A live loopback check used three synthetic captions and130 allowed creator
posts; commercial results completed for all130, with unchanged before/after DB
counts. This is inference/consistency verification, not accuracy measurement.

## Viewer-only language and commercial mixes

Creator and pasted-batch views show language mix and commercial mix as count and
percentage bars for all loaded posts, before category filtering. Each output uses
its own completed-result denominator; missing, gated, failed and unavailable
components are counted separately. Rule-Unclear language results returned as
completed by the existing viewer adapter remain visible as Unclear. These are
sample summaries, not saved creator aggregates or claims about unobserved posts.
HTML exports include the same distributions and denominator notes. The viewer does not write the separate Phase4 database summaries; see docs/ml/content_understanding/phase4.md.
