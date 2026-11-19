# Output 01 Step 1 source audit and taxonomy

Implemented 18 November 2026 under the [recorded contract](contract.md).
Step 1 adds explicit read-only workbook/database adapters, taxonomy validation,
full caption joins and a versioned audit. No embeddings or training are implemented.
The four frozen category-only methods, production DB and annotation source are unchanged.

## Commands

From the repository root, with the same three explicit roots as Prompt 0:

```sh
export BRANDBRIDGE_OUTPUT01_HOLDER='/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder'
export BRANDBRIDGE_OUTPUT01_TAXONOMY_ROOT='/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_taxonomy_v1-3'
export BRANDBRIDGE_OUTPUT01_AUDIT_ROOT="$PWD/.local/output_01/step1"
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py validate-taxonomy
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output_01.py audit-source
```

Both commands accept `--config`; the single entry remains
`experiments/output_01/configs/prompt_0.yaml` (its filename is historical).
`step1.workbook.adapter`, explicit source path and column aliases are configurable.
Supported workbook formats are `unpacked_xlsx` and a directly packaged `xlsx`.
The DB adapter is explicitly PostgreSQL, with a configured query/column aliases.
There is no automatic source/format fallback and no application `DATABASE_URL` access.

The existing live training DB needs **no restoration**: localhost 5436,
`brandbridge_annotation_training`, reader `training_reader`. It is identified by
holder metadata and matching live taxonomy release/terms. Connections set
`default_transaction_read_only=on` and use REPEATABLE READ READ ONLY.
No container/volume was initialized, migrated, reset or reattached. If the declared
DB is unavailable, the command fails; it does not restore an image/dump over another DB.
An actual future restore requires a separately named empty database/container/volume
and an explicit verified backup binding, not reusing any frozen writable volume.

## Exact workbook and taxonomy identity

The authoritative workbook source is the user-declared **unpacked XLSX** directory
`BrandBridge_taxonomy_v1-3`. Its metadata identifies `Post Rows (mapped)`
(`xl/worksheets/sheet4.xml`) and `Post Rows` (`sheet2.xml`). Both have **139,416 rows**.
The selected category-bearing DB scope has **95,877** posts; **43,539** workbook
rows are outside that selection. That wider scope is not classified as all Test.
Only aggregate information is retained for outside-selection rows; no protected
caption is read from the old DB or exported into reports.

Definitions match the holder's imported taxonomy and live DB exactly:
`user_taxonomy_zip_v1_0_20261118`, internal display `v1.0`. The v1-3 folder name
is not treated as a version declaration. Taxonomy output has **14 trainable
categories plus rule-only Unclear**, **74 subcategories**, **90 subject tags**,
**16 editorial formats**, **7 intents**. Tag display names, home ownership and
cross-cutting status are checked, not just label counts.

`source_identity.json` records the directory/package format, workbook metadata,
individual part filenames/hashes and sheet bindings. For an unpacked workbook
there is no single XLSX file hash; `file_sha256` is null and the part hashes are
recorded instead. For a declared XLSX file its file hash is computed separately.
`taxonomy_validation.json` separately records the imported archive filename/hash,
import JSON file hash, sheet filenames/hashes and taxonomy semantic hash. The
semantic hash covers exact definitions/ownership/rules and appendix index order;
it is not a byte hash or a version guessed from a filename.

## Verified corpus counts

| Item | Actual count |
|---|---:|
| Selected posts with captions | 95,877 |
| Blank captions | 0 |
| Creators | 1,437 |
| Accounts used and in source table | 2,494 |
| Identity groups | 1,437 |
| Minimum posts per creator | 1 |
| Median posts per creator | 61 |
| Maximum posts per creator | 225 |
| Top ten creators' posts | 1,448 |
| Top ten share | 1.5103% |
| DIRECT category derivation | 93,045 |
| Parent inferred from subcategory | 2,672 |
| Rule-moved category | 160 |

These reference claims are now recomputed, not assumed. Creator size balance does
not establish category/language balance, human labels or semantic independence.
`label_support.csv` includes distinct creator and identity-group support for each
controlled label, including zero-support labels. These counts do not establish
independent human judgments or exclude synthetic template overlap.

## Per-head coverage before gate

| Head | Known nonempty | Assessed empty | Unknown | Eligible before gate |
|---|---:|---:|---:|---:|
| Category | 95,877 | 0 | 0 | 95,877 |
| Subcategory | 64,236 | 3,040 | 28,601 | 64,236 |
| Subject tags | 36,123 | 53,684 | 6,070 | 89,807 |
| Editorial format | 35,612 | 40,513 | 19,752 | 76,125 |
| Intent | 60,777 | 6,520 | 28,580 | 60,777 |

All-five-eligible subset: **57,986**, optional for comparison, not a filter on
normal per-head training/evaluation. Existing splits remain train **78,779** and
validation **17,098**, with zero creator/identity/exact-caption overlap. No Test
rows are available here, and unreviewed future Test references remain provisional.

The owner confirmed assessed-empty semantics for **67,276 effective-finalized**
rows: 57,276 imported + 10,000 newer AI rows. Empty multilabel lists can be negative
targets; empty single-label targets skip CE. Partial category-only rows remain unknown.
The audit preserves original workbook flags and current statuses. The 10,000 newer
AI rows keep their explicit current labels and actual AI provenance; stale import
mappings are compared as historical records, not substituted as new targets.

