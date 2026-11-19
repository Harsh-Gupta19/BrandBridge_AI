# Output 01 Step 7: explicitly launched internal Test evaluation

Step 7 implements a separate final-evaluation notebook and `evaluate-test` CLI.
**No real Test inference/scoring is executed during implementation or release
preparation.** External unseen/protected original posts are not an input to this
workflow. The internal Test comes only from the Step 2 frozen split and its Step 3
protected export.

The owner reported the frozen selected bundle at:

```text
BrandBridge_Output01_FrozenE5_v1/reports/output01_step6/selected_bundles/
validation_selected_fb15d4ba69b75d2f04621ba5
```

That reported location is configured in the notebook. The implementation does not
claim to have independently verified its Drive bytes. Runtime policy freeze and
evaluation verify the complete bundle and its recorded identities.

## Three separate guarded operations

1. **Freeze the evaluation policy:** reads the selected bundle, the existing
   Train/validation package and metadata-only source specification. It binds the
   exact selection/model/threshold identities, metric implementation, source
   snapshot, split, reference-eligibility/preprocessing/taxonomy contracts and
   evaluation code. It does not open Test Parquet or run inference.
2. **Explicit later staging:** requires `--allow-test-staging` and the frozen
   policy. It verifies the existing protected Test and local quarantine exports,
   copies only `internal_test.parquet`, and extracts caption-free metadata for
   quarantine rows whose original split is Test. It preserves gate and exclusion
   reasons and audited source-category disagreements. It does not copy the full
   quarantine, Train/validation captions, external unseen data or the database.
3. **Explicit final evaluation:** requires
   `--execute-final-evaluation` / `RUN_FINAL_EVALUATION=True`. The guard runs before
   any Test input or model is opened. It checks the frozen policy, bundle, package
   hashes, inference code, thresholds, masks, source/split identities and pinned
   environment before end-to-end inference.

Preparation only reads the two existing Step 3 manifest JSON files. It neither
opens/hashes their real Parquet contents nor creates a new Test-data transfer.
The existing manifest declares 9,103 eligible exported Test rows; this is metadata,
not a newly executed Test count audit. Full membership and exclusions are
recomputed and reconciled when explicitly staging/evaluating later.

## Isolation, eligibility and inference

At evaluation time the workflow verifies nonempty unique Test IDs and isolation
from Train/validation by post, creator and duplicate/identity component. It also
checks exact model-input hashes across splits. It re-runs the unchanged
preprocessing against raw captions/hashtags and refuses gate/model-text/input-hash
disagreements. It does not silently drop a failing row or choose high-confidence
examples.

Source-excluded/gated rows stay outside model metrics and are counted separately.
For remaining rows, only those with at least one eligible head need encoder
execution. Every row retains a private status/index entry; rows with no eligible
head are explicitly counted. Each head uses its original evaluation eligibility
and observation masks. Unknown labels remain unknown; assessed-empty multilabel
sets remain observed negatives. No all-five-known restriction is introduced.

The immutable original head validator accepts only Train/validation. A documented
temporary validation view reuses its evaluation-mask validation for Test target
construction; source records and every exported split remain `test`. It neither
uses Train masks nor changes assignments. Tests verify equality of metric results
for identical arrays/masks under the two report scopes.

End-to-end inference uses the exact pinned multilingual E5 encoder/tokenizer
artifacts recorded in the selected bundle's Validation cache identity: frozen
float32, attention-mask mean pooling, L2 normalization, 384 dimensions, maximum
length128 and the already-present single `query:` prefix. Artifact hashes and
dependency versions are checked. There is no automatic model download. A later
explicit public pinned download is optional; existing local snapshot files can be
configured instead. CUDA/CPU is explicit and there is no silent fallback.

Only the selected final LR or MLP weights are loaded. Predicted category constrains
subcategory and home-tag probabilities. Saved multilabel thresholds and the
maximum-two editorial-format rule are unchanged. No fitting, threshold adjustment,
oracle-parent primary result, encoder fine-tuning or Test-based winner change
exists. Only the single Validation-selected winner is predeclared; other models
are not automatically tested for research comparison.

## Metrics, provenance and exclusions

The exact shared Validation `compute_metrics`, breakdowns and bootstrap functions
are reused. Primary per-head JSON keys/definitions remain identical: fixed14
category macro-F1, fixed74 subcategory macro-F1, tag micro-F1, fixed16 format
macro-F1 and fixed7 intent macro-F1. The combined `selection_score` key is retained
for schema compatibility, but Test records explicitly state `selection_use=false`.
It is never fed into the Validation winner selection pipeline.

The primary result is labelled **proxy-label internal Test**. Direct/finalized
source flags do not establish human gold. Head-specific human-reviewed results
are separate where evidenced; absent reviewed populations are null with reasons.
Weak editorial-format references remain a weak-reference stratum unless
independently reviewed. Original label/review/provenance records are retained in
private caption-free source metadata.

The report includes all per-head eligibility exclusions, counts that reconcile
source-excluded + unlabelled + predicted rows to full internal membership, gate
counts and gate/source-category disagreements. Per-label support/creator support,
confusions, probability/ranking metrics and supplied-language/original-hashtag/
caption-length breakdowns follow Step 6. Cells below30 eligible rows remain
unavailable with support counts. Full fixed-label subcategory matrices are saved;
no Test-supported top30 subset is chosen for plotting.

