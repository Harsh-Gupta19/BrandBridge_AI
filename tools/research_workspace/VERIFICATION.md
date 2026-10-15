# Implementation and verification record

## CORE / RESEARCH entrance update — 15 October 2026

The normal launcher now shows two top-level workspace tabs. **CORE — Data &
Facilities** is the starting view and opens a focused preserved facility console;
**RESEARCH — Datasets & Experiments** contains the three named-dataset sections and
their existing seven dataset tabs. The focused console filters only isolated
research launchers from its registry; it does not copy or replace original tools.
`--core`, `--advanced`, `--check`, and the normal launch are separate retained entry
points. No database is contacted merely to construct the workspace chooser.

Static tests verify that the CORE registry includes ingestion, annotation,
embeddings, classification and dataset preparation while excluding research write
routes. The native Tk smoke test verifies both top-level workspace tabs and the
complete research tab hierarchy.

Verification for this navigation-only update:

```text
PYTHONPATH=backend:. backend/.venv-embeddings/bin/python -m pytest \
  tools/brandbridge_console/tests tools/research_workspace/tests -q
56 passed, 3 skipped in 4.90s

PYTHONPATH=backend:. BRANDBRIDGE_GUI_TEST=1 \
  backend/.venv-embeddings/bin/python -m pytest \
  tools/research_workspace/tests/test_desktop.py -q
1 passed in 2.03s
```

The three default skips are the opt-in native Tk check and two disposable
PostgreSQL integration checks. The explicit Tk run used only fixture storage and
mock inference; it did not connect to configured CORE or RESEARCH databases. This
update did not change research storage or extraction SQL, so the earlier recorded
disposable PostgreSQL results remain applicable and were not rerun against any live
database.

## Starting state and ownership

Work stayed on `Mohit_ML_BrandBridge`, starting at commit
`7a10cc4bcb8fdfc164dd9b9ef118a6dc4b1be70f`. Initial `git status --short`:

```text
?? BRANDBRIDGE_CURRENT_STATE_REVIEW.md
?? tools/research_workspace/
```

The review and initial twelve-module research package were already present as
untracked user work. They were inspected and retained; the package was extended
rather than replaced. A pre-edit copy and Git state record were saved under
`/tmp/brandbridge-research-baseline/`. That temporary copy is not a durable backup.
No branch switch, commit, push, reset or database deletion occurred. The review
report itself was not edited. No secrets/environment files were read into reports.

Protected areas left unchanged: every existing backend model/table definition,
all backend Alembic files and its chain, all frontend files, backend API/auth/
marketplace/social code, production connection settings and existing ML algorithms.
Existing annotation meanings and core persistence logic are unchanged. The shared
annotation window received only a visible workspace/storage banner. Research
writes use independent SQLAlchemy Core metadata under `research`.

## Changed-file inventory

