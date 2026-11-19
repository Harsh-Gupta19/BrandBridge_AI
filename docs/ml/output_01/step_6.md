# Output 01 Step 6: validation reports, comparison and selection

This stage implements CPU-only reporting from saved Validation probabilities,
paired LR/MLP comparison and a new immutable validation-selected bundle. It never
fits models, retunes thresholds, loads an encoder, accesses internal Test or
changes the application database. Preparation produces a user-run notebook;
local synthetic checks do not establish real-data performance.

## Saved prediction recovery

The original Step 5 saved final heads, thresholds and aggregate scores, but did
not save row-level Validation probabilities. `recover-predictions` performs
one-time inference on CPU using those final heads and the already-computed
Validation embedding cache. It verifies the committed generation, all artefact
hashes, original head code and dependency versions, package, labels, taxonomy,
cache/input order and thresholds before deserialization/inference. It refuses
mismatches. No Train embedding cache is required. The existing training package
is verified, but only its Validation records feed recovery.

Recovered probabilities are explicitly marked `CPU_regenerated` rather than
claimed to be the original unsaved GPU outputs. Numerical changes around
thresholds may change metrics. Historical checkpoint/post-threshold scores and
roles remain intact; the report discloses differences. Recovery never fits or
retunes anything. Subsequent report regeneration needs only saved predictions,
the supplied taxonomy/contract and the lighter report dependencies, without Torch.

The prediction artefact contains typed Parquet probabilities, predictions,
targets, element masks, per-head eligibility/review strata, post/creator/component
IDs, input hashes, supplied language and caption-length/hashtag metadata. It
contains no raw captions. Full Validation row count/order hashes are checked;
partial predictions cannot become selectable. It remains a private row-level
artefact, separate from caption-free HTML/Markdown summaries.

## Metrics and populations

The primary population is **all known eligible Validation rows per head**.
The five primary metrics are category fixed14 macro-F1, subcategory fixed74
macro-F1, subject-tags micro-F1, editorial-format fixed16 macro-F1 and intent
fixed7 macro-F1. Their equal mean is the post-threshold selection score.
An unavailable head or empty eligible population produces `null` plus a reason;
the mean is unavailable unless all five exist. Zero-support labels remain in
fixed-taxonomy macro scores with the declared zero-division convention.

Separate results disclose `human_reviewed`, `non_human_reference`,
`weak_reference`, `nonweak_proxy` and `cleaner_proxy` strata. Direct/finalized
labels alone do not establish human gold. Original Step 5 selection-population
metrics are preserved alongside the canonical Step 6 population, with any
population change explicit. Source provenance remains bound to the run.

Outputs include per-label precision/recall/F1/positive support/creator/component
support, accuracy, weighted-F1, top-k, supported-label and support>=10 macro
diagnostics with explicit label lists. Full subcategory confusion matrices are
stored as CSV; the plot shows at most 30 Validation-supported labels. A separate
no-valid-prediction column preserves failures and matrix totals. ECE uses 10
equal-width bins and log loss clips at 1e-15; incomplete/non-normalized
single-label distributions make probability metrics unavailable with counts and
reasons, rather than silently excluding failures.

Multilabel conventions are recorded in `metric_contract.json`:

- Samples-F1 is 1 when both observed true and predicted sets are empty.
- LRAP excludes true-empty samples and records that denominator; ties use all
  labels with probability at least the true label's probability.
- Precision@k uses eligible-k, the minimum of k and the observed,
  predicted-parent-allowed candidate count. No-candidate cases are disclosed.
- Recall@k excludes true-empty samples. A true home tag blocked by a wrong
  parent remains a missed positive in end-to-end recall/F1.
- Ranking uses full constrained probabilities, never just returned tags.
  Unknown/unobserved elements are not fabricated negatives.

Subcategory/tag constraints use the predicted parent. Oracle-parent outputs are
clearly labelled diagnostics. Subcategory structural consistency is reported
separately from end-to-end and conditional accuracy; perfect consistency is not
evidence of correct classification. Formats retain the existing maximum-two
rule and saved thresholds. Review probability <0.50 is explicitly uncalibrated,
not a tuned review criterion.

Breakdowns use supplied language only, original hashtag presence and raw-caption
Unicode word buckets <=5, 6–20 and >20. Each cell records eligible rows, classes,
creators and components. For fewer than 30 eligible rows, performance is `null`
with `n<30`; support counts remain visible. No language model invents labels.

## Bootstrap, comparisons and selection

The default bootstrap resamples whole identity components: 1,000 draws, seed42,
95% percentile intervals, fixed labels and fitted thresholds. It is computed
once per final prediction/protocol identity, cached with hashes and reused.
Creator grouping is available explicitly in the shared bootstrap module.
Fewer than three eligible independent groups gives no interval; fewer than 20,
absent fixed labels or positives in fewer than two groups produce visible
caveats. Insufficient valid resamples also produces an unavailable interval.
Intervals are conditional on observed Validation coverage, not human-gold claims.

Paired comparisons require identical source/split/taxonomy/annotation contracts,
aligned rows, truths, masks, provenance, groups and the same bootstrap draws.
The difference is right minus left. Aggregate JSON cannot generate a paired
interval. A score gap below 0.01 or a paired interval containing zero is marked
a near tie; unavailable uncertainty stays explicit.

