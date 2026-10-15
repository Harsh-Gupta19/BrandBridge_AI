# Advanced research tooling reference

The normal console is now dataset-first. This document retains the technical service/JSON-operation reference. For normal use read [README.md](README.md).

The existing development console now groups the original facilities around CORE
and RESEARCH workflows. Run `python -m tools.brandbridge_console --advanced` as before, or
`python -m tools.research_workspace gui --advanced` to open just the research workspace. Original
annotation, classifier, dataset, ingestion and portable commands still work.
Those original facilities retain their original application connection behavior.
Use the explicitly named **Research:** launchers for the new isolated workflows.

## First setup on a Mac

1. Open Terminal in the repository root. Activate the environment you already use:
   `source backend/.venv-embeddings/bin/activate` (substitute your environment).
2. Check Tk with `python -m tkinter`. If unavailable, use a Python installation
   with matching Tk support. No web frontend or extra framework is required.
3. Use the existing SQLAlchemy, psycopg and NumPy dependencies. Actual model runs
   additionally need the repository's embedding/classifier dependencies and cached
   weights. Merely browsing, extracting, or copying vectors loads no weights.
4. Provision a **different database** for research using your normal PostgreSQL
   administrator/provider workflow. Either role may be local or remote. No service,
   database, extension or core migration is automatically provisioned by this tool.
5. Copy `tools/research_workspace/connections.example.json` to
   `.local/research/connections.json`. Change friendly names/environment-variable
   names if desired. Set the referenced environment variables in your shell or
   secure launch environment to your own PostgreSQL URLs. Never paste URLs into
   requests, captions, screenshots or exports. The connection file contains names
   and environment-variable references, not passwords. Production `DATABASE_URL`
   defaults are deliberately not consulted. Shell environment variables are used;
   this separate tooling does not implicitly load a different project's `.env`.
6. Run `python -m tools.research_workspace connections`. Check role identities.
   Then run `python -m tools.research_workspace setup` **explicitly**. Setup checks
   both role identities, creates only `research` metadata and guards in RESEARCH,
   and records schema version 1 in `research.schema_versions`. It never invokes
   backend Alembic. Unknown research versions are rejected. Launching the console
   alone does not set up any tables.
7. Launch the console. The new workspace uses an operation tree and editable JSON
   parameters with read/write targets above each action. Results contain IDs for
   subsequent actions. **Load request** reopens saved JSON; **Save result** preserves
   a preview/report. This is a functional operator workbench, not a form for
   arbitrary SQL. All operations also have CLI equivalents.

Optional `--connections /path/connections.json` or
`BRANDBRIDGE_WORKSPACES_FILE` selects another names-only connection file.
Research-only operations resolve only RESEARCH, so collections remain usable with
CORE unavailable. Extraction/setup require both roles. Known identical targets are
rejected independent of username. PostgreSQL cluster identifier plus database
name/OID detects aliases when permitted. Otherwise server address/port/name/OID is
best effort: different proxies may evade detection. Review the reported identity
strength; this is not a guarantee across every cloud proxy or restored cluster.
Use a read-only database account for CORE as an additional operational boundary.

## Architecture and ownership

```text
Original console and facilities ── existing application connections (unchanged)
             │
             └─ Research operation registry / CLI / Tk worker
                    ├─ named CORE → read-only repeatable-read CoreReader
                    └─ named RESEARCH → research schema only
                          collections: extracting / completed / failed snapshots
                          records: immutable versioned additions and releases
                          schema_versions + research-only PostgreSQL guards
```

| Package/file | Responsibility |
| --- | --- |
| connections.py | Explicit role engines, names, independent-database identity |
| core_read.py | Reflected source whitelist, consistent extraction, reports |
| storage.py / guards.py | Separate schema, version setup, hashes, append guards |
| completeness.py | Missingness, source details, selected synthetic alternatives, CSV/JSON |
| enrichment.py | Fixed-prior seeded numeric simulation; separate synthetic text |
| annotations.py | Existing annotation editor contract; research-only versions |
| models.py / vectors.py | Catalogue, existing encoders/classifier, integrity/reuse/retrieval |
| portable.py | Existing portable format; research-bound export/import |
| releases.py | Existing grouping/split logic; exact frozen values and separated answers |
| evaluation.py | Existing classification metrics, judged retrieval, comparison/test audit |
| operations.py / ui.py / __main__.py | Shared declared routing and connected console/CLI |
| fixtures.py / demo.py / tests/ | New disposable data and mocked inference |

