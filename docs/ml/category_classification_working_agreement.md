# Category classification working agreement

Status: documentation only; no extraction, training, evaluation or production integration
is implemented by this agreement. Established 12 November 2026.

## Authority and loading in future sessions

Follow the root [AGENTS.md](../../AGENTS.md) and applicable nested instructions first.
This document is the authoritative engineering, protection and reproducibility agreement
for caption category classification. The [methodology](category_classification.md) owns
the experiment/data protocol; the [experiment guide](../../experiments/category_classification/README.md)
owns configuration and output navigation. Link to these rather than duplicating rules.

Ordinary Markdown is not automatically loaded by Codex. Future task prompts should say:

> Before implementing category classification, read the applicable AGENTS.md files,
> docs/ml/category_classification_working_agreement.md and
> docs/ml/category_classification.md, and follow the experiment guide they link to.

The ML-specific [AGENTS.md](../../backend/app/ml/AGENTS.md) points here for work under
that directory; explicitly include the sentence above for tasks elsewhere, including
scripts, notebooks and experiment configurations.

## Engineering standards

- Write maintainable Python with clear names, appropriate type hints, cohesive functions
  and useful docstrings. Comments explain reasoning and non-obvious assumptions.
- Use explicit configuration and actionable errors. Validate inputs and report exclusions;
  never silently drop records or silently change data sources.
- Reuse existing helpers after inspecting their behavior. Avoid unnecessary dependencies,
  unrelated refactors and infrastructure additions. Preserve existing application contracts.
- Keep research outside production API routes. Notebooks support exploration; scripts
  must reproduce reported experiments. Do not treat scaffolded modules as working code.
- No commits, pushes, deployments, shared database changes or substantial infrastructure
  additions unless explicitly requested. Record the actual revision and dirty-tree state.
- Never expose credentials or secrets in code, prompts, logs, manifests or documentation.

## Data protection

Use only the separate frozen ML source described in the methodology. Never migrate,
modify, rebuild, reset, retag or publish it. Keep gold/human-reviewed data separate.
ML configuration must never silently fall back to the application's `DATABASE_URL` or
Supabase. Explicitly configured database access must use the read-only ML account;
verified frozen Parquet exports are an existing alternative.

Do not invent labels for unlabelled captions or assume labels are human-reviewed.
Preserve `test_only` creators for final evaluation. Do not train or tune on test campaigns
or `eval/pair_labels.json`. No final Test evaluation until explicitly requested.

## Reproducibility and storage

Each run has a unique ID and an immutable output directory: fail on collision rather
than overwrite. Record configuration, seed, dataset/split versions and hashes, source
snapshot identity, code revision and dirty status, dependency versions, hardware and
execution commands. Record warnings, convergence status and failures as well as successes.
Save selected preprocessing, model parameters and the exact label mapping.

Use configurable persistent storage; do not rely on temporary directories. Keep datasets,
caption-bearing predictions, models and large generated outputs out of Git, including
notebook outputs that disclose captions. Track code, configurations, documentation and
small reviewed aggregate summaries. The experiment guide defines output formats.

## Verification for future implementation

Meaningfully test creator/linked-account split isolation, protected-data exclusion,
Train-only feature fitting, metrics, pipeline save/load and prediction consistency.
Ordinary unit tests use small fixtures without database access, external APIs or large
model downloads. Run applicable backend tests and Ruff for changed code; do not run
unrelated frontend checks for offline ML-only work.

For documentation-only changes, check links, file references and consistency. Do not
run extraction, training, evaluation or unrelated application tests.

## Existing conventions and resolved differences

[experiments/README.md](../../experiments/README.md) and its template describe campaign
ranking (including ranking metrics), not this caption task. Preserve them; use the
classification-specific protocol and configuration fields linked above.

That guide says “Commit first.” This agreement does not authorize a commit: capture the
revision and dirty status, and wait for explicit user instructions before committing.
Its all-creator candidate-pool examples apply to ranking, not permission to train a
caption classifier on protected creators. Higher-level repository rules remain in force.

## Current execution and storage arrangement — 14 November 2026

User-confirmed project direction: all four category-classification methods are frozen.
No further training, fine-tuning, tuning, refitting or candidate reselection is planned.
Develop and maintain code in this VS Code repository; execute future prediction
notebooks in Google Colab; store frozen artifacts and generated outputs in Google
Drive. Existing saved-prediction analysis does not require GPU. GPU may be selected
for transformer inference in a separately authorised future implementation/run.
The existing local console remains available; this context update does not change
its runtime, device support or artifact resolution.