| File/area | Reason |
| --- | --- |
| README.md | Entry point and separate-database setup documentation |
| tools/brandbridge_console/registry.py | Reorganized sections, preserved legacy facility IDs/commands, explicit CORE descriptions, research launchers |
| tools/brandbridge_console/ui.py | Map old facility categories to new navigation; retain model inspector and run history |
| tools/brandbridge_console/README.md | Explain renamed navigation and isolated research launchers |
| tools/annotation_facility/adapter.py | Declare the existing editor's CORE write target visibly |
| tools/annotation_facility/editor.py | Display each adapter's workspace/write-target banner |
| research_workspace/__init__.py | Existing isolated package declaration retained |
| research_workspace/common.py | Canonical artifacts, hashes and date serialization |
| research_workspace/connections.py | Existing explicit roles/identity routing retained and tested |
| research_workspace/connections.example.json | Names/environment references only; no connection secrets |
| research_workspace/storage.py | Existing research metadata/versioning plus guarded append, revision checks, interruption recovery and integrity validation |
| research_workspace/guards.py | PostgreSQL-only immutable snapshot/addition triggers |
| research_workspace/core_read.py | Existing read adapter plus ingestion provenance whitelist, original NULL captions and embedding-aware preview hashes |
| research_workspace/completeness.py | Original/source missingness, CSV/JSON, per-policy/per-dimension copied states |
| research_workspace/enrichment.py | Deterministic joint metric simulation, invalid-observation reporting, known-creator synthetic identities |
| research_workspace/annotations.py | Existing editor adapter; research-only optimistic versioned writes and frozen references |
| research_workspace/models.py | Actual installed adapters, offline classifier execution, frozen descriptions, checkpoints, catalogue/preview/reuse/retrieval |
| research_workspace/vectors.py | Existing verification plus model/chunk dimension/configuration checks |
| research_workspace/portable.py | Bind original portable format to collection/export and import atomically into research only |
| research_workspace/releases.py | Existing split adapter retained and exercised through freezes/exports |
| research_workspace/evaluation.py | Existing metrics with compatibility checks, coverage and correctly ordered explicit test-use audit |
| research_workspace/operations.py | Shared operation declarations/routing/examples for UI and CLI |
| research_workspace/ui.py | Connected operation workbench, worker ownership, progress/cancellation and research editor launcher |
| research_workspace/__main__.py | CLI/GUI entry point and secret-safe failure reporting |
| research_workspace/fixtures.py / demo.py | Disposable source fixture, mocked model and end-to-end walkthrough |
| research_workspace/tests/test_workspace.py | Routing, immutability, provenance, vectors, synthetic/release/annotation/portable/evaluation contracts |
| research_workspace/tests/test_postgresql.py | Explicit disposable PostgreSQL isolation/read-only/guards/vector checks |
| research_workspace/README.md / VERIFICATION.md | Setup, ownership, extension examples, workflow, recovery limits and evidence |

## Executed checks (15 October 2026)

Interpreter: existing `backend/.venv-embeddings/bin/python` (Python 3.13).
The environment initially lacked pytest and Alembic; these existing project test
tools were installed into that development environment, with no repository
requirements changes. No weights, scraped data, paid APIs or new frameworks were
installed or invoked.

| Check | Observed result |
| --- | --- |
| `pytest tools/research_workspace/tests tools/brandbridge_console/tests -q` | 36 passed; PostgreSQL opt-in test skipped without its explicit URL |
| Opt-in research PostgreSQL test, run separately against disposable container | 1 passed |
| Existing `test_portable_embeddings.py`, isolated from backend conftest | 14 passed |
| `python -m tools.annotation_facility.tests -q` | 37 passed |
| `python -m unittest tools.annotation_facility.policy_tests -q` | 13 passed |
| `python -m tools.caption_classifier.tests -q` | 8 passed |
| `python -m tools.caption_classifier.storage_tests -q` | 12 passed |
| `python -m tools.caption_classifier.workspace_tests -q` | 22 passed |
| `python -m tools.dataset_preparation.tests -q` | 33 passed after installing missing Alembic test dependency |
| Existing `test_text_embeddings.py`, isolated from backend conftest | 6 passed, 1 existing failure described below |
| Fixture demo `/tmp/brandbridge-research-demo-final` | Completed; report, disposable SQLite files, separate answers/inputs and release artifacts produced |
| `compileall` of new package and modified tool modules | Passed |
| `git diff --check` | Passed |

Run old test modules in **separate processes**. Combining their unittest classes
in one process caused existing patched `app.database.base`/cached mapper metadata
collisions (missing classification tables/foreign keys). Separately executed modules
pass. The normal backend pytest conftest imports FastAPI, which was absent in this
ML-only interpreter; targeted embedding tests used `--confcutdir=backend/tests/unit`
to avoid unrelated web-test initialization. No web dependencies/code were changed.

### Actual PostgreSQL evidence

A separate `brandbridge-research-verification` container was started from the
already cached `pgvector/pgvector:pg16` image on loopback port 55439 with disposable
fixture credentials. Existing containers/databases were untouched. Tests created
only new core-like fixture databases inside that disposable container and the
research schema inside its new `research_test` database. No configured CORE URL,
core migration or application dataset was used.

Verified on PostgreSQL: explicit setup can repeat; known same-database aliases are
rejected (including localhost/loopback DNS aliases); stale annotation revisions are rejected under the research lock; read-only transaction writes are refused; repeatable-read sees unchanged
caption data after a concurrent writer commits; extraction completes into the
separate research database; no public application tables are created by research
setup; sealed snapshots and record updates are rejected by database triggers; a
pgvector dimension CHECK rejects invalid dimensions inside a savepoint while
preserving the valid row.