There is no second application schema or research copy of the core ORM. Snapshots
and additions are canonical JSON/JSONB artifacts in the `research` schema, rather
than migrations to team tables. PostgreSQL append guards forbid changing completed
collections and any record; new data creates a new artifact/version. Artifact hashes
are validated on reads. Database administrators can disable guards; hashes do not
authenticate the author. JSON snapshot extraction currently materializes selected
families in memory and filters posts in Python: use bounded selections for large
studies. It is not a streaming warehouse extractor.

## Extraction and included data

Choose **Core data → Research: Core data**, or operation `core_preview`. Example:

```json
{"filters":{"creator":"alice","platform":"INSTAGRAM","media_type":"REEL",
 "date_from":"2026-01-01","date_to":"2026-10-15","nonempty":true},
 "include_embeddings":true,"embedding_configs":null}
```

Supported filters also include `creator_ids` and `post_ids` lists. Platform/format
values must match the stored enums. Empty lists mean no identity filter; use an
explicit nonempty selection for selected-ID extraction. Preview returns counts,
completeness, available embedding configurations and a freshness hash. For `extract`,
use the same filter/options plus `name`, `operator` and optionally `preview_hash`.
The hash includes annotations/configurations/vectors and ignores only extraction
clock fields. A changed preview fails safely; preview again before retrying.
Extraction itself reads **one repeatable-read, read-only transaction** across every
source family, then atomically seals the result in RESEARCH. It does not require
holding a core transaction open while a person reviews the preview.

Included source families are selected creator profiles, their accounts, selected
posts, accounts' metric snapshots (with observation/window dates), and known
collaborative creator dependencies. Creator text/location/taxonomy/audience fields,
account external identities/handles/profile URLs, exact captions/transcripts,
publication times, numeric metric JSON and source provenance are included when
present. Stable ingestion keys, source file/batch hash, field evidence, missing-field
metadata and observation times are retained through nested whitelists.

Excluded: users/user roles, login/email/password records, OAuth/token ciphertext,
scopes, provider credentials, brand/customer/campaign/proposal/collaboration/wall
records, raw ingestion ZIPs, raw profile/media dumps, unrelated ingestion batches,
and derived commercial-detection targets. Import provenance is not an authentication
backup. Available legacy fixed-width creator representations are not copied; this
adapter supports the actual `embedding_configurations/jobs/runs/text_embeddings`
caption/bio family and reports absent embedding tables.

Relevant annotation tasks/items/suggestions/exposures/latest decisions/revision
history are copied independently, with original IDs, text/hash, schema, provenance,
evidence, subject/brand payloads and reviewer status. Core did not historically
persist exact guide bytes for every round: the available guide is captured/hashed
at extraction and explicitly labeled with that limitation. No historical policy
is upgraded or validated against a new policy in place.

Default extraction includes available vectors for selected caption/bio sources.
`include_embeddings:false` omits them; `embedding_configs:["uuid", ...]` selects
configurations (an empty list selects none). Only matching source jobs/chunks and
related configuration/run provenance are copied. Original run counts remain marked
as full original-run totals. Chunk text/offsets, coverage, hash, resolved revision,
fingerprint, processing settings, dimension, finite values and normalization are
verified. Partial/stale/unverifiable results remain visible with reasons and cannot
be reused. No weights are downloaded to copy or search stored vectors.

Original IDs are retained. Research identity mappings are namespaced by source
identity and entity kind and owned by the collection; the complete identity is
`(source_database_identity, collection_id, entity_kind, mapped_id)`. A naked original
ID is not globally unique. Known shared platform/external IDs and collaborative
creator IDs survive selection; handles never establish identity. Duplicate-caption
and collaborator grouping uses the existing dataset code.

