# Steps 6–7: isolated evaluation and practical selection

Use [BrandBridge_Final_Evaluation_and_Selection.ipynb](../../notebooks/model_experiments/BrandBridge_Final_Evaluation_and_Selection.ipynb).
The notebook defaults to **VALIDATE**, not prediction. Existing readiness, batch and
review tools remain available. No training, tuning, refitting, calibration, production
integration, commits or deployment is part of this workflow.

If candidate selection uses these results, call this **held-out selection evaluation**.
It is not simultaneously an independent, unbiased final estimate for the chosen
candidate. Preserve an additional confirmation population when available. Method 01
LR retains its historical original-23 Development macro-F1 selection role. Method 03
remains a provisional demo/exploratory choice, not a predeclared formal winner.

## Implemented phases

| Phase | Component / boundary |
|---|---|
| A: source and overlap audit | Explicit trainer-only Docker/Postgres export; exact frozen Train/Development references; no application fallback |
| B: sampling/reviews | Deterministic group-capped sampling, private identity map, independent A/B blind files and adjudication template |
| C: protocol/freeze | Strict Pydantic schema, bound input/annotation/artifact hashes, explicit approval and immutable package |
| D: prediction | Shared Step 3 staging/dependencies/strict-key checks and Step 4 sequential workers/chunks/resume behind a separate formal gate |
| E: report | Complete-population scoring, both scenario views, paired group bootstrap, provenance/optional reviewed language, operations, safe HTML/CSV/JSONL |
| F: decision | Frozen-policy recommendation and separate explicit owner decision; no automatic promotion |

Step 5 exists as exploratory review tooling; no real completed annotations were
available locally. Fixture annotations are never used as real evidence. The new
formal workflow reuses its label/status validation but requires independent reviews,
policy version, timestamps, blinding and adjudication before the final-label freeze.

## Actual local findings (15 November 2026)

The exact prepared raw-file SHA-256 fingerprints were verified:

```text
Dataset: fcdc35ed4935cf7d85b981d19d0352af9c29b84547974ed5589b58d8d2fabb05
Split:   c84c037f29d634e037c9a69f131137a0032cb3ef3ef821c245da84e10abf93f4
```

These are file-byte hashes, distinct from logical caption/signature hashes. The
prepared caption dataset contains 26,708 Train and 6,986 Development rows, plus
excluded pool records; it does not define a third caption Test split. The frozen
source separately assigns `test_only` creators. Campaign Train/Validation/Test and
matching pair labels are unrelated and were not read as category evidence.

A live export from the existing `freeze` container succeeded as `trainer` with
`transaction_read_only=on`. No container/image/volume was changed. Source identity:

```text
Image: sha256:55491a4dff87478c99c0a73e298368770731a774961b1dff44cef3276a14fd31
Database: brandbridge (PostgreSQL 17.11)
Tables: public.creator_content_items, public.creator_profiles, splits.creator_role
```

- Source membership: 139,416 pool posts / 1,475 pool creators; 16,191 protected-role
  posts / 173 protected creators counted in aggregate only. Protected captions were
  **not exported**. No orphan memberships or pool/test-only shared user-ID links.
- Pool provenance: 106,602 PUBLIC_OBSERVABLE and 32,814 SYNTHETIC; zero blank captions.
- 104,314 pool captions lack database category labels; all recorded label-review
  provenance is unknown. Database labels are sampling metadata, not reviewed truth.
- 18,506 public-observable candidate captions across 276 identity groups pass the
  implemented recorded overlap rules. All 18,506 lack category labels.
- The concrete annotation proposal selected **94 captions across 20 groups**, using
  seed 42 and at most five captions per group. A maximum-100 effort budget yielded
  94 because some sampled groups have fewer than five eligible posts. No extra posts
  were manufactured or rare/small groups discarded to force a round total.

This is a group-capped convenience sample, not a statistically sufficient sample-size
claim or a deployment-prevalence estimate. Human labels/category support do not exist
for it yet. The other groups remain unassigned; they are not automatically certified
untouched confirmation data.

Exposure history is incomplete: the known local 100-caption Train workflow file,
10-caption example and 30-caption creator exercise were included in exposure checks.
A read-only Google Drive connector check on 15 November returned 404 for the supplied
freeze folder, so it did not make the missing CSV locally available; this is an
account/access limitation, not proof the folder is absent.
The later AI-generated 100-caption Drive collection and all older creator demos must
also be accounted for. Historical `test_only` creator exercises mean that role alone
does not prove untouched confirmation. Do not mark exposure_history_complete true
until actual history/IDs/hashes have been audited. No semantic near-duplicate utility
exists; the residual risk is explicit and must be acknowledged before freeze.

