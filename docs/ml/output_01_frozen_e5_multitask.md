# Output 01 — frozen E5 multitask, Prompt 0

Status: **contract, source audit and caption-free eligibility export implemented**.
Prompt 0 is recorded below; [Step 1](output_01/step_1.md) now implements full
read-only source/taxonomy commands and resolves the historical workbook intent
count discrepancy. [Step 2](output_01/step_2.md) implements private preprocessing,
observation masks, duplicate auditing and a new internal creator-component split.
[Step 3](output_01/step_3.md) exports typed Parquet and an allowlisted manual
training transfer package, with protected Test and quarantine kept separate locally.
[Step 4](output_01/step_4.md) implements frozen embedding/cache modules and a
user-run Colab notebook. Local checks do not establish Colab execution.
No upload, model download or real caption encoding/fitting has run locally.
[Step 5](output_01/step_5.md) implements LR/MLP head training on cached vectors,
validated locally with tiny fixtures only; full training awaits user-run Colab
execution. Subsequent prompts remain pending. Start with the
[accepted contract](output_01/contract.md), the preserved
[original Prompt 0](output_01/prompt_0_original.txt) and
[exact reference appendix](output_01/reference_specification_original.txt).
The [experiment README](../../experiments/output_01/README.md) contains runnable
commands. The existing four methods and root AGENTS.md were not modified.

## Verified source identity

The user-designated holder is:

`/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder`

It contains `compose.yaml`, live `postgres-data/`, inputs, annotation runs, reports
and backups. The source for this family is **live PostgreSQL** at
`127.0.0.1:5436`, database `brandbridge_annotation_training`, user `training_reader`.
The holder's README/config/import manifest establish identity; no newest/largest
file heuristic was used. Its original dump and prepared SQLite archive describe
baseline import history, not the later current annotation versions.

The declared taxonomy root is:

`/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_taxonomy_v1-3`

This is an **unpacked XLSX structure**, not a CSV or database. Workbook metadata
identifies `Post Rows (mapped)`, `Taxonomy v1.0`, `Subcategory list`, `Subject tags`,
`Content formats`, `Intent` and other definition/mapping sheets. Small definition
sheets were compared to `holder/inputs/taxonomy.json`; all matched. The live DB's
211 controlled terms matched that verified taxonomy. SQL collation order differs
from Python ordering, so the audit compares terms after the same explicit sort.
No term was changed to make the comparison pass.

Release: `user_taxonomy_zip_v1_0_20261118`, display version `v1.0`.
Source workbook archive SHA-256:
`6e59b84bb8d19a1ad481fb492e53d2c3d24cbc152ad1e1b03ea5f91efd606851`.
The ZIP filename's v1-3 and internal v1.0 are preserved distinctly.
All requested appendix label names/indexes match: 14 trainable categories plus
rule-only Unclear, 74 subcategories, 90 tags, 16 editorial formats and 7 intents.
The tracked [taxonomy asset](../../experiments/output_01/taxonomies/user_taxonomy_v1_0.json)
contains exact bindings and source hashes, no post rows.

## Source-field binding

| Purpose | Current source |
|---|---|
| Post/creator identities | `public.creator_content_items` |
| Platform | `public.social_accounts.platform` |
| Pool eligibility | `splits.creator_role.role = 'pool'` |
| Existing partition/provenance | `annotation.dataset_membership` |
| Current versioned targets | `annotation.current_post_annotations` |
| Workbook/import targets and original finalized flag | current row's preserved `mapping_metadata` |
| Annotation source/completion | `field_metadata`, `run_id`, `status` |
| Historical topic assessment | `original_labels.effective_features.topics` |
| Category | `category_id` |
| Subcategory | `subcategory_id` |
| Subject tags | `subject_tag_ids` |
| Editorial format | `editorial_format_ids`; originally mapped workbook `content_formats` |
| Intent | `intent_id` |
| Language evaluation metadata | `language_id` |

Do not regenerate editorial formats from `original_style`. New AI versions have
explicit current format/tag labels; their `mapping_metadata` remains the older
import snapshot and must not overwrite the current labels.

## Eligibility and finalized interpretation

The owner confirmed that empty fields in **67,276 effective-finalized posts**
mean assessed and none apply. The audit keeps `workbook_finalized`, `ai_finalized`
and `effective_finalized` separately, with original database statuses unchanged.
Of those, 57,276 are imported-finalized and 10,000 are later AI-finalized.
Neither provenance establishes independent human verification.

Category/subcategory/intent targets require nonempty controlled values. An empty
single-label field is an assessed absence in finalized rows, not another trained
class. An empty tag/format list in a finalized row is an observed all-negative
multilabel target. Nonfinalized category-only rows keep the other fields unknown.
Historical nonempty topic annotations establish topic/tag assessment for partial
rows; existing positive formats also establish format eligibility, as specified.
Assessment and known-target flags are distinct in the exported table.

Verified [aggregate audit](output_01/source_audit_2026-11-18.json):

| Target | Selected import baseline | Current eligible before gate |
|---|---:|---:|
| Category | 95,877 | 95,877 |
| Subcategory | 54,593 | 64,236 |
| Subject tags | 89,724 | 89,807 |
| Editorial format | 69,975 | 76,125 |
| Intent | 51,931 | 60,777 |
| All five known | 49,454 | 57,986 |