The same 1,000 seed42 component bootstrap draws, fixed taxonomy/thresholds and
coverage caveats apply. Low group/label coverage is disclosed, not claimed as
certainty. Test results do not certify a model against external unseen data.

## Incremental predictions and preservation

Each run identity binds frozen policy/selection/source hashes, ordered Test input
hashes, label order, device and environment. Inference saves chunks of up to256
rows, encoding batches of64. Every chunk has a readback-verified NPZ and a separate
completion marker with contract/order/file hashes. Atomic local writes and
verified destination copies precede the completion marker. Only marker-verified
chunks count as complete. No row IDs/captions are printed in progress logs.

An interrupted run requires explicit `RESUME=True` / `--resume`. Identical verified
chunks are reused; a fresh local kernel can recover them from the output directory.
Changed contracts or corrupted chunks are refused. Uncommitted files without their
completion markers are not guessed complete: preserve the attempt and use a fresh
output root or restore the verified original marker. Completed output differences
are refused, rather than overwritten. Failures and completion create separate
append-only events. The complete manifest is written last.

The final sealed directory contains:

- `metrics_test.json`, per-class CSVs, full confusion CSVs, breakdown JSON/CSV,
  bootstrap intervals/replicates and token-length/truncation audit.
- Private `predictions_test.parquet`, `source_metadata_test.parquet` and a complete
  prediction/exclusion index, without captions or model text.
- `internal_test_summary.md` and safely escaped self-contained `report_test.html`.
- Frozen job/policy/metric/threshold/selection identities and original selection
  manifest, original provenance, logs and verified incremental chunks.

## Prepare now; launch later

Offline preparation:

```sh
export BRANDBRIDGE_OUTPUT01_TEST_RELEASE_ROOT="$PWD/.local/output_01/step7"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-final-evaluation
/opt/anaconda3/envs/brandbridge/bin/python scripts/evaluate_output_01_test.py --help
```

The starter ZIP contains only allowlisted code, dependency pins, metadata-only
source specification, instructions and the thin notebook. It contains no Test
captions/labels/embeddings, models, DB files, credentials or source connection
settings. Upload its extracted contents under the new code version shown in its
manifest. Open a working notebook copy, verify hashes, install pins, restart the
kernel and rerun setup while skipping installation. Frozen old releases remain
untouched.

**Later**, when ready to launch final evaluation:

1. Enable `FREEZE_EVALUATION_POLICY=True` and run its notebook cell. Download the
   small complete printed policy directory, including its manifest, locally.
2. Follow the release's `STAGE_INTERNAL_TEST.txt`, filling only the downloaded
   policy location. The source export paths are provided. Run the explicit
   `stage-internal-test ... --allow-test-staging` command locally.
3. Upload only the resulting complete `internal_test_packages/<hash>/` folder
   separately under the project's `final_evaluation/` area. Keep Test out of the
   training package and Train/validation caches.
4. Configure exact `FROZEN_POLICY_DIR` and `INTERNAL_TEST_PACKAGE` paths in the
   notebook. Set the existing `ENCODER_ROOT`, or explicitly enable the pinned
   public download. Choose CPU/CUDA and leave thresholds unchanged.
5. Set `RUN_FINAL_EVALUATION=True` deliberately and run the final cell. This is
   the explicit real Test launch, not part of current implementation.

Portable CLI equivalents are `freeze-test-policy`, `stage-internal-test` and
`evaluate-test`, through `python -m brandbridge_output01.test_cli` or the repository
thin entry point. Each requires explicit paths. `evaluate-test` never discovers
an external dataset or selects another winner from Test performance.

## Verification boundary

All executable checks use synthetic fixtures only. They cover the launch/staging
guards, metadata-only freeze, source/model/threshold/metric/environment identities,
creator/component/input duplicate isolation, unknown versus reviewed-empty labels,
weak/reference strata, predicted-parent constraints, report escaping/counts and
interrupted/resumed chunks. Static notebook/import checks are not proof of a real
Colab run. Actual Test execution remains disabled until the owner's later launch.

### Final local release — 18 November 2026

Release directory:
`.local/output_01/step7/final_evaluation_release_20261118T180543277714Z/`.
Bundle version: **`output01_internal_test_v1_1f22d24c6e9c`**.
Upload the extracted starter contents into:
`<project>/code/output01_internal_test_v1_1f22d24c6e9c/`.

`internal_test_starter.zip`: **70,015 bytes**, SHA256:
`71e73deaae2ebe70a4f3c93d2ee88fad1737878211f752438618d76bc49a6646`.
Release manifest SHA256:
`373c29c87ca2885565fbac7ff90bf2b9ec657dbd0b2d94635b357ff04126517e`.
The parent `LATEST.json` identifies this release. A matching working notebook is
saved under `notebooks/model_experiments/BrandBridge_Output01_Internal_Test.ipynb`.

**149 Output 01 tests passed, including 18 Step 7 checks; scoped Ruff passed.**
All 19 previous Step 6 module hashes remain unchanged. Allowlisted ZIP/file hashes,
static notebook cells and isolated launch guards without Torch/Transformers passed
verification. The [caption-free audit](step_7_audit_2026-11-18.json) records exact
source manifest identities and the implementation/execution boundary. No real
Test Parquet was opened/hashed, no protected transfer was created and no real
model download, Test inference/scoring or external unseen access occurred.