## Sources and safe inventory

Copy `experiments/category_classification/configs/final_evaluation/preparation.example.json`
to an ignored/private location and edit actual paths. Source configuration is explicit:

```json
{"source_name":"brandbridge-freeze:v1","transport":"docker_exec","container":"freeze",
 "database":"brandbridge","user":"trainer","roles":["pool"],"reserved_test_role":null}
```

The Docker reader checks schema, trainer/read-only proof, orphan memberships and
protected identity links before caption export. It uses only SELECT in read-only
transactions, never Docker pull/build/start/reset/migrations. It records image ID/
digests, SQL/query version, time, schema and counts. Unicode record parsing uses LF
only, preserving embedded Unicode paragraph/line separators in captions.

The optional `postgres` transport reuses `category_dataset_repo.read_frozen_pool`,
requires localhost:5433 and a private environment credential; no `.env`/application
DATABASE_URL fallback. Protected-role exports require an explicitly assigned role
and the Docker path. Defaults preserve them. If access fails, source_inventory.json
records unavailable; there is no fabricated successful audit or substitute source.
No isolated container was needed; the existing container was reused.

From the repository root, using the project Python environment:

```sh
python scripts/final_category_evaluation.py status --config /path/preparation.json
python scripts/final_category_evaluation.py inventory --config /path/preparation.json
```

Copy the printed source folder's paths into `source_records` and `source_inventory`.
Inventory creates a private `source_records.jsonl` and metadata. It does not emit model
predictions, protected captions, category performance or campaign/pair data.

## Overlap audit and exposure inventory

Set `exploratory_inputs` to explicit original CSV/input_snapshot/JSON files containing
known previously inspected captions and IDs, and retain `exposure_history_complete=false`
while anything is missing. Then:

```sh
python scripts/final_category_evaluation.py audit --config /path/preparation.json
```

Checks separately compare post IDs, creator IDs, known profile user IDs, prepared
identity/duplicate-component groups, raw exact captions, normalized captions and
existing template signatures against **Train and Development separately**. The
normalizer is the existing NFC/URL/mention/whitespace cleaner, not TF-IDF lowercasing.
The existing template screen additionally casefolds, removes hashtags and replaces
digits; it is not semantic deduplication. No heavy embedding audit model is added.
Known exposures, unknown identities, within-source duplicates, seen groups, template
concerns and non-public provenance are excluded by the proposed primary rules, with
reason codes retained for every record. Unknown exposure history prevents approval
of an independence claim even if a row passes currently recorded checks.

Audit outputs include caption-bearing private records plus aggregate counts/support.
Reason counts overlap and must not be summed as if mutually exclusive. Separately
named seen-creator/synthetic strata may be investigated via a new protocol/cohort;
they are never silently blended into this primary public-observable population.

## Sampling, roles and independent annotation

Point `overlap_records` and `overlap_summary` to the printed audit outputs. Set an
explicit seed, per-group cap, optional max_groups, cohort ID/version and proposed
role. The example cap of five and the live 20-group/maximum-100 proposal are effort
choices only. Review achieved category/group support before committing evaluation.

```sh
python scripts/final_category_evaluation.py sample --config /path/preparation.json
```

This creates sealed private_samples.json, sampling_manifest.json, blind_reviewer_A.csv,
blind_reviewer_B.csv, adjudication_template.csv, annotation guide and readiness.
Blind files contain sample ID/caption and blank review fields, **no database labels,
creator niche/IDs, predictions, scores or disagreement flags**. Private identities and
unreviewed sampling labels stay separately in private_samples.json.

If other cohort roles already exist, provide their sampling-manifest paths in
`prior_role_manifests`. Sampling excludes known groups assigned to a different role.
Confirmation freeze additionally checks disjoint groups against the accepted
selection decision. No caption-level mechanical repartitioning of an existing Test
assignment occurs. Sampling test_only requires both explicit source role designation
and `allow_protected_assignment=true` with a matching reserved_test_role.

Copy the two reviewer templates and final template **outside the sealed sampling
package** before editing. Two people independently label the caption text only.
Use exact original_23 labels and `|` alternatives; statuses are clear, ambiguous,
insufficient_information, outside_original_taxonomy. Each completed row needs:

- reviewer, policy_version and timezone-aware review_timestamp;
- predictions_visible=false; visual_media_used=true/false;
- for clear: one primary original label, no alternatives;
- adjudication: reviewer_ids separated by `|`, adjudicator, adjudicated_at,
  resolution_reason and caption_supported=true/false.

Adjudication must reference both distinct reviewers and document agreement or the
resolution of disagreement. Raw reviews are preserved; nothing is auto-labelled.
Clear caption-supported rows enter primary metrics. Ambiguous/unresolved,
insufficient, outside-original and visually-dependent rows remain in the flow/audit
but do not become forced primary labels or an invented Other class. Optional final
`language_label` and `language_reviewed=true` allow human-reviewed caption-language
subgroups; profile language metadata alone does not establish them.

After the two reviews, generate a prediction-free side-by-side adjudication sheet,
then validate the completed final file (no approval or inference is required for
annotation validation):

```sh
python scripts/final_category_evaluation.py adjudication --config /path/preparation.json
python scripts/final_category_evaluation.py validate-annotations --config /path/preparation.json
```

The adjudication sheet preserves both reviews and disagreement flags but leaves final
labels blank. It never invents a resolved label. Point config.adjudication to the
completed copy before validating/binding.

## Protocol decisions, data binding and freeze

Start from `protocol.draft.json`; the Pydantic JSON schema is beside it. A readable
concrete proposal and immutable proposal manifest can be generated before labels:

```sh
python scripts/final_category_evaluation.py draft --config /path/preparation.json
python scripts/final_category_evaluation.py protocol-check --config /path/preparation.json
```

The draft intentionally leaves evaluation role, product use, primary scenario,
annotation policy, protected partition role, selection policy and approval unresolved.
Choose original_23 or reduced_12 explicitly. Fixed-label macro-F1 is proposed for
continuity; active reduced_12 does not itself mean the team adopted it as primary.
Zero division is 0, absent targets stay in the fixed denominator, supported macro-F1
is secondary, failure policy blocks incomplete comparison. Do not optimize these
choices after seeing held-out performance.

The supported selection-policy proposal is `paired_ci_dominance`: recommend the
primary-metric leader only when its paired bootstrap differences have strictly
positive lower bounds against all competitors and the predeclared support/practical
requirements hold. Ties/uncertain differences remain unresolved. Set
minimum_supported_categories and tie_policy=unresolved before results. Bootstrap
seed/repetitions/confidence are explicit; minimum_groups must be chosen and justified
rather than treated as a universal statistical adequacy threshold. The decision rule
is a project policy, not a universal significance test.

Practical constraints start unresolved. Explicitly choose `not_required` or `specified`
with limits on supported measured fields (load_seconds, inference_seconds,
peak_process_rss_bytes, peak_cuda_allocated_bytes). No latency/accuracy/memory limits
are invented. Unresolved practical requirements keep product selection unresolved.

After completed reviewer/adjudication paths and source/package paths are configured:

```sh
python scripts/final_category_evaluation.py bind-protocol --config /path/preparation.json
```

This writes a new bound draft with exact source, population, annotation, candidate
register and taxonomy hashes, clears approval and prints approval_content_hash.
Point config.protocol to a private copy of that bound draft. An owner must actually
review it and fill approval.status=approved, owner, reviewed_at (ISO timezone) and the
printed content_hash. Changing any approved decision/binding invalidates approval.
Successful validation or elapsed time is not an approval. Then:

```sh
python scripts/final_category_evaluation.py protocol-check --config /path/preparation.json
python scripts/final_category_evaluation.py freeze --config /path/preparation.json
```

Freeze validates independent reviews, adjudication, exposure/source integrity and
reserved roles, then creates an immutable evaluation package with inputs.json,
labels.json, raw annotation copies, protocol.json, taxonomy and candidate identities,
evaluation_manifest.json and checksums. No formal predictions run. Missing decisions
produce readiness blockers, not a fake approved manifest. The proposal_manifest is
explicitly not a runnable evaluation_manifest.

Keep raw-file hashes distinct from logical IDs. Freeze records raw source/input/label/
protocol hashes, sampling/group assignments, candidate artifact hashes, source image,
annotation evidence, executable-code hashes/revision/dirty state, optional bundle hash
and exposure status. Protocol or label corrections after results require a new version,
documented independent reason, previous-protocol reference and results-previously-seen
flag. Preserve all original results; do not correct labels from model errors in-place.

## Code delivery and Colab modes