Failed attempts remain FAILED; process crashes can leave EXTRACTING. Neither opens
as a valid collection. After confirming the original worker stopped, use
`extraction_abandon` with `identifier`/`operator`, then retry extraction into a new
collection. This is restart-safe, not an incremental cross-transaction extraction
resume. No existing collection is deleted or reset.

## Inspect, enrich and annotate

Use `collections`, then `inspect` with `collection`. Use `core_detail` with filters for read-only CORE entities. Use `detail` with collection,
`entity` (`creators`, `accounts`, `posts`, `metrics`) and original `id` to inspect
exact copied fields. `completeness_export` writes CSV and JSON. NULL, blank, empty
collections, observed zero, absent fields and absent related rows are distinct.
`observed_caption` preserves NULL while `caption` is the original editor-compatible
text view (NULL becomes empty only in that view). No applicability rule is guessed.
Metric dates remain in detail records. Missing model outputs mean not generated.

Zero synthetic data is fully supported. `enrichment_preview` accepts collection,
seed, generator and optional simulated date. Review the returned proposal, then
`enrichment_save` accepts `collection`, `proposed` (the whole reviewed object), and
`operator`. It recomputes before saving. Select an exact enrichment ID in `inspect`
or `release_preview`; none is selected automatically.

`post_engagement_v1` jointly simulates missing `metrics_json.like_count` and
`comments_count` using a seeded lognormal fixed prior and a bounded comment fraction.
Counts stay nonnegative and comments do not exceed simulated/observed likes.
Observed values, including zero, remain unchanged. Invalid existing observations
are reported/skipped. These assumptions simulate scenarios; they do not recover
actual creator performance. No data fitting or held-out fitting occurs. Numeric
simulation does not change caption hashes/labels. An AI provider is deliberately
unconfigured; no external service is called and no fake provider response exists.

`synthetic_text` creates a new `research:` post identity for a known collection
creator, with explicit assumptions; it inherits no annotations. For research review,
put `collection`, `reviewer`, and optionally `synthetic_ids` (artifact IDs) in the
request editor and click **Open research annotation**. This reuses the actual editor
with `ResearchEditorStore`; the window shows RESEARCH/name/collection/write target.
Copied core reviews remain a separate provenance source; editing starts a separate
research review. Review status, current policy validation and suggestion exposure
are preserved. Concurrent saves use optimistic revision checks under the research
artifact lock. No research annotation can call the core saver. For real CORE edits,
use the original core annotation launcher and its original configured connection.

`reference` freezes selected research annotation IDs plus eligible copied reviews.
Modes are `independent_human`, `ai_assisted_human`, or `all_saved` (exploratory).
The existing conflict/confirmation/hash/schema eligibility rules are reused.
Missing/unresolved dimensions are never negatives; AI-assisted references remain
AI-assisted. Research decisions supersede that reviewer's copied decisions only
when their exact version is selected. Reference exclusions are reported per
Topic/Purpose dimension; the existing editor still supports all five dimensions.
The completeness summary shows copied per-policy decision states and AI counts;
inspect annotation artifacts/reference coverage for research conflicts and exclusions.

## Models, configurations and inference

`catalogue` shows exact installed adapter IDs, code, capabilities, saved immutable
configurations and run events. Snapshot cache directories are evidence of cache
presence, not complete weights or working hardware. The actual loader validates
weights/device availability. Supported encoders: `BAAI/bge-small-en-v1.5` (384),
`intfloat/multilingual-e5-small` (384), `Qwen/Qwen3-Embedding-0.6B` (native 1024,
optional reduced dimensions). mDeBERTa is
`MoritzLaurer/mDeBERTa-v3-base-mnli-xnli`, **Topic/Purpose only**.

`model_preview` previews source hashes, supported fields, available vectors and local model capabilities without weights.

