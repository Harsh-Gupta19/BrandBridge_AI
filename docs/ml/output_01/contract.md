# Output 01 contract — Prompt 0

Recorded 18 November 2026. Family: `output_01_method_01_FROZEN_E5_MULTITASK`.
This is a new experiment; the four existing category methods remain frozen.

## Authority and supplied documents

The user's later clarifications below override conflicting text in the supplied
[original Prompt 0](prompt_0_original.txt) and
[reference appendix](reference_specification_original.txt). Preserve both verbatim.
The appendix's historical request to write another prompt is not the task.
At Prompt 0 completion, Prompts 1–8 had not been supplied. The later user-supplied
[Step 1](step_1.md) is now implemented under this contract; subsequent stages still
require their own supplied instructions.
Root AGENTS.md remains untouched. Applicable repository engineering and protection
rules still apply; this explicit source binding supersedes the old experiment's
frozen-source-only rule for this new family only.

## Accepted clarifications

- Source scope: the **95,877-post current annotation/training database**, not the
  original full frozen database or production. Discover sources from the two
  user-provided roots and evidence, never file recency or size.
- Taxonomy: the latest release already in use by the new database. Compare its
  definitions to the supplied appendix before fixing label indexes; report actual
  discrepancies, never silently rename labels.
- Name the fourth head/output **`editorial_format`**. It is the approved 16-label
  set, with at most two outputs. Historical workbook input is `content_formats`;
  the database stores the mapped target as `editorial_format_ids`. Do not use or
  regenerate targets from `original_style`, and do not confuse platform deliverables
  with editorial formats. Preserve `original_style` as a source field.
- For imported rows, use the workbook's already mapped values. For the later
  10,000 finalized AI rows, preserve their current explicit taxonomy labels as
  the later annotation version; do not fall back to stale import mappings.
- Count those 10,000 as finalized alongside 57,276 imported-finalized rows:
  **67,276 effective finalized**. This is an experiment eligibility interpretation,
  not permission to rewrite database statuses or claim human verification.
- Preserve original workbook-finalized flags separately from effective-finalized.
  A direct label/finalized flag does not establish independent human review.
- Later owner clarification: in all **67,276 effective-finalized rows**, empty
  fields mean **assessed and none apply**. Empty subject tags/editorial formats
  therefore support all-negative targets. Empty single-label subcategory/intent
  remains an assessed absence and skips that head, not a new None class.
  Rows with only a category retain unknown child/head annotations; never turn
  those empty fields into negative targets. Record assessed vs known separately.
- Preserve existing split assignments. The current holder has train and validation
  only, all explored pool data. Do not create a Test set or access protected data
  through an old source. If a later prompt needs Test, report it unavailable.
- Train each head on its own eligible rows; do not select only complete cases.
  Build one reusable eligibility table and use it in training and evaluation.
  Record per-head `n_eval`. All-five-known metrics are an optional separate view.

## Architecture for later stages

Frozen `intfloat/multilingual-e5-small`, 384 dimensions, masked mean pooling and
L2 normalization. Use the literal versioned `query: <body> </s> <hashtags>` input,
128-token default, embedding batch 64. Pin and verify actual encoder/tokenizer
revision and artifact hashes in Colab preparation; no implicit model download.

Compare independent LR heads with a shared MLP (384→512, LayerNorm, GELU,
dropout 0.2) and five heads: category 14, subcategory 74, subject tags 90,
editorial format 16, intent 7. Category Unclear is rule-only; Intent Unclear is
trained. Commercial counts are metadata only. Language/topic/commercial prediction
and encoder fine-tuning are outside this experiment's scope.

Keep all 17 mandatory corrections in original Prompt 0. In particular:

- Fit estimators/transforms/class weights on Train only; thresholds on Validation
  only; normal training never evaluates Test.
- Preserve raw captions, original hashtag spans and complete emoji grapheme clusters.
  Reach/disclosure text and placeholder letters cannot leak into gate evidence.
  Gated rows skip every model head, with null scores, `not_executed` statuses,
  empty lists, RULE source and review true. Preserve contradictions for review.
- Hierarchy uses true parent for training, predicted parent for deployed validation
  and inference. Oracle-parent metrics are separate. Unknown parents skip child
  and home-tag supervision; cross-cutting supervision needs verified completeness.