Build the existing code-only workflow:

```sh
python scripts/package_category_readiness_colab.py --workflow evaluation
```

Upload its printed ZIP into Drive `code/`, open the new notebook in Colab, and upload
**only the complete frozen evaluation package** into `evaluation_packages/`. Do not
upload the entire Docker export, train/dev data, source image or source credentials.
Models stay in the existing sibling method folders. Code, artifact root, frozen
label/input package, output roots, readiness runs and explicit resume paths are
configurable. Keep the sealed package intact; reviewer/source files are separate
inside it. Set the exact evaluation-manifest SHA-256 printed by freeze.

- **VALIDATE** (default): verifies protocol/labels/input/code identities, readiness
  references, candidates and CPU/GPU RAM/disk. No weights loaded or predictions run.
- **PREDICT**: requires a valid approved frozen package and ALLOW_PREDICT=true.
  Method 01 uses CPU; transformer candidates use the frozen CUDA/CPU and float32
  policy. All sampled captions are identical for every candidate. Candidate workers
  run sequentially, each durable chunk requires a Drive readback acknowledgement.
- **REPORT**: CPU-only fixed-label scoring from an explicit prediction run; no model
  loading. If any required row/candidate is missing/failed, outputs only incomplete
  coverage/readiness and no partial primary scores. The run's exact manifest/protocol/
  labels/population/candidate identities must match.
- **DECISION**: reads a sealed report and applies only its frozen policy. Creates a
  draft/unresolved or recommended record; accepted requires an explicit matching
  ACCEPT_CANDIDATE plus decision owner. No production change or register overwrite.

Resume uses an explicit run path with the same protocol, labels, input, executable/
bundle identity, preprocessing, candidate identity and inference settings. Unlike
exploratory recovery, formal batch/precision changes invalidate the frozen execution
contract. Recover execution failures with identical settings or prepare a disclosed
new protocol version; no Test-driven tuning. Verified success chunks are skipped;
corrupt/missing/duplicate chunks block reuse. Download local recovery files if Drive
saving fails. Do not resume automatically into the newest folder.

The narrow Method 02 position-ID buffer exception still verifies exact saved versus
regenerated values. General missing/unexpected learned weights remain errors. The
host-pip cohort bootstrap avoids Colab ensurepip failures and retains installed
Torch. No model-hub download fallback exists.

## Reporting and scientific interpretation

original_23 uses all eligible clear adjudicated in-taxonomy truth, fixed 23 labels.
reduced_12 inclusion depends only on original **true** labels. Excluded predictions
on retained rows remain errors, never second-best guesses. Lifestyle stays separate;
merged/excluded classes come from existing versioned definitions. Confusions are
23×23 and 12×13 (including excluded-prediction column), with counts reconciled.

Metrics include accuracy, fixed-label macro-F1, weighted-F1, creator-average accuracy,
per-category P/R/F1/support/FP/FN, correctness and independent-group counts. Unsupported
labels are flagged; supported-category macro-F1 is secondary and never substituted
for the fixed primary criterion. Creator-average uses creator IDs, while bootstrap
uses the larger independent identity-group units. Provenance strata are explicit;
no synthetic/public blending. Language metrics require reviewed caption language.

Paired bootstrap resamples the same eligible identity groups for every candidate,
with fixed label denominators. Reduced intervals use only groups represented in its
retained true-label population. Report intervals and paired primary-metric differences;
if the frozen minimum-group condition fails, uncertainty is unavailable rather than
spurious precision. Rare categories and few-group limitations remain prominent.

Operational observations include inference components/unique byte size, hardware,
float32/device, batch size, load/inference duration, throughput and available Linux
peak process RSS/Torch CUDA allocator peak. These have defined scopes and are not
controlled benchmarks. Cached embeddings are not used as a proxy for full inference.
No optional probe benchmark is implemented or automatically run.

Outputs: metrics.json, comparison.csv, per-category CSVs, confusion JSONs, safe
self-contained report.html, error_inspection.csv and exact-text JSONL, report identity,
exposure event and checksums. HTML shows bounded first-100 error rows; full exports
remain available. CSV escapes spreadsheet formulas; JSON/JSONL retains exact text.
Primary scores are generated only once all required predictions complete.

## Selection and untouched confirmation