`embeddings` accepts collection, model key (`bge`/`e5`/`qwen`), fields (`caption`,
`bio`), operator, revision and optional device/dimensions and explicit `synthetic_ids`. Offline is the default;
explicit `offline:false` is the operator's decision to permit a future download,
not something setup/tests do. The existing encoder and chunker supply resolved
revision, prefixes, token limits, no-overlap original substrings and normalization.
Exact settings/source/configuration/chunk completeness govern reuse. Every completed
source is an immutable checkpoint; cancellation leaves those checkpoints usable,
and repeating the operation resumes by skipping compatible sources. A run has a
DRAFT start event plus a completed/failed terminal event linked by parent ID; the
start event is never rewritten. `artifacts` shows these events and additions.

`retrieve` accepts collection, configuration fingerprint, an explicit finite unit
`query_vector` and top_k. It performs deterministic best-chunk-per-source dot-product
search without encoder loading. Query generation must use the exact encoder/query
prefix or Qwen instruction from the stored configuration; this API intentionally
does not infer a vector's model from its dimensions.

`classify` accepts a frozen release ID, partition, operator, fresh output directory,
optional device/revision/thresholds. It uses only whitelisted captions and frozen
label descriptions. Weights must already be cached; this adapter always uses offline
loading. Resolved revisions and thresholds are saved independently from run events.
The existing NLI implementation/windows/scores are reused; no core prediction saver
is called. Classification currently retries in a fresh directory after interruption;
it does not claim checkpoint resume for the existing append-only classifier file.

### Portable embeddings

Use `portable_export` (collection/path/operator/fields) for actual UUID-backed
observed sources. Its source bundle works with the original offline portable
runtime (`app.ml.embedding_portable infer`); preserve `research_binding` in the
source file. Run the existing runtime with an explicit model/revision/device and
its normal offline option. Transfer files manually as before. The portable runtime
still requires supported provenance and UUID source identities; `research:` synthetic
text is not supported by this export adapter.

Use `portable_import` with collection, bundle_path, returned directory and operator.
Default `commit:false` validates without writing vectors. After review, repeat with
`commit:true`; the adapter revalidates all settings, memberships, hashes and target
binding, then inserts **one atomic research addition**. It never invokes the core
portable importer. Different collection/source/export bindings are rejected, and
repeating an identical import reuses the artifact. Copied/imported/generated vectors
participate in the same retrieval/reuse checks.

## Freeze releases, export and evaluate

1. Freeze a `reference` with explicit eligible review versions/mode.
2. Run `release_preview` with collection/reference ID, optional enrichment IDs,
   seed (42 default), ratios (0.7/0.15/0.15 default), selected post IDs if desired,
   and `input_fields:["caption"]`. Classification releases intentionally reject
   unsupported input fields; synthetic numeric alternatives are preserved as
   selected scenario artifacts, not silently turned into classifier features.
3. Review exact source inputs, dimension coverage, group membership, seed/ratios,
   rare-label/leakage warnings and balance deviations. The existing connected
   greedy allocator groups creator/shared-post/normalized duplicate components.
4. Run `release_freeze` with the entire `proposed` preview and operator. It
   recomputes and rejects stale or modified proposals. Updates require new releases.
5. Run `classify` on Development. Run `classification_evaluate` with release and
   prediction IDs. Comparisons require the same release and partition, use a common
   exact post/hash/dimension intersection, report coverage changes/missing references,
   and save configurations and reference identity with the metrics.
6. Use Development for threshold/model selection. Final Test evaluation requires
   `final_test:true`; a separate test-use audit records the explicit action. This
   procedural record cannot prevent external leakage or viewing exported answers.
7. `release_export` writes a **new** directory containing manifest/hashes, exact
   source snapshot/provenance, selected additions/reference/policies/guide,
   split assignments, `model_inputs/`, separate `references/` with masks, and
   intentionally supervised Train inputs. Only `model_inputs/` goes to inference.
   A failed export may leave a partial local directory; retry into a new directory.

