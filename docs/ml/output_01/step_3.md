# Output 01 Step 3: typed Parquet and manual upload package

This stage reads the explicit, hash-bound **Step 2 frozen file snapshot**, never
the database. No Drive write, Colab job, model download, embedding, fitting or
Test scoring occurs. The proposed Drive destination has not been created or
verified. Existing `BrandBridge_category_classification_freeze_01` artifacts remain
untouched.

Run from the repository root:

```sh
export BRANDBRIDGE_OUTPUT01_EXPORT_ROOT="$PWD/.local/output_01/step3"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py export-package
```

The single entry configuration, `experiments/output_01/configs/prompt_0.yaml`,
binds the snapshot path and exact manifest SHA256. Each export creates a unique
local directory. Missing or corrupt inputs fail without DB fallback.

## Canonical fields and availability

The central Arrow schema and legacy adapter live in
`experiments/output_01/portable/brandbridge_output01/schema.py`.
The earlier accepted rename remains in force: canonical **`editorial_format`** /
`editorial_format_known` correspond to the prompt's legacy **`content_style`** /
`content_style_known`. The portable reader accepts those legacy names, pipe-wrapped
labels and `; `-separated format strings without redefining the target. It never
re-derives targets from `original_style`. `category_v1` / `subcategory_v1` mean
**taxonomy v1.0**, not labels from Docker image v1.

Parquet retains typed IDs, caption (nullable Unicode string), merged hashtag
lists, split, current taxonomy labels, language and assessment flags, per-head
observation state, train/eval/proxy/human eligibility, elementwise masks, reasons,
compact provenance/review JSON strings, body/model input, gate fields, five
commercial/reach counts, source-record/input hashes and preprocessing/split
versions. The schema's types and metadata round-trip through Parquet.

- A null multilabel list means **unknown**; `[]` means assessed known-empty.
- Known flags describe observation; eligibility also checks partition, parent,
  exclusions and gate. Train loss must use both head eligibility and element masks.
- Empty single-label fields skip CE; no artificial None class is introduced.
- `finalized` means owner-confirmed effective assessment (imported or the bound
  10,000 AI-finalized run), not proof of human review. `workbook_finalized` and
  `ai_finalized` remain separate.
- `has_topics` is the canonical parsed nonempty historical-topic evidence used
  by Step 2. Original workbook cells and all raw label/hashtag values remain in
  the frozen local audit; they are not copied wholesale into the upload.
- The owner regards the workbook import as authoritative. Conflicting labels
  remain unchanged and excluded pending a later review; no relabelling was done.

## Local package boundaries

Only **`training_upload/` or its exact alternative `training_upload.zip`** is
intended for training transfer. It contains:

- `train.parquet`, `validation.parquet`;
- taxonomy and preprocessing JSON, portable `training.yaml`;
- train/validation-only membership CSV and label-availability contract;
- allowlisted `code_bundle.zip` and code hash/Git provenance;
- exact data-interface dependency pins, one thin verification notebook;
- checksummed manifest and manual transfer instructions.

Global exclusions are **not** uploaded. They remain in
`local_quarantine/quarantine.parquet`, with original memberships/reasons. Internal
Test is `protected_internal_test/internal_test.parquet`, with its own independent
manifest. Both directories have mode 0700 and their files 0600. Do not upload the
entire export root: it includes protected Test and quarantine data. External unseen
data is neither exported nor accessed.

The self-contained bundle imports as `brandbridge_output01` after extraction,
without this repository or application imports. Its current code implements typed
reading, checksum validation, legacy normalization and byte-identical inference
preprocessing. **Models/training/embedding code is not implemented at this stage.**
There are no custom sklearn classes in this experiment yet; metadata explicitly
records an empty list. Later model stages must extend the allowlist and pins and
verify actual estimator import paths before transfer. The provided data pins are
not a claimed complete future GPU/model environment. The portable YAML refuses
model execution/download and leaves the encoder revision unpinned for its later
explicit preparation stage.