The opt-in test deliberately accepts only an explicitly supplied disposable URL
whose database is `research_test`. Start a fresh container/new databases for another
verification session; never point that variable at application or study data.
The test creates fresh fixture databases, does not drop existing databases, and
expects a fresh/compatible disposable research schema. Stop only the dedicated
verification container when finished; its `--rm` lifecycle removes its disposable
container state. This is test cleanup, not application backup/recovery. The task-created verification
container was stopped successfully after the final passing check; existing containers
were not stopped.

### Existing dimension-constraint regression

`backend/tests/unit/test_text_embeddings.py::test_dimension_constraint_and_atomic_rollback`
still fails before its expected `IntegrityError`. At ORM flush,
`sqlalchemy.sql.type_api.TypeEngine.compare_values` evaluates `x == y` where the new
value is a two-element Python list and the loaded pgvector value is a 384-element
NumPy array. NumPy raises:

```text
ValueError: operands could not be broadcast together with shapes (384,) (2,)
```

The database statement is never issued. Correcting the mapped vector type would
alter the protected core model/type contract; changing the existing test could
hide this behavior. Both were left unchanged. The additional disposable PostgreSQL
SQL-level test independently verifies dimension constraint enforcement and atomic
savepoint rollback without weakening or replacing the original regression test.

## Limits and remaining validation

- No interactive macOS GUI session or real model weights were exercised. Tests
  verify operation routing, registry coverage and adapters; they do not establish
  native Tk usability, GPU availability, tokenizer/model quality or calibration.
- The PostgreSQL fixture uses actual PostgreSQL semantics with core-like fixture
  tables, not a restored production database or the whole protected migration chain.
  Cloud proxy identities, real account permissions, concurrency across multiple
  extraction workers and managed-service backup restoration need environment checks.
- Extraction currently materializes source families in memory; there is no streaming
  or incremental multi-transaction resume. Interrupted attempts remain invalid and
  require explicit abandonment/retry. Very large selections need careful sizing.
- Research extraction/enrichment/model operations use background workers and fresh
  connections. The reused annotation editor still performs its short loads/saves
  synchronously, as the existing editor does; large editor startup/save latency has
  not been measured. Classification cancellation checks existing progress/checkpoint boundaries;
  per-source safe cancellation/resume is implemented for embedding generation.
- Existing classifier checkpoint files are not resumed by this adapter; retry with
  a fresh directory. No running operation should be force-killed to simulate a
  successful completion. Run starts and terminal events remain separate artifacts.
- Portable observed-source exports use the original UUID/provenance contract;
  research-only synthetic text cannot be sent through that original format.
  Research direct embedding execution supports explicitly selected synthetic text.
- Classification releases support caption input only. Selected numeric enrichment
  is frozen as scenario provenance, not a hidden classifier input. Additional
  feature types require declared input/release/execution adapters and tests.
- Historical guide bytes were not stored by CORE. Extraction captures the available
  guide with its hash and limitation, without claiming historical byte equivalence.
- Copied policy/dimension coverage is explicit; reference eligibility/conflicts are
  explicit for the current Topic/Purpose classifier. Full five-dimension predictive
  evaluation, universal policy translation and independent adjudicator authentication
  are not implemented.
- No AI enrichment provider is configured, no paid calls occur, and there is no
  fabricated provider result. Deterministic fixed-prior simulation is available.
- Query vectors must be supplied with compatible encoder/query preprocessing; vector
  dimensions alone cannot prove their origin. No speculative ranking accuracy is
  calculated without judgments. Unjudged retrieval metrics are withheld.
- Explicit final Test action is audited, but exported answers/external tuning remain
  outside tool enforcement. AI-assisted references are not independent human truth.
- Full PostgreSQL backup/restore, release import and core annotation restoration
  are not implemented or claimed tested. Use separate database backups and rehearse
  restoration into a new disposable target through normal DBA/provider tooling.

# Named dataset console update — 15 October 2026