Classification metrics reuse micro P/R/F1, supported-label macro F1, per-label
support, exact-set accuracy and missed/extra labels. Completeness and synthetic
validation stay separate. `retrieval_evaluate` takes ranked hits and explicit
nonnegative integer relevance grades: unjudged items stay unknown and withhold
metrics, precision uses the reported effective k, Recall requires an exhaustive
relevant count, and graded nDCG requires exhaustive candidate grades. Ties use
score then stable source identity; duplicate ranked sources are rejected. No
speculative ranking-accuracy metric is implemented.

## Reproducible fixture demonstration and verification

```bash
# Always choose a NEW directory. No configured CORE/RESEARCH URL is used.
python -m tools.research_workspace.demo /tmp/brandbridge-study-demo
python -m pytest tools/research_workspace/tests tools/brandbridge_console/tests -q
```

The documented demo creates new SQLite fixture files with core-like tables,
annotation schemas/decisions and available vectors; extracts; disconnects CORE;
inspects; freezes a zero-enrichment release; saves optional seeded enrichment and
a second release; writes a research-only annotation draft; executes a contract-valid
mock classifier; freezes/evaluates split inputs; and exports a self-contained release.
`demo-report.json` contains IDs, inspection, annotations, retrieval and metrics.
Mock results verify storage/integrity contracts, **not real model quality**.
See [VERIFICATION.md](VERIFICATION.md) for actual tests, PostgreSQL evidence and gaps.

## Extensions

Add declarative model capabilities to `models.CATALOGUE` and a loader adapter to
the existing embedding registry (for a future supported encoder) or a research-local
execution adapter (for another task). A model entry declares task/input/output
schemas, exact ID, dimensions/runtime/code. Keep loading separate from cataloguing;
never import a model to render a screen. Return immutable resolved settings, then
store `configuration` and run events separately. Example configuration save:

```python
store.add(collection, 'configuration',
          {'model': 'my-local-adapter', 'revision': resolved_sha,
           'inputs': ['caption'], 'thresholds': {'Topic': 0.6}}, operator)
```

Supported inputs must first be registered in `models.FIELDS` with entity/type and
leakage meaning, then explicitly extracted in `source_texts`; a registry label
alone must not serialize arbitrary rows. Add corresponding release input freezing
and tests before allowing a new feature into evaluated experiments. Example entry:
`'transcript': {'type':'text','entity':'posts','target_leakage':False}`.

Add a generator capability/schema in `enrichment.GENERATORS`, implement its explicit
preview dispatch and deterministic validation, then reuse preview/review/save.
For example, `account_followers_v1` must declare integer/nonnegative constraints,
seed/parameters/observation-date semantics and its fitting scope. Never fit on Test;
a learned generator needs an explicit training-membership fingerprint and separate
simulated-scenario reporting. No universal nullable-field filler is provided.

Add an evaluator declaration to `evaluation.EVALUATORS` and its typed handler in
`operations.OPERATIONS`/`execute`. Example: a graded retrieval evaluator must require
judgments and define unjudged/tie semantics before returning metrics. The generic
operation tree automatically renders new declarations/examples; ordinary additions
do not require new Tk screens. Add contract and incompatibility tests with fixtures.

## Backups and recovery limits

Release export is reproducible research evidence, **not a complete database backup**.
Annotation JSON/suggestion import is not restoration of original tasks/history.
No full backup/restore application feature or verified production restore is claimed.
Use your PostgreSQL provider's backup mechanism or PostgreSQL `pg_dump`/`pg_restore`
for separate CORE and RESEARCH backups, keeping passwords in the provider's secure
connection mechanisms rather than command history. Research-only dump example:
`pg_dump --dbname=research_service --schema=research --format=custom --file=research.dump`
where `research_service` is a separately configured libpq service name. Restrict
artifact access because snapshots contain collected text/reviewer provenance.

Restore into a **new disposable database first**, preserve source IDs/policies and
verify counts/hashes/guards before use. An external DBA-managed restore can require
matching schema owner/privileges. No importer for release exports or annotation
history is implemented here. Do not delete/reset existing data to test recovery.

