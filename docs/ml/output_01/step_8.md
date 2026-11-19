# Output01 Step 8: portable inference and future service adapter

Implemented `load_bundle` / `predict_batch` for the selected frozen E5 + LR/MLP
bundle, without a database, source-data lookup, fitting or threshold changes.
Implementation checks use synthetic fixtures only. Actual packaging of the saved
Drive MLP, encoder staging and new-data inference remain explicit user-run actions.

## Files and integration boundary

Portable code remains under
`experiments/output_01/portable/brandbridge_output01/`:

| File | Responsibility |
|---|---|
| `inference_schema.py` | Strict Pydantic inputs/Output01 rows; typed Parquet and lossless JSON-cell CSV |
| `inference_bundle.py` | Frozen asset packaging, checksums/code/environment validation, explicit encoder staging |
| `inference_runtime.py` | Exact preprocessing, rule gate, lazy frozen models, ordered batch results and explicit failures |
| `inference_cli.py` | Separate package/stage/predict commands with explicit destinations and execution flag |

`scripts/predict_output_01.py` is the thin repository entry point.
`experiments/output_01/step8/release.py` builds the offline notebook/code starter.
`backend/tests/unit/test_output01_step8.py` contains fixture checks.

The optional `backend/app/ml/inference/output01.py` adapter lazily imports the
portable package from an explicitly configured worker environment. The injected
`backend/app/services/output01_inference.py` service delegates to that adapter;
it owns no SQL, transactions, environment lookup or downloading. Importing these
backend adapters requires neither Torch nor the portable package nor a database.
Canonical portable Pydantic rows provide the typed interface. No production API,
route, migration, marketplace write, existing creator analysis change or deployment
is implemented. Future persistence/approval/eligibility integration remains a
separate design decision under the existing routes → services → repositories rules.

## Exact portable assets

`package-inference` verifies the complete selected bundle, its historical selection
identity, final weights/threshold hashes, original 12 head modules, controlled label
maps and matching frozen Train/validation asset package. It verifies preprocessing
source against the original data code ZIP and encoder source against the selected
Validation cache identity. No Test input/report is needed to package a winner.

The new sealed bundle contains:

- Final `mlp_bundle.pt` or `lr_bundle.joblib`, exact thresholds and taxonomy.
- Exact preprocessing JSON, label availability contract and canonical label maps.
- Original selection and training configuration; new `bundle.json` descriptor.
- Pinned encoder/tokenizer revision, per-file hashes/sizes and frozen float32,
  attention-mask mean/L2/384-dimension/max128 settings as **path references**.
- Allowlisted `runtime_code.zip`, strict runtime requirements and input/output
  JSON schemas, plus a manifest with file hashes/sizes and version identities.

Weights/thresholds are copied unchanged. Existing model runs, caches, selection
roles, historical experiments and source snapshots are read-only. Encoder weights
are not silently added to the sealed bundle. `stage-encoder` is a separate command
with an explicit existing pinned source directory or explicit `--allow-download`.
It validates the exact encoder files, copies them to a separate checked directory
and never writes into a frozen source bundle. There is no inference-time download
or fallback to another model/path/revision.

`load_bundle` verifies manifest, runtime source hashes, exact environment versions,
label maps, selected weights/thresholds and explicit encoder files before returning
a runtime. Encoder/head initialization is lazy. Local-only Transformers loading
disallows remote code and uses safetensors; no database or social API is imported.
Trusted own checksummed joblib artefacts retain their original canonical module
paths; unrelated pickle files must not be substituted as models.

## Input and Output01 semantics

Required input fields are `post_id`, `creator_id`, `caption` (string or null).
Optional `stored_hashtags` is a list of strings; `hashtags` is an explicit alias
and conflicting aliases are rejected. Optional `split` defaults to `unlabelled`.
Input records are explicit: no old category source, Test file or database fallback
exists. Unknown extra fields, including `original_style`, are rejected rather than
used to reconstruct the new editorial-format labels.

Optional true labels use `true_category`, `true_subcategory`, `true_subject_tags`,
`true_editorial_format`, `true_intent`, with `true_label_known` and optional
`true_label_masks` dictionaries keyed by the five heads. Nonempty labels establish
known input annotations unless explicitly contradicted. An empty list without
known evidence stays null/unknown. Reviewed-empty multilabel input requires `[]`
and a true known flag; its full-width observation mask is preserved/derived within
true-parent ownership. With no true parent, tag negatives cover cross-cutting
scope only; home-tag assertions require their true parent. Known single-label
absence has no class target and an all-false mask. Unknown fields have null masks.
These are annotation availability claims, never invented human verification.