The selected-import subject-tag and all-five counts now match the user's workbook
checkpoints after applying the owner's finalized-empty clarification. The historical
intent checkpoint **54,404** does not match the selected-import **51,931**: difference
**2,473**. A wider workbook population may explain it, but that explanation has not
been independently established; no rows or labels were changed to reconcile it.
The authoritative current intent count is **60,777**, read from current nonempty
controlled targets. The full workbook's reported 59,860 finalized rows likewise
does not describe the selected categorized scope (57,276 before later updates).

`eligibility_before_gate.csv` is a versioned audit export, **not the final training
mask**: later gate execution, label validation, parent eligibility and elementwise
hierarchy constraints still apply. No source Unclear/gate contradictions have been
adjudicated, and gate coverage has not been measured in Prompt 0.

The earlier user workbook checkpoints and the selected imported subset are kept
separate. In particular, total workbook intent counts can include rows outside
this category-selected database scope. Report discrepancies rather than force
expected totals; the latest aggregate audit records actual selected baseline and
current counts side by side.

## Splits

Existing split version: `explored_pool_identity_sha256_v1`.
Original source Train: **78,779** posts; Validation: **17,098** posts.
These source fields are preserved. Prompt 2 explicitly creates a separate
80/10/10 internal split; see the Step 2 audit for its actual counts.
External protected/unseen data remains unaccessed.
All 1,437 selected creators are pool creators. The audit verified zero overlap
between partitions by creator, identity group and stored exact-caption hash.
These are explored development partitions, not an untouched final benchmark.
Preserve their assignments. Synthetic template similarities beyond exact hashes
have not been newly audited here.

## Files implemented now

- `docs/ml/output_01/`: verbatim inputs, accepted contract and aggregate audit.
- `experiments/output_01/configs/prompt_0.yaml`: one entry configuration with explicit
  configurable source/output roots; no production fallback.
- `experiments/output_01/taxonomies/user_taxonomy_v1_0.json`: immutable label asset.
- `experiments/output_01/audit.py` and `source_audit.sql`: repeatable-read, READ ONLY
  inspection and private per-post eligibility export; no captions, models or API.
- `backend/tests/unit/test_output01_prompt0_audit.py`: small fixture-only tests.

Private audit exports go beneath `.local/output_01/source_audits/prompt0_<UTC>/`,
which is already excluded from Git. Each successful directory contains an aggregate
source audit, eligibility CSV, label bindings, resolved config and SHA-256 manifest.
Incomplete attempts without a successful manifest are not valid audit runs.

## Original proposed module inventory

This inventory records the initial plan. Stages 1–8 are now implemented under
`experiments/output_01/`, with shared portable modules; the references below are
historical proposed locations rather than missing implementation claims.

Adapt within `backend/app/ml/training/output_01/`:

| Modules | Responsibility |
|---|---|
| `config`, `taxonomy`, `sources`, `dataset`, `targets`, `splits` | Validated configuration, source bindings, observed targets and preserved splits |
| `preprocessing`, `gate` | Literal input construction, original hashtag spans, grapheme-safe emoji handling and rule gate |
| `embeddings`, `cache` | Pinned frozen E5 encoding and input/artifact-addressed cache validation |
| `baselines`, `heads`, `losses`, `training` | LR/MLP, finite masked losses and Train-only fitting |
| `thresholds`, `inference` | Validation-only tuning and standalone model bundles |
| `metrics`, `bootstrap`, `reporting`, `run_registry` | Full-taxonomy metrics, creator confidence intervals and immutable run reports |

Proposed thin commands: `scripts/run_output_01.py`,
`scripts/compare_output_01_runs.py`.
Proposed thin notebooks under `notebooks/model_experiments/`:
`BrandBridge_Output01_Embeddings.ipynb`, `BrandBridge_Output01_Heads_Training.ipynb`,
`BrandBridge_Output01_Final_Evaluation.ipynb`.
No scaffolds imply working training/inference. No Colab/Drive job or upload ran.
Model/tokenizer commit pinning and actual Drive storage verification await the
corresponding later prompt; no model download is hidden in this stage.

## Next commands and validation

Use the commands in [the experiment README](../../experiments/output_01/README.md)
to rerun the read-only audit or its tests. Head training and reporting have separate
thin CLIs. Prompts 0–8 are implemented. The user reports completed frozen caches
and both LR/MLP training runs. Step 6 prepares a CPU report notebook for those
saved runs, with no retraining or Test evaluation. Drive folder discovery confirmed
the project and MLP run exist, but did not download/verify model or cache bytes.
The user subsequently reported both validation reports/comparison and a successful
MLP bundle freeze. Step 7 adds guarded internal-Test evaluation, implemented only;
no real Test rows/inference/scoring ran during preparation. See
[Step 6](output_01/step_6.md) and [Step 7](output_01/step_7.md).
The owner later explicitly launched internal Test and shared its proxy-label
summary. Step 8 implements portable inference and an optional injected adapter;
actual cloud inference-bundle packaging and exploratory prediction remain pending.
See [Step 8](output_01/step_8.md) and the
[complete stage handoff](output_01/final_handoff_2026-11-19.md).
Further stages require their supplied instructions;
use the verified source and frozen Step 2 manifest, not an older source split.

Tests cover unknown vs reviewed-empty targets, owner-confirmed imported and AI
finalized semantics, independent single-label eligibility, unknown AI run rejection,
parent absence/Unclear handling and exact label binding without silent renaming.
The fixture suite and Ruff pass. No production backend behavior changed, so unrelated
application integration tests were not rerun. The real local PostgreSQL audit is
additional read-only validation, not a claim of model accuracy.