Use the [frozen register](../../experiments/category_classification/registries/frozen_candidates_v1.json)
for exact method/candidate/run identities: four methods, five preserved candidates
(Method 01 LR and SVM, Method 02 selected frozen-embedding classifier, Method 03
preserved balanced transformer baseline, Method 04 preserved tuned adapted-embedding
classifier). Earlier feasibility/training notes describe historical execution stages;
they do not supersede this frozen-state direction or authorise new experimentation.
Active taxonomy scenarios are **original_23** and **reduced_12**; **reduced_11** is
historical. Reuse the [shared scenario catalogue](../../experiments/category_classification/taxonomies/scenario_catalog_v1.json)
and versioned definitions rather than copying mappings into notebooks.

### Supplied Google Drive layout and verification status

Main folder: **BrandBridge_category_classification_freeze_01**.
[User-supplied Drive link](https://drive.google.com/drive/folders/1dKFXDYZz5o18Vc8uNDpC_j_erUkhvX1m)
(folder ID `1dKFXDYZz5o18Vc8uNDpC_j_erUkhvX1m`).

```text
BrandBridge_category_classification_freeze_01/
├── BrandBridge_Method01/
├── BrandBridge_Method02/
├── BrandBridge_Method03/
└── BrandBridge_Method04/
```

All four method folders are siblings. The earlier Method 01 location nested inside
Method 04 is **obsolete** and must not be used as a fallback.

On 14 November 2026, a read-only metadata fetch through the connected Google Drive
account returned HTTP 404 / file not found for the supplied folder ID. This may mean
an account/access mismatch or an unavailable ID; it does not establish that the
folder is absent. The layout and upload status above are **user-provided context**,
not independently verified Drive contents. No Drive files were moved, downloaded,
rewritten or created. Folder presence alone would not establish model completeness.
Previous checks of local artifacts do not verify these uploaded Drive copies.

Expected mounted artifact root, **subject to verification in the intended Colab
account/runtime**:

```text
/content/drive/MyDrive/BrandBridge_category_classification_freeze_01
```

A shared-folder link need not appear under that exact mounted path; verify the mount
and accessible folder/shortcut explicitly. Do not silently guess another folder.
Subpaths inside each method folder, upload completion, selected checkpoint presence,
checksums and dependency compatibility remain unverified.

### Configurable roots and preservation

Future Colab entry points should accept one explicit artifact root and resolve the
four sibling method directories beneath it. Distinguish:

| Proposed notebook parameter | Purpose |
|---|---|
| `ARTIFACT_ROOT` | User-selected mounted Drive freeze folder; expected path above is a default candidate, not a verified location |
| `CODE_ROOT` | Colab copy/checkout of this repository's executable code; independent of artifact storage |
| `OUTPUT_ROOT` | Explicit persistent location for unique new analysis/prediction sessions, separate from frozen model/run directories |
| `SCRATCH_ROOT` | Optional disposable runtime staging, e.g. `/content`; never the only copy of persistent results |

These are **documentation-level proposed parameters**, not new implemented environment
variables or a claim that current loaders already support Drive-root relocation.
The location of inputs and new generated outputs within Drive has not yet been agreed.
Do not assume additional folders already exist or create them during this context task.
Keep roots configurable at one entry point, not repeated hardcoded paths in helpers.

The existing register references local repository/external paths, and some archived
bundles reference original `/content/drive/MyDrive/BrandBridge_MethodXX/...` paths.
They will not automatically match the new sibling root. A future read-only runtime
resolver/explicit per-candidate binding must reconcile verified artifact locations
with registered identities and hashes without rewriting historical manifests or
selecting the newest/highest-scoring run. Do not alter frozen model/preprocessing
configurations to hide relocation or compatibility failures.

Keep models and caption-bearing artifacts private/out of Git. Load one large model
at a time. Any future staging into scratch must preserve source artifacts, use verified
copies and save generated outputs back to the configured persistent root. Neither
GPU allocation nor the presence of weights proves a model can load and predict;
verify those separately when execution is explicitly authorised. No automatic
training, model downloads, database fallback, protected-data access or Test evaluation.

For the reusable component map, prospective Colab code/config inventory and open
verification items, see the [Colab handoff context](category_classification_comparison_guide.md#colab-and-drive-handoff-context).

### Step 3 implementation: Colab readiness

The [readiness notebook and guide](category_classification_colab_readiness.md) now
implement configurable artifact/code/staging/output roots, explicit runtime bindings,
bounded audits and sequential isolated inference workers. This supersedes the
proposal-only status above for this small readiness workflow. It does not alter
historical manifests or imply that other loaders now support arbitrary relocation.
The four sibling folders and expected mount path remain user-provided context.
Live Drive auditing and GPU inference are pending execution in the intended account.
Generated reports use unique new output folders; source artifacts remain frozen.

### Step 4 implementation: exploratory batch prediction

The [batch prediction guide](category_classification_colab_batch.md) covers a separate
Colab notebook reusing Step 3 adapters, artifact/staging checks and compatibility
fixes. The user reports all five candidates passed Step 3 across their preserved
Drive readiness runs. This is execution readiness, not accuracy. Batch execution
requires explicit per-candidate successful readiness references and a user-selected
exploratory CSV. Outputs use new unique run/report folders with verified immutable
chunks, selected metadata only and explicit identity-checked resume. Active prediction
views remain original_23 and reduced_12. No further training or tuning is planned.
The existing readiness notebook and frozen source artifacts remain preserved.

### Step 5 implementation: human review

The [human review guide](category_classification_human_review.md) defines a CPU-only
saved-output workflow. Blind original_23 annotations remain separate from model-
assisted review/findings; derived reduced_12 views preserve all rows. Label mismatches
are descriptive and never automatically called model errors or formal performance.
User-provided synthetic/exploratory collection context does not override recorded
per-row provenance. The earlier local 100-row CSV recorded 50 PUBLIC_OBSERVABLE and
50 SYNTHETIC captions. The user subsequently confirmed Step 5 targets a different
all-synthetic CSV; require its matching Step 4 run and never silently relabel sources.
No training, inference, database access or reserved Test evaluation is authorised.

### Steps 6–7: reviewed isolated evaluation and decision

The [final-evaluation guide](category_classification_final_evaluation.md) adds explicit
local read-only audit/sampling and a separate Colab formal gate. Candidate selection
uses the term held-out selection evaluation and cannot also be called an unbiased
final estimate; untouched confirmation, if assigned, is separate. Product primary
scenario, selection/support/practical policy and owner approval remain explicit
human decisions. Historical Method 01 LR Development selection is preserved; Method
03 is provisional. Drafts/readiness/proposals do not authorise inference. Raw reviews,
adjudication and exact input/artifact/protocol/code identities must be bound/frozen
before explicit PREDICT. The default notebook mode VALIDATE runs no model inference.
Real source preparation is authorised; no training, tuning, writes or deployment.

### Explicit single-reviewer option — 15 November 2026

The user chose to annotate the proposed captions personally and does not require two
reviewers. A separate protocol version may explicitly use annotation_review_mode=
single_reviewer and one finalised annotation CSV. Do not fabricate a second reviewer,
independent adjudication or inter-reviewer agreement. Preserve the earlier two-reviewer
option and sealed packages. The offline page supports private browser drafts, CSV/JSON
export/import and optional user-permitted CSV autosave. All other protocol/data/
exposure/approval gates remain in force; no model inference is authorised by annotation.

### Exploratory AI annotation — 15 November 2026

The user subsequently authorised direct Codex semantic annotation in small batches,
including parallel AI assistants, for taxonomy discovery over eligible frozen-source
pool captions. This explicitly permits AI draft labels for previously unlabelled
captions in this separate exploratory workflow. It does not confer human-review
status or authorise training, frozen-classifier inference, test exposure or database
changes. The [direct annotation guide](caption_annotation_workflow.md) records the
user-selected local Documents destination, source protections, versioned provisional
taxonomy, calibration, progress and resumption. Preserve the earlier 2,000-caption
draft under its original guide and keep it separate from current-guide completion.

The user also explicitly requested continuous completion of all eligible snapshot
captions without further per-batch approval. The current thread has an active
persistent Goal with verified 139,416/139,416 coverage as its completion condition.
Continue batching autonomously within the same protected-data and storage scope;
save progress across turns and do not confuse runtime or account limits with a
need for new task permission. No database changes, API spending or taxonomy
adoption is authorised by this continuation instruction.

The user's later speed request also authorises increasing scheduled batches to
500 captions. Preserve any existing 200-row allocation, retain smaller internal
annotation groups and the same caption-only semantic guide/QC. The combined
checkpoint action may reuse verified unchanged inputs within one locked process
session; hash/protected-data checks and immutable historical artifacts remain
required. This is an operational scheduling/I/O change, not a taxonomy revision.