Output contains every appendix field under the corrected `editorial_format`
name, plus IDs/status/mask/truncation/provenance-of-execution fields:

- Category, intent and format names come from the exact taxonomy; additional IDs
  support joins. Subcategory is the full `Category > Subcategory` string plus ID.
  `subject_tags` always returns tag IDs. Probability maps contain returned labels.
- `category_top3` uses the frozen full-class probabilities; predicted parent
  constrains children/home tags, and format selection retains the max2/tie rules.
- `head_execution_status` is distinct from true-label `annotation_status`.
  True-label unknown is null; assessed empty is `[]` with known/element masks.
- A rule-gated row is `label_source=RULE`, category `Unclear`, null confidences,
  no head execution, and explicit gate reason. Empty rule lists are not fabricated
  true-label annotations or perfect-confidence model predictions.
- A low category probability (<0.50) sets an **uncalibrated** review flag. It does
  not create another Unclear gate or suppress the learned category.
- Invalid identity/text/hashtag/annotation inputs become `invalid_input` rows.
  Duplicate IDs are explicitly invalid, not silently deduplicated. Encoder/head
  failures become `failed` rows with safe error codes and no category, Other or
  Unclear substitution. A supported model unable to emit an individual child
  yields `partial` with a per-head unavailable status.
- `model_text` is exact pre-tokenisation input, not a claim that the encoder read
  it without truncation. Token count, tokens used (max128), truncation and whether
  encoding was attempted/executed are explicit. Gates have null token/truncation
  results. There is no hidden batch reduction, precision change or CPU fallback.
- Every row records model/run/prediction-run, schema, runtime, taxonomy,
  preprocessing and embedding versions. Input order is preserved, including
  failed rows; prediction-run IDs are unique by default.

## Typed exports

`write_outputs(rows, new_directory)` writes `output01.parquet`, `output01.csv`
and a sealed manifest; an existing output directory is never overwritten. These
private outputs include model text, so keep them out of Git/public reports.
Parquet retains native lists, maps, booleans and nulls. Its reader validates logical
types and schema-version metadata while allowing Parquet's map-entry name
normalization. Unicode, zero rows, null lists and assessed-empty lists round-trip.

**Every CSV cell is a JSON value**, including strings, booleans and null. This
preserves literal `"null"` versus null, empty string versus empty list and formula
prefix strings. Use `read_outputs(..., "csv")` or `json.loads` per cell; ordinary
truthiness/pipe splitting is incorrect. The JSON schemas document the same fields.

## Commands and explicit configuration

Prepare code/notebook only, with no model/source-data reads:

```sh
export BRANDBRIDGE_OUTPUT01_INFERENCE_RELEASE_ROOT="$PWD/.local/output_01/step8"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-inference
/opt/anaconda3/envs/brandbridge/bin/python scripts/predict_output_01.py --help
```

On a worker with the portable package on `PYTHONPATH`:

```sh
python -m brandbridge_output01.inference_cli package-inference \
  --selected-bundle /explicit/frozen_selected_bundle \
  --training-package /explicit/frozen_training_upload \
  --output-root /explicit/private/inference/bundles

python -m brandbridge_output01.inference_cli stage-encoder \
  --bundle /explicit/portable_bundle \
  --source-root /explicit/existing_pinned_encoder_snapshot \
  --output-root /explicit/private/inference/encoder_assets

python -m brandbridge_output01.inference_cli predict-batch \
  --bundle /explicit/portable_bundle \
  --encoder-root /explicit/staged_encoder \
  --input-jsonl /explicit/exploratory_records.jsonl \
  --output-root /explicit/private/inference/predictions \
  --device cpu --batch-size 64 --execute-inference
```

For an explicitly requested public pinned model download, omit `--source-root`
and add `--allow-download` to **stage-encoder only**. `predict-batch` cannot download.
The repository equivalent is `scripts/predict_output_01.py`. There is no production
`.env` lookup. The selected bundle originally lives on the user's Drive; it has
not been copied to a local path or inferred by recency during implementation.

Python interface:

```python
from brandbridge_output01.inference_runtime import load_bundle, predict_batch
from brandbridge_output01.inference_schema import write_outputs

bundle = load_bundle("/explicit/portable_bundle",
                     encoder_root="/explicit/staged_encoder", device="cpu")
rows = predict_batch(bundle, [
    {"post_id": "example_1", "creator_id": "example_creator",
     "caption": "A synthetic cooking tutorial", "stored_hashtags": ["recipe"]}
])
write_outputs(rows, "/explicit/private/new_prediction_directory")
```