Freeze selects the highest canonical post-threshold Validation point score among
complete, hierarchy-valid candidates with all five primary outputs. Exact ties
use lexicographic run ID. The selection manifest preserves all contenders,
historical roles, near-tie/coverage caveats, weights/thresholds/config hashes,
data/label/split/cache/preprocessing/taxonomy identities and code/Git provenance.
It copies verified final weights, thresholds, taxonomy, configuration and the
canonical inference code into a new sealed bundle. It does not edit old run
selection files or imply Test confirmation.

## Artefacts and failure handling

New outputs live under the explicitly configured output root:

| Directory | Contents |
|---|---|
| `predictions/` | Private caption-free row predictions, targets, masks and source bindings |
| `reports/` | `report.html`, `summary.md`, `metrics_val.json`, config/info, per-class/breakdown CSV/JSON, full confusions, plots, thresholds, logs, bootstrap manifest/replicates |
| `comparisons/` | Paired JSON/CSV, self-contained HTML and Markdown |
| `selected_bundles/` | Immutable verified weights, thresholds, code and selection manifest |
| `events/` | Unique append-only success/failure/selection event records |
| `leaderboard.csv` | Derived view with source identities, per-head metrics/CIs and failure states |

HTML escapes source values and embeds plots; it loads no external assets and
shows no captions or post-ID previews. CSV strings guard spreadsheet formula
prefixes. Manifests bind exact file sets, sizes and SHA256s. Local atomic writes
and verified destination copy/readback precede completion. Partial directories
without a verified completion manifest are invalid, not successful runs; an
existing incomplete destination is refused for inspection. Errors create ledger
events rather than disappearing. Original sources remain read-only.

## Run in your existing VS Code/Colab setup

1. Extract the new `validation_starter.zip` and upload its contents into
   `<project>/code/<version>/`, using the version in its manifest. Keep the old
   heads/embedding releases and caches.
2. Open a working copy of `BrandBridge_Output01_Validation_Report.ipynb` in
   VS Code with your Colab kernel. CPU is sufficient; an existing GPU server can
   also run it because inference/reporting explicitly uses CPU.
3. Mount Drive and verify the configured project, dataset and exact LR/MLP run
   paths. The default dataset path includes your extra `training_upload` folder.
   Hash verification must pass.
4. Install the supplied recovery dependencies, restart the kernel, rerun the
   mount/config/hash cells and skip installation. Keep the known working head
   versions. A pure saved-prediction reporting environment instead uses
   `requirements-report.lock.txt`, without Torch/sklearn.
5. Set `RUN_REPORTS=True` and run the report cell. It recovers both runs' missing
   probabilities once, generates bootstrap/report artefacts and compares them.
6. Inspect the HTML/summary and uncertainty/failure fields. Set
   `FREEZE_SELECTION=True` and run the selection cell to freeze the highest
   eligible bundle. No Test evaluation occurs.

Local preparation and thin CLI:

```sh
export BRANDBRIDGE_OUTPUT01_VALIDATION_RELEASE_ROOT="$PWD/.local/output_01/step6"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py prepare-validation-report
/opt/anaconda3/envs/brandbridge/bin/python scripts/report_output_01_validation.py --help
```

The portable CLI supports `recover-predictions`, `report-validation`,
`compare-validation` and `freeze-selected`, each with explicit input paths,
`--local-root` and `--output-root`. Inside an extracted code bundle use
`python -m brandbridge_output01.val_cli ...`. No fallback source, automatic
training command, Test-scoring command or model download exists.

## Verification boundary — 18 November 2026

Local fixtures exercise hand-calculated metrics, empty-set/ranking ties, unknown
labels, parent failures, unavailable heads, grouped deterministic bootstrap,
paired alignment, safe reports, source-hash/population checks, immutable selection,
and saved tiny LR/MLP CPU recovery without refitting. Pure report imports are
tested without Torch/Transformers. Static notebook checks are not a Colab run.

Read-only discovery using the [Google Drive skill](/Users/mohitgupta1989/.codex/plugins/cache/openai-curated-remote/google-drive/0.1.26/skills/google-drive/SKILL.md)
confirmed the actual project and MLP run folders are accessible. No model/cache
bytes were downloaded or independently verified locally. Real reports, paired
intervals and the selected real-data bundle require executing the prepared
notebook against the saved runs; they are not claimed from aggregate scores.
The caption-free local audit records the final release and test results.

### Final local release

Release directory:
`.local/output_01/step6/validation_release_20261118T173234748319Z/`.
Bundle version: **`output01_validation_v1_f76c1b0ad7cd`**.
Upload the extracted starter contents into:
`<project>/code/output01_validation_v1_f76c1b0ad7cd/`.

`validation_starter.zip`: **51,730 bytes**, SHA256
`53409b3b0840aa30e9e24adc578b356445c20f67a62b487d81bdf2cfa304409b`.
Release manifest SHA256:
`92e63b8acbdd4cf1ebfdec7a0fe2e3adbbe6dc40e865e3a046819ac34f4c025b`.
The parent `LATEST.json` identifies this release. Earlier implementation-check
releases remain historical. A matching working notebook is available under
`notebooks/model_experiments/BrandBridge_Output01_Validation_Report.ipynb`.

**131 Output 01 tests passed, including 15 Step 6 checks; scoped Ruff passed.**
ZIP/file/source hashes, unchanged original 12 head modules, notebook static cells
and isolated report imports passed verification. See
[the caption-free audit](step_6_audit_2026-11-18.json). These checks do not mean
the real Drive models were evaluated or a real winner was frozen locally.