- Apply finite BCE elementwise with observation/eligibility masks and per-head
  normalization. Never multiply NaNs or losses from negative infinity by zero.
- Cache identity includes ordered inputs/hashes, pinned encoder/tokenizer artifacts,
  preprocessing, pooling, normalization, max length and precision. Label-only
  changes need not invalidate embeddings. Validate completion and order.
- Checkpoint selection uses fixed 0.5 multilabel thresholds, then tune once on the
  selected checkpoint: category fixed-14 macro-F1, subcategory fixed-74 macro-F1,
  tags micro-F1, editorial format fixed-16 macro-F1, intent fixed-7 macro-F1.
  Equal-weight mean; no combined score when an entire primary head is unavailable.
- Support≥10 metrics are diagnostics on the evaluated split. Threshold grid
  0.05…0.95 step 0.05; highest threshold wins F1 ties; 0.5 fallback below 20
  eligible positives. Return top-two formats by probability, ties by ID.
- LR aligns probabilities to full taxonomy, uses explicit constant binary
  predictors when needed and marks unavailable heads honestly. Both bundles use
  the same hierarchy/threshold rules. Review confidence <0.50 is uncalibrated.
- Creator bootstrap, paired comparisons, consistent metrics schemas, run manifests,
  immutable outputs and standalone inference are required in later stages.

Mac CPU handles audit/export/preprocessing/tests; Colab handles encoder computation
and LR/MLP training on cached embeddings. Drive receives minimal verified bundles,
not database files, credentials, Docker images or the application.

## Prompt 0 deliverables and boundary

Record this contract and exact input documents, verify source identity and taxonomy,
audit counts/splits/eligibility, provide proposed file inventory and next commands.
The authorized audit uses a repeatable-read, read-only local reader transaction.
Its private versioned export contains IDs and eligibility flags, **no captions**.
It is before-gate evidence, not a prepared training dataset or final training mask.

No training, encoder execution/download, thresholds, model selection, external data,
API spending, migrations, production integration, commits, pushes or Drive uploads.
Do not expand the implementation to Prompts 1–8 until supplied.

## Workbook count reconciliation