This section supersedes earlier descriptions of the normal UI and their test totals.
The old technical workbench is retained as Advanced; it is no longer the normal
workflow. Branch and commit remain `Mohit_ML_BrandBridge` /
`7a10cc4bcb8fdfc164dd9b9ef118a6dc4b1be70f`. At the start of this update the working
tree already contained modified root/console/annotation documentation/tool files
and untracked review/research files from prior work. They were extended within the
authorized scope, not reset. No branch switch, commit or push occurred.

## What changed in this update

- `tools/brandbridge_console/__main__.py`: preserved launch command opens the simple
  dataset interface; `--advanced` retains the original console and `--check` remains.
- `research_workspace/ui.py`, `desktop.py`, `presentation.py`: three main sections,
  named table selections, connection/read/write context, worker-owned connections,
  concise progress and Advanced tools. Scrollable tabs keep forms accessible on
  laptop screens; original raw UI is retained in `technical_ui.py`.
- `dataset_views.py`, `model_views.py`, `retrieval_view.py`: seven shallow dataset
  tabs; form-based extraction, inspection/review/enrichment, versions/splits, model
  preview/run, Development comparisons, judged retrieval, configuration/candidate
  export/import and bound classification notebooks. UUIDs are internal selections.
- `task_import.py`: exact task-frozen caption import, source changes/deletions,
  scoped histories/policies and separate cross-task exposure context. No task history
  merge or substitution of current captions. Hash mismatch blocks copying.
- `core_read.py`: supported account/caption filters, validated dates/filter keys,
  friendly creator context and bulk embedding/configuration/chunk/run reads instead
  of per-job queries. This remains a read-only source adapter.
- `datasets.py`: existing collections exposed in place; pure reference/split previews,
  named fixed versions, grouping/coverage and strict comparison scopes.
- `candidates.py`: immutable configuration/candidate manifests, runtime/cache/code
  metadata, known artifact hashes, evidence validation, truthful external-weight
  declarations and new derived Development thresholds using saved scores.
- `classification_contract.py`: adapts unordered JSONB objects to the existing
  classifier's registered vocabulary order. PostgreSQL integration found this issue;
  descriptions/label meanings/core classifier code remain unchanged.
- `retrieval_service.py`, `classification_portable.py`: query encoding against exact
  configurations and input scopes, coverage-aware judgments, research-bound Colab
  export/import reusing existing classifier validation. No remote execution occurs
  during tests.
- `models.py`: fixed-version/partition embedding scope, exact saved-settings checks,
  copied-result reuse without encoder weights when complete, and recorded input
  scope on new runs. Version descriptions and artifact directories are retained.
- `annotations.py`: cached editor decision loading avoids one database read per
  displayed post; saves still refresh and use locked revision checks. Imported/cross-
  task AI exposure remains known. Imported decisions are not rewritten.
- `enrichment.py`: configurable validated fixed-prior parameters; preview/save remains
  deterministic and non-overwriting. `releases.py` records required-dimension/filter
  requirements and exports readable names separately from immutable manifests.
- `storage.py`: verifies each snapshot on explicit load; repeated checkpoint writes
  check sealed state/hash without repeatedly decoding the full vector snapshot in
  the same service operation. PostgreSQL immutability guards remain the boundary.
  No new table or schema migration was introduced.
- `operations.py`, `connections.py`: shared CLI/service routing, additional dataset
  actions and engine cleanup on partial connection configuration errors.
- `dataset_demo.py`, `tests/test_datasets.py`, `tests/test_desktop.py`, extended
  `tests/test_postgresql.py`: task-to-candidate fixture demonstration and regression
  coverage, including real PostgreSQL JSONB behavior and native Tk construction.
- Root/console/research READMEs: beginner walkthrough, Advanced reference, ownership,
  extension examples and training/deployment boundaries.

## Preserved data and protected ownership

No existing database was reset, migrated or deleted. Collection
`869bf7d0-bb97-41e8-be2a-69422549c352` was not opened/altered by implementation/tests.
The dataset list reads existing collection metadata in place; compatible completed
snapshots use their original IDs. Incomplete attempts explain recovery/retry;
unsupported formats explain Advanced inspection. No duplication is required to
change the user-facing term from collection to dataset.