The decision record separates historical LR Development selection, held-out evidence,
practical recommendation and explicit team acceptance. It includes candidate/run/
artifact identity, scope/taxonomy, policy/evidence/uncertainty, unsupported or zero-recall
categories, hardware, optional restrictions/fallback, owner, status, confirmation status
and selection identity groups. It never hardcodes Method 03 or silently changes primary
scenario/criterion. Weak support, close differences, incomplete operations or unagreed
constraints return **selection unresolved** with reasons.

If held-out results informed selection, the report/decision states:
“Performance of the selected candidate may be optimistic because the same evaluation
informed candidate selection.” Confirmation uses a new role/group-disjoint reviewed
package and an already accepted decision; freeze restricts it to that one candidate.
Set protocol.evaluation_role=untouched_confirmation, confirmation_decision to the
accepted decision, and assign protected-data roles explicitly. It never executes
confirmation automatically or uses confirmation to reselect a model.

## Verification and boundaries

Run focused tests/lint from the repository root:

```sh
PYTHONPATH=backend PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest --confcutdir=backend/tests/unit backend/tests/unit/test_protected_category_evaluation.py backend/tests/unit/test_category_batch.py backend/tests/unit/test_category_readiness.py backend/tests/unit/test_category_review.py backend/tests/unit/test_category_console.py backend/tests/unit/test_frozen_embeddings.py backend/tests/unit/test_category_classification.py -q
ruff check backend/app/ml/evaluation/protected_category backend/app/ml/inference/colab_batch/session.py backend/app/ml/inference/colab_batch/worker.py backend/tests/unit/test_protected_category_evaluation.py scripts/final_category_evaluation.py scripts/package_category_readiness_colab.py
```

Only tiny fixture predictions/labels are used by tests. They exercise RO/source
validation, Unicode export, overlap/identity exclusions, deterministic sampling,
independent reviews/adjudication, freeze identities, approval/explicit prediction
gates, exact populations/resume, failed-row coverage, fixed macro/matrix rules,
creator averaging, paired bootstrap, unresolved selection and output safety. Notebook
syntax is compiled. Fixture HTML is inspected separately; its values are not real
performance. Real formal inference, final scores, product acceptance and confirmation
remain unexecuted until human prerequisites and a validated frozen protocol exist.

Implementation verification: the combined focused suite passed 131 tests with one optional-dependency skip. The isolated code bundle was also hash-checked and its protected-workflow fixture suite executed independently. These are implementation checks, not evaluation evidence.

## Single-reviewer annotation page (user-selected alternative)

On 15 November the user explicitly chose to label the captions personally, without
a second reviewer. This supersedes the two-person requirement for that new protocol
version. Existing two-reviewer workflows/templates remain intact; no second reviewer
or adjudication is fabricated.

Generate a self-contained local page from a sealed sampling package:

```sh
python scripts/final_category_evaluation.py annotation-page --config /path/preparation_single_reviewer.json
```

Open the printed `annotate_captions.html` in a browser. Enter a reviewer ID, keep or
explicitly choose the policy version, read each caption, select an original_23
category/status and save. Alternatives/notes are available for uncertain captions.
No creator niche, database label or model prediction is shown. Reduced_12 is a derived
preview of the chosen human label only. The original sampling files stay unchanged.

Drafts autosave in browser storage where available. Editing a completed row makes it
a draft until saved again. **Download CSV** writes all rows, including unfinished
ones, to the browser's download location. **Download JSON backup** preserves exact
text and can restore progress in another browser. CSV formula-like text is escaped;
JSON is the lossless backup. **Import saved CSV / JSON** checks sample identities and
captions before restoring progress. Browser storage is not a permanent backup and
may depend on browser/file location; download periodically.

Where the browser supports it, **Choose CSV file for autosave** lets the user select
an annotation CSV explicitly. Each subsequent Save annotation updates that file.
Unsupported/denied file access falls back to download; the page does not claim a
file was saved when persistence fails. No backend, network, database, model or GPU
is required. The page does not automatically overwrite a CSV without file permission.

Set the private protocol's `annotation_review_mode` to `single_reviewer` and use
`single_reviewer_csv` in preparation config. The page defaults to policy version
`caption_only_single_reviewer_v1`; keep this consistent with the protocol. Completed
rows require one consistent reviewer, timestamps, explicit finalisation and blind,
caption-only metadata. `validate-annotations`, `bind-protocol` and `freeze` then use
that one CSV; no reviewer B or adjudication file is required. Other exposure,
protocol-choice and approval prerequisites are unchanged. Single-reviewer labels
are recorded as such, with no independent-review/inter-reviewer-agreement claim.