The user's original workbook checkpoints were: 95,877 categorized, 54,593
subcategory-known, 89,724 subject-tag-eligible, 69,975 format-eligible, 54,404
intent-known and 49,454 all-five-known; 59,860 workbook-finalized overall, of which
57,276 were categorized. These describe the earlier workbook population, not
automatically the current 95,877 selected posts after versioned AI updates.
Recompute selected-import and current counts separately. Do not force them to match.
Empty subcategory/intent may be deliberate. Subject-tag negatives require evidence
of topic/tag assessment (including the owner's finalized-row confirmation);
format negatives require effective-finalized or existing
mapped format labels. Unknown annotation is not a reviewed all-negative vector.

## Prompt 2 override: internal split only

The later [Prompt 2](prompt_2_original.txt) explicitly requires a new internal
80/10/10 creator-component split. It supersedes the earlier instruction to report
Test unavailable for this new local snapshot. Preserve original source partitions
as historical fields; external protected/unseen data remains unaccessed. See
[Step 2 policy and artifacts](step_2.md). Embeddings and fitting remain unauthorized.

## Later label-authority and Step 3 decisions

The owner considers workbook-import labels authoritative under the latest
taxonomy. Inconsistency resolution is deferred; preserve the existing conflict
exclusions and source labels. Do not silently resolve workbook/workbook conflicts
or fabricate human-review evidence.

Step 3 exports the frozen Step 2 snapshot as typed Parquet and builds a strictly
allowlisted manual transfer package. It does not mutate the snapshot/database or
perform an upload. `editorial_format` remains the canonical name; `content_style`
is a supported legacy alias. Excluded rows remain local. See [Step 3](step_3.md).

## Step 4 execution boundary

The frozen embedding modules and thin Colab notebook are implemented. Local
preparation stops at package validation, input eligibility/count/order auditing,
static notebook compilation, isolated imports and fixture tests. The user-run
notebook explicitly configures the mounted project root, pinned public model
download, cache destination and per-split resume. No Colab execution, local real
caption encoding or model-weight download is implied by implementation success.
The exact pin, artifact hashes, dtype/pooling and restart policy are documented
in [Step 4](step_4.md); Test inputs and classifier fitting remain excluded.

## Step 5 implementation boundary

LR and multi-task MLP head training on completed frozen Train/validation vectors
is implemented, with independent per-head/element masks, true-parent training and
predicted-parent primary validation. The LR child head is a conditional balanced
multinomial family trained within each true-parent domain. Classifier selection
uses the specified fixed0.5 five-head score; final thresholds are tuned only after
checkpoint selection, with unavailable primary heads reported honestly. Primary
non-human-reference and separately evidenced human-reviewed strata remain explicit.

Own verified checkpoints support exact config/source/code/library-bound resume.
Local implementation fits tiny synthetic fixtures only. Full real-data runs require
the explicit user-run notebook switches/CLI execution flag; no encoder fine-tuning,
Test evaluation, cloud execution or production writes are implied. See [Step 5](step_5.md).

## Step 6 validation reporting and selection

The later Prompt 6 authorizes CPU-only Validation reporting, paired comparisons
and an immutable validation-selected LR/MLP bundle. Reports use all known eligible
rows per head, with separate evidence-based reference strata. Fixed taxonomy
primary metrics, masks and saved fitted thresholds remain unchanged. Threshold
fitting and training are never repeated by reporting.

The original Step 5 implementation did not persist row-level Validation
probabilities. An explicit one-time CPU recovery command verifies the completed
run, code/library identities, final weights, thresholds, package and existing
Validation embedding cache before producing these probabilities. Recovery is
inference only; pure subsequent report regeneration imports no Torch or encoder.
Historical Step 5 scores/roles are preserved and numerical recovery differences
are disclosed. Aggregate-only metrics cannot produce paired confidence intervals.

Bootstrap uses 1,000 fixed seed42 component draws, fixed thresholds/labels and
aligned row-level predictions; coverage caveats/unavailable intervals stay visible.
Reports and selection preserve all contenders and historical roles. No invalid
hierarchy, incomplete output or missing primary head may be selected. Test remains
unaccessed until an explicit later final-evaluation instruction. See [Step 6](step_6.md).

## Step 7 implementation and explicit launch boundary

Prompt 7 authorizes a separate internal-Test notebook and `evaluate-test` CLI,
but explicitly prohibits real Test inference/scoring until the owner's later
launch. Offline release preparation reads only existing Test/quarantine manifest
JSON metadata. Frozen policy creation opens no Test rows. Staging requires its own
explicit flag and scoring requires `--execute-final-evaluation` or
`RUN_FINAL_EVALUATION=True`; neither runs as part of implementation.

The workflow verifies the Validation-selected bundle, original metric/reference/
split/preprocessing contracts, identity/component/input-hash isolation, frozen
encoder artifacts and environment. It preserves all source eligibility exclusions,
rule-gate counts/disagreements, per-head masks and review provenance. Unreviewed
results are proxy-label internal Test; weak format references remain weak unless
independently reviewed. Only the selected winner is predeclared. Thresholds/model
selection never change based on Test. Verified incremental predictions can resume
under the identical frozen contract. External unseen data remains untouched.
See [Step 7](step_7.md). No real Test outcome is claimed by fixture checks.

## Step 8 portable inference and future integration boundary

Prompt 8 implements a portable, versioned `load_bundle` / `predict_batch` interface
with exact frozen preprocessing/taxonomy/thresholds and explicit locally staged
encoder files. It has no database or inference-time model-download fallback.
Pydantic rows preserve rule/model/failure distinctions, per-head execution and
annotation masks, canonical names/tag IDs, null-vs-empty truth and truncation.
Low-confidence review is uncalibrated and cannot become a second Unclear gate.

An allowlisted code/notebook starter and package/stage/predict CLI are implemented;
actual cloud model packaging, explicit encoder staging and prediction on chosen
new records remain pending. The backend change is an injected optional adapter/
service only: no production routes, migrations, writes or deployment. All previous
labels/splits/head/metric code and historical artefacts remain preserved. The
owner-reported completed internal Test does not authorize Test-based reselection
or external unseen use. See [Step 8](step_8.md) and
[the complete stage handoff](final_handoff_2026-11-19.md).