No edits were made to backend core models/schema definitions, existing Alembic
files/chain, frontend, backend APIs/auth/marketplace/social code or application
DATABASE_URL behavior. New storage continues using the existing research tables
and immutable artifact kinds. There are no research-to-core writes or deployment
operations. The existing core vector ORM regression and its test remain unchanged.

## Checks performed

- Headless workspace/console regressions: **55 passing** at the current checkpoint;
  native GUI and two PostgreSQL tests are opt-in and skipped in that invocation.
  Tests include task history/frozen caption preservation, changed/deleted sources,
  filter extraction, no CORE mutations, independent research use, existing IDs,
  version immutability, explicit reference masks/groups, parameter non-overwrite,
  mixed vector widths, encoder-free copied reuse, derived-score comparisons,
  candidate/manifest round trips, false trained-weight rejection, judged retrieval,
  bound Colab result import, JSONB vocabulary adaptation and interrupted states.
- Actual native Tk smoke test: **1 passed**, using withdrawn windows and disposable
  fixtures, constructing all three sections/seven tabs with fixture runs/candidates.
  This is a real widget construction check, not a manual usability acceptance test.
- Actual disposable PostgreSQL integration: **2 passed**. New separate fixture
  databases verify read-only repeatable-read extraction, immutability/revision guards,
  vector CHECK/rollback, task caption/history imports, JSONB classification ordering,
  fixed versions, evaluations and candidate export/import. Existing containers/DBs
  were not used as test targets.
- Existing annotation suite **37 passed**, policy suite **13 passed**, classifier
  core **8 passed**, classifier storage **12 passed**, classifier workspace **22
  passed**, dataset preparation **33 passed**, each module in its own process.
- Existing backend embedding/portable tests: **20 passed, 1 existing failure** in
  `test_dimension_constraint_and_atomic_rollback`. It still raises the previously
  documented NumPy/pgvector ORM comparison error before its expected database error.
  The protected model/test were not changed or weakened.
- Fixture demonstration completed in `/tmp/brandbridge-named-dataset-demo-1`, creating
  only new files, with exact task import, filtered copy, optional enrichment, fixed
  version, mocked Development baseline/derived run/comparison and candidate round trip.
- Real model weights, paid APIs, scraping and production-wide inference were not run.
  Model execution tests use injected encoders/classifiers and make no quality claims.

## Practical limits

Extraction still materializes selected source families in memory; it is not a
streaming warehouse. Cancellation is at safe query/source/classifier progress
boundaries; it does not instantly interrupt a running database statement or tensor
operation. Interrupted extraction/classification retries create a new attempt/folder;
embedding checkpoints resume through exact reuse.

The task browser's review count means items with a Saved decision, not independently
eligible labels in every dimension. Historical guide bytes cannot be recreated;
available guides and limitations are copied. Unavailable historical creator context
is explicit and missing grouping identity can block a split. The annotation editor
retains short synchronous save/load interactions; bulk startup loading is prepared
on the worker, and native smoke testing does not establish large-dataset responsiveness.

Reference/version forms support Topic/Purpose for the installed classifier. Fixed
model-input versions currently contain captions only; selected synthetic metrics
remain scenario provenance, not features or outcomes. Working embeddings additionally
support bio. Other task/feature adapters need explicit contracts and tests.

Portable pretrained configurations exclude large weights/tokenizers and are never
labeled self-contained. Training/fine-tuning, deployment, full database backup/restore
and core annotation restoration remain future work. Imported external manifests do
not create a newly validated local candidate or an authenticated benchmark.

Final combined verification after the readable report/UI changes:

```text
PYTHONPATH=backend:. BRANDBRIDGE_GUI_TEST=1 RESEARCH_TEST_ADMIN_URL=<disposable-only URL> \
  backend/.venv-embeddings/bin/python -m pytest \
  tools/research_workspace/tests tools/brandbridge_console/tests -q
58 passed in 8.02s
```

This combined result includes the 55 headless tests, one native Tk smoke test and
two actual PostgreSQL tests. The native check also renders the saved evaluation
summary and updates its comparison table. `compileall`, `git diff --check`, and
launcher `--help` checks passed. The dedicated test container was stopped after
verification; existing application containers were not stopped.