### Mixed vector dimensions

A collection can store multiple embedding widths simultaneously, including different
widths for the same caption. Width belongs to the immutable model configuration;
every vector must match that configuration. Research JSONB artifacts impose no
single collection-wide vector width. Existing CORE `text_embeddings` already uses
an unconstrained-width pgvector `Vector()` column, with per-row/configuration
checks; no core schema change is needed. The current CORE configuration constraint
permits 1–16000 dimensions. Installed model adapters still enforce their own supported
output widths: storage support does not make an encoder produce arbitrary widths.

Retrieval selects one exact configuration and requires its query width. Vectors
from different configurations are not combined, padded or truncated for comparison.
Even two models with the same width do not automatically share a vector space.
Fixture regression tests persist 384-, 768-, 1024- and 1536-dimensional vectors
together and verify configuration-specific retrieval and mismatch rejection.

### Missing connection configuration on first launch

The default file is resolved relative to the repository root, regardless of the
console launch directory. If it is missing, the workspace now displays its exact
path and setup instructions. Copy the names-only example there, set the referenced
environment variables in the launching shell, and restart the console. A missing
file or variable does not indicate a schema error and does not contact a database.

## Dataset-first service extensions

Normal screens use `Datasets`, `task_import` and `candidates` services, plus the
existing operation registry. `desktop.py` owns worker/connection lifecycle;
`dataset_views.py`, `model_views.py`, `retrieval_view.py` contain focused form handlers.
`technical_ui.py` retains the old raw workbench behind `--advanced`.

### Add a model adapter

Declare the exact model, task, input fields and code location in `models.CATALOGUE`.
Embedding adapters continue using `backend/app/ml/embedding_models/registry.py` and
its settings/chunk contracts; actual new encoders need their loader and dependency
checks, not just a label. The form's model list is registry-generated. A new task
needs a callable research execution adapter, preview/output schemas and tests; do
not imply that a classification entry can use an embedding execution path. Future
training belongs behind a separate training service with checkpoint/tokenizer/label
mapping/split provenance. No current adapter trains weights.

### Add a saved configuration

Use `candidates.save(store, dataset, completed_run, name, notes, operator)` rather
than editing a prior run. A candidate additionally requires matching evaluation
and exact recorded inputs. `candidates.export/import_manifest` preserves canonical
hashes and pretrained/external-weight declarations. Configurations loaded into forms
are checked against execution settings; a mismatch requires choosing New settings.
Labels and notes use `Datasets.label`, never updates to the benchmark artifact.

### Add an evaluator

Register capability/required reference types in `evaluation.EVALUATORS`, add a typed
research-only service and operation, and test its coverage/intersection semantics.
For example a graded retrieval evaluator must require an exhaustive candidate-grade
reference for ideal DCG; sparse judgments cannot become complete ground truth.
Classification reuses `tools.caption_classifier.evaluation.measures`. The research
`classification_contract` adapter restores registered label-key order after JSONB
round trips without changing descriptions, hashes or the core classifier contract.

### Add a synthetic generator

Add its supported entity/fields/type/assumptions to `enrichment.GENERATORS` and its
explicit preview/validation dispatch. Current engagement parameters are fixed-prior
log mean, log sigma and comment fraction, all validated and frozen with seed.
A future fitted generator must accept a specific Train membership/hash and record
fitting scope; do not fit from the entire dataset or held-out partitions. Saving
recomputes a reviewed proposal, keeps observed values unchanged, and appends a named
artifact. Extend controls for new parameter schemas rather than enabling arbitrary
nullable-column filling.

### CLI access to the same services

`python -m tools.research_workspace --help` lists task listing/preview/import,
named version previews/saves, candidate save/export/import, threshold derivation,
retrieval query/judgments and bound classification notebook export/import operations.
Technical CLI requests use documented JSON schemas from `operations.OPERATIONS`;
normal desktop users do not need them. Research-only operations resolve only the
RESEARCH role. CORE selection uses the same repeatable-read read-only adapter.