## Exploratory notebook

The new `BrandBridge_Output01_Batch_Inference.ipynb` reuses earlier mount/hash,
local staging and immutable-output patterns, with the new taxonomy exclusively.
Its config names the user's exact reported selected MLP path and original
Train/validation asset folder, including the extra `training_upload` directory.

Upload the starter under its new `code/<version>/` directory. In a dedicated
Python3.11/3.12 Colab worker, install pins, restart, rerun mount/config/hash cells,
skip installation and run setup. Unused vision/fastai/timm/diffusers/gradio tools
are removed only by that explicit dedicated-runtime install cell to avoid the
dependency conflicts encountered in earlier stages.

`PACKAGE_BUNDLE`, `STAGE_ENCODER`, `ALLOW_MODEL_DOWNLOAD` and `RUN_INFERENCE` all
default false. They are separate actions. `INPUT_JSONL` is empty until configured
by the user. Created bundle/encoder paths are saved in a local version-bound state
file so rerunning configuration does not erase them; no newest-file discovery
occurs. A full runtime replacement requires explicit path configuration again.
All outputs go to a new `<project>/inference/` area, preserving earlier artefacts.

## Verification and execution boundary

Fixture tests cover Unicode/exact preprocessing, masks/parent conflicts, null vs
reviewed-empty labels, rule/low-confidence/failure separation, truncation,
LR constants and MLP state-dict load equivalence, typed exports and no-DB adapter
imports. Fixture encoder vectors are synthetic, not a claim of running pinned E5.
No real selected cloud model was packaged, encoder downloaded/staged, real new
captions predicted, Test rescored, app DB connected or deployment performed here.

The [final stage handoff](final_handoff_2026-11-19.md) separates all locally verified
implementation results from user-reported Colab runs and pending execution.

### Final local release — 19 November 2026 (Asia/Kolkata)

**Current release after taxonomy serialization fix:**
`.local/output_01/step8/inference_release_20261119T034526700131Z/`, version
`output01_inference_code_v1_7b5e80ae7ce4`. Starter SHA256:
`4e0a9148bed4e2d9b06444373e7514ab51b552208d87fdb5863fad4a29504926`.
Upload to `<project>/code/output01_inference_code_v1_7b5e80ae7ce4/`.
The prior release below is historical. Dependency pins are unchanged; restart the
kernel and run the new mount/config/setup cells, skipping installation.

Step 6 writes taxonomy JSON with `atomic_json`, changing formatting from the
original training asset. The first packaging check incorrectly compared those
two file hashes as if serialization had not changed. The corrected packager
checks each file's own sealed manifest and compares the **full canonical JSON
content** (including definitions and label order). It records both file hashes and
the canonical content hash separately. True content changes still fail.
**171 Output01 tests passed, including 22 Step 8 tests; Ruff passed.** See the
[fix audit](step_8_taxonomy_fix_audit_2026-11-19.json). Frozen model/data assets were
not edited; actual cloud packaging retry remains user-run.

Release directory:
`.local/output_01/step8/inference_release_20261118T191056004355Z/` (UTC timestamp).
Code version: **`output01_inference_code_v1_54b551f791ee`**.
Upload extracted starter contents into:
`<project>/code/output01_inference_code_v1_54b551f791ee/`.

`inference_starter.zip`: **47,563 bytes**, SHA256:
`b5f7e2a01c25ba520b607764f26bd5b185e4e92a9159f348571eeaabca349574`.
Release manifest SHA256:
`0774def00fea288ef271f9e485a6f0e41d3037e8bc38cf13733981a5ca306970`.
The parent `LATEST.json` names this release; prior implementation-check releases
remain historical. The matching working notebook is under
`notebooks/model_experiments/BrandBridge_Output01_Batch_Inference.ipynb`.

**168 Output01 tests passed, including 19 Step 8 checks; scoped Ruff passed.**
All 24 previous Step 7 source hashes remain unchanged. ZIP/module checksums,
allowlists, static notebook cells and isolated imports without database/model
libraries passed. The [caption-free audit](step_8_audit_2026-11-19.json) records
these checks and explicitly pending real-data/GPU execution. No unrelated test
suite failures were encountered or repaired in this scoped implementation.