## Manual upload checklist and mounted root

`upload_checklist.csv` records **local source → suggested destination → byte size →
SHA256 → required/optional** for each permitted file and the optional ZIP transfer.
The ZIP is an alternative to uploading its individual contents, not an additional
required dataset copy.

Proposed new hierarchy (not verified to exist):

```text
BrandBridge_Output01_FrozenE5_v1/
  code/<bundle_version>/
  datasets/<snapshot_version>/train_validation/
  caches/<cache_id>/
  runs/<run_id>/
  reports/
  final_evaluation/           # explicit later use only
```

Choose the actual mounted root yourself for the account/shared Drive you intend
to use. A path such as `/content/drive/MyDrive` is only an example; it is not
assumed or mounted by this code. Use the actual visible mounted path, then append
the new project hierarchy. No local destination setting triggers an upload.

1. Transfer only `training_upload.zip` (or the listed individual training files).
   Verify its SHA256 against the local checklist before extraction.
2. Extract into `datasets/<snapshot_version>/train_validation/`.
3. Extract its `code_bundle.zip` separately into `code/<bundle_version>/`, so that
   directory contains `brandbridge_output01/`. Keep the original archive unchanged.
4. Set `BRANDBRIDGE_PACKAGE_ROOT` to the dataset package and
   `BRANDBRIDGE_CODE_ROOT` to the directory containing the Python package. Both
   must be explicit existing paths. Do not add extracted code or caches inside
   the checksummed dataset directory.
5. Explicitly install the supplied data-interface dependency pins. Copy the thin
   notebook to a separate working directory before execution so notebook saves/
   checkpoints do not modify the original checksummed package. Verification checks
   exact file membership and every hash before reading train/validation.
6. Log only aggregate counts/support; do not print validation IDs or captions in
   training logs. Internal Test and final evaluation remain separate later work.

## Validation

Fixture tests cover Unicode/null/list round trips, known-empty vs unknown,
strict booleans, legacy aliases, mask widths, held-out training exclusion,
allowlist/secret-config rejection, source immutability, checksum failure and
isolated bundle imports. The full run additionally checks every row's Parquet
value hash, schema/counts, creator/component isolation and package manifests.
The training archive contains only the shared allowlist and never packages the
local export root, DB settings, credentials, application files or Test rows.

## Verified export — 18 November 2026

Authoritative local export:
`.local/output_01/step3/export_20261118T133211499071Z/`.
The [caption-free audit](step_3_audit_2026-11-18.json) binds this directory, its
manifest, original frozen snapshot hash, dependency pins and code provenance.
The parent `LATEST.json` points explicitly to this verified export. An earlier
implementation-check export remains historical and is not the transfer target.

| Frozen membership | Original rows | Exported usable rows | Retained in local quarantine |
|---|---:|---:|---:|
| Train | 77,524 | 75,346 | 2,178 |
| Validation | 9,184 | 9,150 | 34 |
| Internal Test | 9,169 | 9,103 | 66 |
| Total | 95,877 | 93,599 | 2,278 |

No rows were deleted or reassigned. The train upload contains **84,496** rows
(Train + Validation only). `training_upload.zip` is **115,228,496 bytes**
(about 109.9 MiB), SHA256:
`14f76a3fdcea1437411747b0e00eb3c2a807f40c73433b3d93c756f365dadc9c`.
Exact individual file sizes/destinations/checksums are in `upload_checklist.csv`.

All frozen-source artifacts remain unchanged. All export hashes, ZIP entries,
Parquet row values/types and train/validation membership passed independent
verification. The four exported row sets are disjoint and account for all 95,877
source posts; there are no Test/quarantine rows in the training package and no
creator/component leakage. The allowlisted code imports in an isolated process
outside the repository. **81 tests passed; Ruff passed.** No upload or model
execution occurred.