The mapped workbook has no literal `has_topics` column. Historical nonempty topic
values supply topic-presence evidence; the audit records **288 effective-finalized
rows without nonempty prior topics** and applies the owner's assessed-empty policy
to them. Its `has_topics` evidence flag must not be mistaken for a human-completeness
certificate or used instead of the exported per-head states. All **10,000** newer
AI rows retain the older blank workbook-finalized flag, so current completion is
read separately from that preserved import snapshot.

Finalized is evidence of assessment under the owner's policy, **not certification
of correct categories/tags/intent or independent human review**. A DIRECT + finalized
stratum has **64,444 rows** and is called **cleaner proxy**, not human gold.
Imported editorial formats retain weak-reference reporting; newer direct AI formats
retain AI-reference reporting. Human gold is not established by these records.
Per-head `n_eval` must use that head's actual eligible evaluated rows after later
validity/gate/parent filtering. Oracle-parent metrics remain separate diagnostics.

## Reconciliation and source validation

- Full workbook finalized: **59,860**. Selected imported finalized: **57,276**.
  The **2,584** difference is outside the selected database scope.
- Full workbook intent labels: **54,404**. Selected imported intents: **51,931**.
  The **2,473** difference is outside the selected scope. This resolves Prompt 0's
  historical count discrepancy without changing any labels.
- Current intents after the newer annotations: **60,777**.
- Current primary Category Unclear: **0**. Historical v1 AI Unclear judgments:
  **137**, retained in original provenance. Newer AI metadata also records **201**
  caption/category disagreements and **153** insufficient-text judgments against
  preserved reference categories. These are semantic review signals, not broken
  hierarchy joins. Keep the reference target and raw signals; do not silently
  relabel categories or interpret finalized as correctness certification.
- Every selected ID joins to the workbook's mapped and original rows and the
  actual DB caption. Actual caption SHA256 matches its current annotation hash.
- Zero duplicate/conflicting join records, missing selected joins, malformed labels,
  category/child or tag ownership conflicts in the successful audit.
- Raw repeated hashtags are valid array data: **88,193 repeated occurrences** in
  selected original workbook rows, preserved and counted, not silently deduplicated.
- Booleans strictly parse false/no/0 as false. Unknown is separate from reviewed empty.
  Numeric ID cells, malformed JSON arrays, unwrapped tags, duplicate label values,
  invalid style delimiters and more than two formats are rejected.

## Outputs and privacy

Each command creates a new unique directory; successful artifacts have a SHA256
manifest. Failed/partial directories with `failure.json` and no manifest are not
completed audits. Outputs inside the repository must be Git-ignored.

`audit-source` saves:

- `audit.json`, `summary.md`, `join_validation.json`, `database_validation.json`.
- `taxonomy_validation.json`, `source_identity.json`, `schema.json`,
  `schema_provenance_mapping.json`.
- `head_coverage.csv`, `head_coverage_by_partition.csv`, `eligibility.csv`,
  `label_support.csv`, `label_provenance.csv`.
- `membership.csv`, `language.csv`, `record_provenance.csv`, creator distribution,
  size histogram and private per-creator counts.
- `evaluation_eligibility_policy.json`, `unresolved_decisions.json`,
  `validation_events.json`, resolved config and run information.
- Private gzip source records: selected pool DB records and workbook original/mapped
  records, retaining raw labels and metadata. The DB archive contains pool captions;
  reports/summary tables contain **no captions**. Do not publish/upload raw archives.

This Step 1 private source preservation is explicitly authorized by Prompt 1 and
is separate from Prompt 0's caption-free eligibility export. Neither stage accesses
protected captions or changes a source. Credentials never enter config exports,
logs or records. No automatic Drive upload, git commit or production integration.

## Implemented code and tests

Thin CLI: `scripts/run_output_01.py`.
Reusable implementation: `experiments/output_01/step1/`:
`parsing.py`, `sources.py`, `taxonomy.py`, `reporting.py`, `cli.py`, `source.sql`.

```sh
/opt/anaconda3/envs/brandbridge/bin/python -m pytest backend/tests/unit/test_output01_step1.py backend/tests/unit/test_output01_prompt0_audit.py -q
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_01/step1 scripts/run_output_01.py backend/tests/unit/test_output01_step1.py
```

49 fixture tests (including Prompt 0) pass. Tests cover duplicate/conflicting joins,
parent/tag conflicts, exact taxonomy/ownership, malformed labels/booleans, unknown
versus empty, numeric ID rejection, both explicit workbook adapters, unchanged source
bytes, read-only connection settings, protected-pool query and no production fallback.
Ruff passes. Live validation additionally checks actual sources/joins/caption hashes.
No unrelated application backend/frontend behavior was changed or tested.

Remaining decisions are recorded, not invented: human-gold evidence, future Test
availability, later gate eligibility and near-duplicate/template assessment.
Proceed to the user's next staged prompt; no embeddings/training ran here.

Latest successful audit:
`.local/output_01/step1/audit_source_20261118T125957666404Z/`.
The [tracked aggregate record](step_1_audit_2026-11-18.json) identifies the full
private audit folder, source identities, counts and output manifest hash.
