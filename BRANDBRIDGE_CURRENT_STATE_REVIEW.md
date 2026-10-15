# BrandBridge current-state review

**Audit date:** 15 October 2026. **Scope:** repository implementation and targeted synthetic checks, read-only except this report. Pagination depends on the Markdown renderer; the eight sections below target approximately 6–10 printed pages. No application changes, branch changes, commits, migrations, production database writes, scraping, model downloads or paid-service calls were performed. No database rows, personal records, environment-file contents, credentials or connection strings are reproduced.

## 1. Repository snapshot and verification boundary

- Branch: **`Mohit_ML_BrandBridge`**.
- Latest commit: **`7a10cc4bcb8fdfc164dd9b9ef118a6dc4b1be70f`**, dated 2026-10-15, **“Changes to link annotation to classifier splits”**.
- At audit start, `git status --short` and the nonignored untracked-file listing were empty. Thus the inspected dataset, classifier, split and cross-task annotation functionality is committed at this snapshot, not merely an untracked prototype. This review file is the only intended new working-tree file.
- Ignored source snapshots exist under `.local/classification-install-backups/`. They are historical installer backups, not active console entry points. An ignored-source filename scan, excluding environments, dependency caches and backup trees, found no additional Python/notebook implementation to treat as active. These snapshots are not an annotation database backup.
- Instructions inspected: root `AGENTS.md` and `frontend/AGENTS.md`; relevant README files were cross-checked against actual functions, models, migrations and route wiring. The root README is substantially behind implementation: its “foundation only” descriptions should not override the evidence below.

**Checks actually executed using existing dependencies:**

| Check | Current result | What it establishes |
|---|---:|---|
| `tools.annotation_facility.tests` | 37 passed | Synthetic annotation, evidence, provenance, revision and cross-task selection contracts |
| Classifier portable/storage/workspace unittest suites | 42 passed | Input/result validation, synthetic prediction storage, references and comparisons |
| `tools.dataset_preparation.tests` | 33 passed | Grouping, split persistence, stale previews, safe exports and partition inference/evaluation |
| Console unittest discovery | 18 passed | Registry, subprocess/history handling and saved-split runner registration |
| Offline backend migration-contract pytest | 1 passed | Linear migration graph and PostgreSQL SQL generation, not application of migrations |
| Portable embeddings, text embeddings and bulk ingestion selected pytest suites | 28 passed, **1 failed** | Synthetic contracts; failure described below |

Counts overlap through inherited test fixtures; they are not a unique-test total. Tests used temporary fixtures, with bytecode/cache writing disabled where applicable. The embedding checks used the existing embeddings interpreter, with installed Conda pytest packages added to its import path; no packages were installed. Failure: `backend/tests/unit/test_text_embeddings.py::test_dimension_constraint_and_atomic_rollback` raises NumPy shape-comparison `ValueError` for `(384,)` versus `(2,)` in SQLAlchemy before the expected `IntegrityError`. This does not demonstrate working live PostgreSQL constraint enforcement.

**Not verified in this audit:** current database contents or `alembic_version`, a live PostgreSQL upgrade/restore or concurrency run, native Mac Tk interaction, real model inference/accuracy, browser scraping, OAuth provider behavior, frontend build/tests, cloud deployment, or completeness of cached model weights. Earlier conversation output and historical verification notes are not fresh database evidence. No claim below that a table exists implies that its migration is currently applied or populated.

## 2. Feature inventory and console connectivity

Status terms: **Connected** = implemented and wired to a reachable entry point; **Disconnected** = executable implementation without the relevant platform integration; **Partial** = some working pieces with missing workflow; **Planned** = placeholder/documentation. Execution evidence is separate from status.

| Feature | Status | Main files/functions | Console entry point | Database tables | Verification evidence |
|---|---|---|---|---|---|
| Instagram Playwright scraper | **Planned/documented only in this checkout; external implementation not verified** | `backend/app/ingestion/export_reader.py::read_export` consumes its exports; no Playwright implementation located in active source | None | None directly | Static source/import search found importer documentation, not a scraper |
| Creator ZIP ingestion and duplicate handling | **Connected** | `export_reader.read_export`, `services/ingestion_service.py::import_report`, `repositories/ingestion_repository.py::IngestionRepository` | Data ingestion → Open bulk importer | `ingestion_batches`, creator/account/post/metric tables | Targeted synthetic ingestion checks passed; no live import performed |
| Development console | **Connected** | `tools/brandbridge_console/registry.py::facilities`, `ui.py::Console`, `history.py::History`, `supervisor.py::supervise` | `python -m tools.brandbridge_console` | Mainly filesystem history; delegates domain writes | 18 console tests passed; GUI not opened |
| BGE/E5/Qwen adapters | **Connected** | `backend/app/ml/embedding_models/{base,bge_small_en,multilingual_e5_small,qwen3_embedding_0_6b,registry}.py` | Embeddings generation/model inventory | `embedding_configurations` | Source inspection and fake-encoder tests; no weights loaded |
| Generation/resume/storage | **Connected** | `embedding_worker/worker.py::{run_model,claim_job,persist_source}`, `chunking.py::make_chunks` | Embeddings → Preview / Generate-resume / Read audits | `embedding_runs`, `embedding_jobs`, `text_embeddings` | Targeted contracts mostly pass; one dimension-test failure |
| Top-k semantic search/model comparison | **Connected** | `embedding_review/search.py::{retrieve,rank_hits}`, `reporting.py`, `metrics.py::evaluate` | Search and comparison → Search/compare configurations; Evaluate human judgments | Reads embedding/source tables; reports/judgments are files | Static plus synthetic embedding/retrieval checks; no real retrieval quality measured |
| Portable embeddings | **Connected** | `embedding_portable/{bundle,inference,database}.py::{export_sources,infer,import_results}`, `scripts/package_embedding_runtime.py` | Portable inference → export/package/infer/validate/import | Existing embedding tables on local import | Synthetic portable checks passed; remote GPU not used |
| Caption annotation and bulk confirmation | **Connected** | `tools/annotation_facility/{manager,editor,adapter,service,bulk_review}.py`; `Service.save`, `BulkSession.confirm` | Annotation → Open annotation facility | Six `annotation_*` tables | 37 tests passed; native GUI unverified |
| External AI annotation exchange | **Connected, manual exchange** | `Service.task_export`, `Service.import_suggestions`; `Manager.export_task/import_ai` | Export task for AI / Import AI suggestions | `annotation_suggestions`, exposures | Tests cover hashes, partial imports and policy validation; no automatic LLM annotator |
| Policy 2.0 | **Connected** | `labels.py::{SCHEMA,supported_schema,check_payload,validate}`, guides, subject catalogue | Annotation editor and task exports | Task schema and decision/suggestion JSONB | Policy/evidence tests pass; guides currently byte-identical across annotation/classifier copies |
| Frozen reference annotation versions | **Connected** | `tools/caption_classifier/datasets.py::{freeze_reference,reference_candidates}` | Datasets & evaluation → Open datasets and evaluation | `classification_reference_sets`, `classification_reference_labels` | Reference/version tests pass; actual locally named Reference_v1 not queried |
| Dataset creation and creator-separated splitting | **Connected** | `Datasets.create/freeze_database_selection/reviewed_selection`; `tools/dataset_preparation/{logic,service,gui}.py` | Datasets & evaluation → Prepare dataset and splits | Dataset/item, split/membership tables | 33 preparation tests pass; actual Dataset_01/Split_v1 not queried |
| mDeBERTa Topic/Purpose inference | **Connected** | `tools/caption_classifier/core.py::{prepare,token_windows,infer}`, `gui.py`, `split_runs.py::SplitRuns.inputs` | Classification → Open caption classification; Run model on saved split | `classification_experiment_*` | Mock inference/input tests pass; no real inference in audit |
| Classification evaluation/reports | **Connected** | `evaluation.py::{measures,Evaluations.compare}`, `split_runs.py::evaluation_report`, `core.py::reports` | Dataset comparisons or saved-split screen → Evaluate / Open report | `classification_comparisons` | Synthetic metrics, matching and partition tests pass |
| Authentication/web shell | **Connected; marketplace remains partial** | `services/auth_service.py::AuthService`, `api/v1/endpoints/auth.py`, `frontend/src/app/navigation.tsx` | Web routes, not desktop facilities | `users`, `user_roles`, profile tables | Static only during audit; frontend not executed |
| Social OAuth and collection utilities | **Partial; collectors not unified with ingestion** | `api/v1/endpoints/social_connect.py`; `integrations/social_oauth/{instagram,youtube,bluesky}.py`; standalone API collectors | Web social-connect routes; no desktop ingestion adapter | Collection routes save JSON bundles; no marketplace persistence demonstrated there | Static only; no provider contacted |
| Standalone API collectors / provider-neutral contracts | **Implemented but disconnected from the desktop data pipeline** | `integrations/instagram/instagram_api_all_fields.py`, `integrations/youtube/youtube_data_api_all_fields.py::main`, `integrations/bsky/bskydatacollector.py::search_creators`, `integrations/base.py::NormalisedMetrics` | No collector facility in the registry | No automatic ingestion mapping established | Static only; contract classes and collection code exist, but adapter modules are planned |
| Marketplace CRUD/recommendations, RAG, LangGraph, ranking training | **Planned at inspected business/endpoint layer** | `services/{campaign,creator,discovery,knowledge,collaboration}.py`, `ai/agents/match_graph.py`, `ai/rag/retriever.py`, `ml/features/builder.py`; placeholder endpoints | Some web paths exist but return planned-module responses | Schema exists for future workflows | Source/docstring/route inspection; do not confuse tables with implemented workflows |

**Complete facility registry:** `registry.py::facilities` declares **17** actions: importer; source preview; embedding generation; embedding audits; **disabled force regeneration**; semantic search/comparison; retrieval metrics; annotation; portable source export; runtime packaging; portable inference; rollback validation; committed portable import; classification workspace; dataset/reference/evaluation workspace; dataset preparation; saved-split classification. Overview, Models and code, and Run history are additional console pages (`ui.py`, `inspection.py`, `history.py`), not separate domain algorithms. The console does not automatically apply migrations. Portable commit has a matching prior-validation gate (`History.validated`, `portable_signature`, supervisor); desktop-window history is not a record of every annotation transaction.

## 3. Annotation policy, review provenance and reference semantics

**Authority:** executable vocabulary/validation is `tools/annotation_facility/labels.py`, especially `SCHEMA`, `supported_schema` (line 151), `validate` (71), and `check_payload` (288). Human guidance is `LABEL_GUIDE.txt`; `LABEL_GUIDE_v1.txt` is selected for legacy tasks by `guide_text`. `subject_catalog.json` supplies suggestions. `tools/caption_classifier/POLICY_2_0.txt` currently matches the active guide byte-for-byte; `core.DESCRIPTIONS` is a separate executable Topic/Purpose NLI description catalogue. Backup-directory guides are not authoritative.

| Dimension/state | Current allowed options |
|---|---|
| Topic | Beauty & personal care; Fashion & accessories; Food & beverages; Travel & hospitality; Fitness & wellness; Gadgets and Technology; Children Products; Personal life; Entertainment & arts; Other; Unable to determine |
| Subject | Caption-supported reusable custom tags; task-frozen suggested catalogue; Unable to determine. Not a closed exhaustive category list |
| Purpose | Tutorial/how-to; Review/evaluation; Recommendation; Comparison; Personal experience/story; Information/explanation; Entertainment; Showcase; Unable to determine |
| Disclosure, shown with expanded brand/commercial UI title | Brand praised; Brand mentioned neutrally; Brand criticized; Mixed brand evaluation; Paid advertisement/partnership disclosed; Gifted product disclosed; Affiliate relationship disclosed; No explicit commercial disclosure observed; Unclear; No explicit disclosure or brand mention observed; Unable to determine |
| Language | English; Hindi; Marathi; Tamil; Telugu; Malayalam; Kannada; Bengali; Gujarati; Punjabi; Other; Unable to determine |
| Assessability/status | Sufficient to label; Limited but partly labelable; Missing/unusable. Status: Saved, Draft, Skipped, Needs another look |

Positive labels require exact caption evidence with Python Unicode character offsets; language, unresolved and absence judgments have explicit exemptions. Brand records require written brand/handle evidence and one evaluation per brand. Paid/gifted/affiliate can coexist; absence/unclear combinations are constrained. Missing/unusable captions require empty labels, brands and evidence. These are caption-only judgments, not video inspection, truth verification or partnership verification (`labels.validate/check_payload`; `editor.collect`).

**Storage lifecycle:**

1. `Service.create_task` snapshots caption/source identities and the policy schema, including subject suggestions. `revised_policy_copy` creates a new task/items without transferring labels. Version 1.0 and 2.0 remain separate contracts.
2. `import_suggestions` validates a complete submitted batch transactionally, forces `Needs another look`, and stores versioned suggestions by normalized payload hash. It does **not** create human decisions.
3. Viewing/prefilling records reviewer exposure. `Service.exposed` checks exposure across tasks sharing source ID/hash; a new task does not erase known assistance. `Service.save` computes origin from exposure, validates revision expectations, writes the latest decision and appends history. `human_confirmed` is true only for Saved. Reviewer names are self-reported, not authenticated accounts.
4. `reference_candidates` accepts eligible Saved judgments per dimension, rejects unresolved/unanswered/stale/schema-incompatible/conflicting sets, and never substitutes missing labels with negatives. Independent, AI-assisted-human and exploratory all-origin modes are distinct; an explicit false confirmation flag is excluded from the first two. Legacy Saved external records lacking the flag can still qualify: this is a compatibility rule, not proof of independent human review.
5. `freeze_reference` stores labels, source-review snapshots, reviewer/revision provenance, options, coverage, hash and incrementing numeric version. **Reference_v1 is only a descriptive name until a row is frozen.** A frozen `ReferenceSet` is an application-level immutable snapshot with an ID/version/hash, not a view of current decisions. No current local row was independently inspected.

**Inconsistencies/limits:** the guide is read from disk at export time, rather than archived per task at creation; a same-version prose edit can change historical guidance without a schema change. Reference eligibility compares label names, not full guide semantics. Older saved decisions are not rewritten automatically. Classifier predicts only Topic/Purpose and skips only blank text; a human Missing/unusable judgment (including emoji-only text) is broader. “All matching annotation tasks” prevents the previous task-local lookup trap, but expands the potential conflict/policy-mixing surface; post IDs and hashes still must match. Evidence: `Service.task_export` 258; `labels.guide_text` 169; `Datasets.reviews_for_source` 149 and `reference_candidates` 204; classifier `core.infer` 147.

## 4. Can annotations survive database deletion?

**Verdict: partially supported for preserving annotation information; automated restoration of human annotation state is NOT IMPLEMENTED. A full-database restore is operationally possible in principle but UNVERIFIED here. Do not delete the database based on the existence of an “Export & backup” button.**

### Real export/import paths

| Existing action | Preserves | Important omissions/requirements |
|---|---|---|
| Manager → Export task for AI (`task_export`) | Task ID/name/type, frozen posts/item IDs, source/creator IDs, captions/hashes, available URL/platform/external-ID snapshots, policy schema/current guide, response template | No human decisions; no reconstruction/import action for the task itself |
| Manager → Export decisions / history (`export_reviews`) | Above plus complete decision JSON payloads, all reviewers, suggestion payloads/IDs, history payloads, exposure records | Not a relational dump. Task filters, task creation identity/time, suggestion batch/import-operator/import-time columns and some record primary keys are not serialized as original relational records |
| Editor → Export & backup (`EditorStore.export`) | `annotations.json` with the above; `confirmed_independent.json` whose reviews are restricted to Saved independent decisions | The restricted file still copies the other export sections; it is not a wholly independent-only archive. No automatic restore |
| Manager → Import AI suggestions (`import_suggestions`) | Validates labels, brand records/evidence, hashes and task policy; retains suggestion versions | Requires the existing matching task ID and source items/post IDs/hashes. Converts to suggestions, not restored human decisions/history |
| Classifier optional human-review JSON | Can freeze eligible labels/provenance into new reference sets using source ID/hash matching | Does not recreate annotation tasks, decisions, suggestion exposure or revision tables |

`export_reviews` deep-copies decision/history/suggestion payloads, so Policy 2.0 subjects, brand evaluations/evidence, labels, status, notes and available per-payload policy/origin/confirmation fields survive serialization. Policy schema and guide accompany the task. But omitted relational fields mean the export cannot reproduce the entire database audit graph exactly (`service.py` 550; `adapter.py::export`; `manager.py` 329–350). Suggestions remain separate from reviews in JSON, which is good; importing that reviews list as AI output would lose its meaning as restored human judgments.

**After fresh ingestion:** identical input identity keys can recreate the same imported creator/account/post UUIDs, but new annotation tasks use fresh UUIDs. Existing AI import requires the old exported task ID to exist; re-ingesting posts alone does not recreate it. No code remaps annotations by shortcode, URL, account identity or platform ID. Those fields are useful evidence for a future mapping tool, not a working restore feature. Merely changing `task_id` in JSON is not a supported restoration: status is normalized, imported data becomes suggestions, original reviewer/history/exposure identity is not reconstructed. Re-freezing external reviews for evaluation is a limited recovery option if dataset source IDs/hashes match; it is not annotation restoration.

**Deletion/cascades:** `annotation_task_items.source_id` and `creator_id` deliberately lack foreign keys to marketplace records, so deleting a creator/post does not automatically delete frozen annotation items. Deleting an annotation task cascades to items, suggestions, decisions/exposures, and decision history through the task/item/decision graph. `Exposure.suggestion_id` has a non-cascading reference that also constrains isolated suggestion deletion. Deleting/resetting the whole database or Docker data volume removes all these tables regardless. Embedding jobs do reference creators/posts with CASCADE, and vectors cascade with jobs (`annotation_facility/models.py`; `models/text_embedding.py`; `0012_annotation_facility.py`).

### Safe backup-and-restore validation procedure — NOT executed

1. Quiesce annotation/import/model writers. Inventory migration version, row counts and exact application revision; record no secrets in review artifacts.
2. Take a **full PostgreSQL custom-format backup** with normal PostgreSQL tooling, covering the entire schema/data and `alembic_version`; retain required pgvector extension/runtime versions and secure deployment-role setup separately. This is distinct from an annotation JSON export. Protect backups because they can contain personal data and authentication/provider material.
3. Separately export **every** annotation task's decisions/history and the source creator ZIPs; checksum archives and keep an independent secure copy. Save code/policy versions and split exports. Do not rely only on the independent-review subset.
4. Provision an isolated scratch PostgreSQL instance/database, never the application database. First verify the backup is readable, then restore the full archive there using appropriate compatible roles/extensions. Do not mix a pre-migrated schema with an archive restoring the same schema without an explicit plan.
5. In scratch only, compare table counts and all IDs, task policy schemas, caption/evidence hashes, reviewer decisions, statuses/origins/revisions, brand records, exposure links and frozen references/splits. Open representative tasks and re-export; compare normalized content, not only file sizes. Test revision checks and independent/assisted classification without altering the original.
6. In a **second disposable database**, separately test the weaker scenario “re-ingest original sources + annotation JSON only.” Verify deterministic IDs and quantify what cannot be restored. Current application lacks the necessary human-decision/task restore importer: treat this scenario as failed until one exists and is tested.
7. Approve any destructive maintenance only after a successful full restore rehearsal and retained verified backups. This audit executed neither deletion nor restoration.

## 5. Creator and other identifiers

| Identifier | Where generated | Tables using it | Processing role | Stable after fresh ingestion? |
|---|---|---|---|---|
| Imported `creator_id` | `export_reader.stable_id('creator', key)`: UUID5 over fixed ingestion namespace, kind and provenance/platform/normalized-handle key | Creator profiles; social/content/embedding foreign keys; annotation/dataset snapshots | Ownership, grouping, source lookup | Yes for identical key/algorithm; not guaranteed after rename/provenance change or a different ingestion path |
| `social_account_id` | Same UUID5 scheme with kind `account`; ordinary model creation defaults UUID4 | Social accounts, metrics, content links | Platform/account association | Same source-key condition; not a platform account ID |
| Internal `post_id`/content ID | UUID5 kind `content`, creator import key + post shortcode; model default UUID4 elsewhere | Content, embedding jobs; annotation source ID; dataset/reference/prediction string IDs | Exact source matching | Same provenance/handle/shortcode condition; creator-specific shared-post rows differ |
| Platform post/account identity | Original shortcode and available collected account ID | `external_content_id`, `external_account_id`, import/source metadata | Canonical shared-post evidence and collision checks | Original platform identifiers may persist independently of internal UUIDs; no automatic remapper |
| Text-source key/hash | `read_sources`: `caption:<content UUID>` or `bio:<creator UUID>`; SHA-256 of exact text | Embedding jobs/vectors; portable bundles | Resume, invalidation, retrieval provenance | Key depends on internal ID; hash depends on every original text character |
| Annotation task/item ID | UUID4 in `Task`/`Item` | Six annotation tables | Frozen round and per-round item identity | No, recreating a task generates new IDs |
| Dataset/sample identity | Dataset and DatasetItem row UUID4; sample retains original `post_id` and caption hash | Classification dataset/reference/prediction records | A frozen selection; not a new platform-post identity | Dataset/item row IDs change when recreated; original source identity can remain |
| Reference, split, configuration, run IDs | UUID4; fingerprints and version fields handle reuse/audit | Classification and embedding audit tables | Versioned processing records | Not regenerated identically merely by importing source ZIPs |

`IngestionRepository` recognizes creator `import_key`, account `provisional_key`, post `import_key`; batch replay recognizes archive SHA-256 + declared provenance. Same-handle conflicting/claimed profiles are rejected rather than merged; known external account ID changes are checked. Missing incoming values do not erase existing observed values. Same shortcode repeated within one creator is skipped; shared posts under different creators remain separate associations. UUID stability is conditional, not universal identity reconciliation (`export_reader.py::stable_id/read_export`; `ingestion_repository.py::previous/import_creators`).

Embeddings are **per caption or bio, then per chunk**, not an averaged creator/account representation. Retrieval can collapse hits by best source or best creator. Classification model calls receive caption text paired with label hypotheses, never creator ID as a model feature. `core.prepare` retains creator ID as metadata when present; split input whitelists omit it, with grouping already frozen. Shared platform-post and explicit collaborator associations connect creators transitively in splitting (`datasets.preserve_shared_creators`; `logic.groups`). Changed internal IDs break task/reference matching, portable imports, source keys and run-dataset checks unless explicit recovery/remapping is added.

## 6. Model, preprocessing, dataset and evaluation details

| Model | Exact model ID | Repository configuration/input |
|---|---|---|
| BGE | `BAAI/bge-small-en-v1.5` | 384 dimensions; declared 512-token ceiling; original documents; query prefix `Represent this sentence for searching relevant passages: ` |
| E5 | `intfloat/multilingual-e5-small` | 384 dimensions; declared 512 ceiling; `passage: ` documents, `query: ` queries |
| Qwen | `Qwen/Qwen3-Embedding-0.6B` | Native 1024 dimensions, optional 32–1024 leading components then renormalization; declared 32768 ceiling; original documents; instruction/query format |
| mDeBERTa | `MoritzLaurer/mDeBERTa-v3-base-mnli-xnli` | Zero-shot NLI, 10 positive Topic labels and 8 Purpose labels; dimension-specific threshold defaults 0.5; no fine-tuning pipeline implemented |

Embedding runtime uses the lower loaded-model/spec limit, defaults to a 480-token chunk budget including prefix/special tokens, and records resolved immutable revisions, width, normalization, package versions, dtype and processing version. Chunks retain exact original substrings/Unicode offsets, prefer sentence/newline boundaries, have **no overlap**, and flag forced splits. `encode_exact` rejects overflow; normalization rejects nonfinite/zero/wrong-shape vectors. READY jobs are reused only for complete same-configuration/source-hash coverage; changed text creates a new job, and retrieval excludes stale hashes. Exact search materializes vectors and ranks normalized dot products per configuration; there is no mixed-width ANN index or cross-model score calibration. Separate legacy 384-dimensional creator-representation tables are not automatically populated (`embedding_models/base.py::TextEncoder`; `chunking.make_chunks`; `worker`; `search.retrieve/rank_hits`).

Portable export contains source IDs, exact text, owner/provenance and hashes, not database credentials. Remote inference checkpoints each completed source and seals configuration/results; import requires complete matching results and current IDs/text/ownership/provenance under locks, then rolls back by default or commits transactionally. It cannot remap changed IDs. Hashes detect mismatches, not malicious authorship. Remote transfer is manual (`embedding_portable/database.py::export_sources/import_results`, `inference.infer`, `bundle.validate_result`).

mDeBERTa encodes caption/label-description pairs. It uses overlapping windows (default 64-token overlap; caption budget up to 320 after hypothesis/special-token reservation) and checks actual pairs against a maximum of 512 or a smaller loaded limit. Full-caption offset scanning disables the misleading model-length warning, not the length guard. Scores are softmax over entailment versus contradiction, excluding neutral, with **maximum score across windows**; they are not calibrated probabilities. Empty captions are skipped; low scores produce review flags rather than automatic Unable to determine. Revision, thresholds, all label scores, device/package metadata and window spans are retained (`core.py::token_windows/infer`, `storage.store`, classifier `models.py`).

Dataset eligibility reuses annotation selection: creator/platform/format/text/provenance/location/date/history/nonempty filters, capped displayed previews, selected IDs or seeded samples. Reviewed selection supports either dimension or both; unresolved labels are never made negative. Frozen references can use current database decisions or explicit external human-review JSON, and selected-task or cross-task scope. Independent versus AI-assisted selection is provenance filtering, not reassignment.

Splits default to **70/15/15, seed 42**. Union-find groups creator IDs, explicit collaborators, canonical platform/post identities and nonblank normalized duplicates. Normalization is NFC + whitespace collapse, retaining case/punctuation/accents; blanks do not form one duplicate group. Missing creators or fewer than three components block saving. Greedy whole-group allocation balances counts, positive labels, dimension coverage and combinations; it is approximate, not globally optimal stratification. Rare support (<3 groups), missing labels, group sizes and target deviations are reported. Save revalidates source fingerprints and recomputes the preview under row/advisory locks; load validates membership/group hashes without regenerating it (`logic.py::groups/preview/validate_membership`; `service.py::Preparation.save/load`).

Inference exports whitelist source IDs/text/hashes plus dataset/split provenance. Answer keys and supervised Train files are separate; unavailable labels are null with false dimension masks (`export_files`; `SplitRuns.inputs`). Evaluation uses exact post/hash/dimension intersections; micro P/R/F1, supported-label macro F1, per-label support/metrics, exact-set accuracy and missed/extra labels are implemented. Missing predictions and unavailable references are explicit; multi-run comparisons share the same intersection. A sample run is not a full partition evaluation (`Evaluations.compare`, `SplitRuns.evaluate/evaluation_report`).

**Test influence remains possible:** the split screen defaults to Development and warns before opening Test, but neither thresholds nor Test access are locked. Users can tune settings while viewing Test, and the generic full-dataset classifier bypasses split selection. Holdout discipline is procedural, not enforced. AI-assisted-human references must not be described as an independent human benchmark. Near duplicates beyond the documented normalization may also remain across groups.

## 7. Database map and migrations

| Table family | Relationships / role |
|---|---|
| `users`, `user_roles`, `creator_profiles`, `brand_profiles` | Authentication and marketplace identities; imported creators can be unclaimed |
| `social_accounts`, `social_metric_snapshots`, `creator_content_items`, `ingestion_batches` | Creator→accounts/metrics/content; batch provenance and repeat-import audit |
| `embedding_configurations`, `embedding_runs`, `embedding_jobs`, `text_embeddings` | Configuration→runs/jobs→per-source chunks; jobs refer to actual creator/content rows |
| `annotation_tasks`, `annotation_task_items` | Task→frozen caption snapshots; source/creator UUIDs deliberately not marketplace foreign keys |
| `annotation_suggestions`, `annotation_suggestion_exposures`, `annotation_decisions`, `annotation_decision_history` | Item suggestions/exposure and per-reviewer latest decision plus revisions |
| `classification_datasets`, `classification_dataset_items` | Fixed caption collection; source IDs retained in snapshots/string keys |
| `classification_reference_sets`, `classification_reference_labels` | Dataset→versioned references→per-post/dimension labels/provenance |
| `classification_splits`, `classification_split_memberships` | Dataset/reference→versioned split→post/partition/group memberships |
| `classification_experiment_configs/runs/items/scores`, `classification_comparisons` | Model/config/run linkage, full scores and scoped evaluation audits |
| Campaign/proposal/collaboration, document/chunk, match/pair-label/experiment, wall tables | Broader platform schema; do not infer working product workflows from mappings alone |

Sources: `backend/app/models/`, `tools/annotation_facility/models.py`, `tools/caption_classifier/models.py`, `tools/dataset_preparation/models.py`. Dataset/reference/split immutability is enforced by application behavior/hashes, not a database-wide prohibition on updates. Some historical snapshots intentionally retain IDs without source foreign keys. Dataset deletion is constrained by non-cascading reference/run/split relationships; item collections generally cascade from their owning dataset/reference/run/split.

**Files present:** migrations form a linear **0001–0015** chain. 0001–0009 establish marketplace/identity/commercial/social/vector/matching/collaboration/wall schema. `0010_bulk_ingestion` adds provisional source keys, ingestion batches and nullable imported identity details. `0011_text_embeddings` adds auditable flexible-width embedding storage. `0012_annotation_facility` adds tasks/suggestions/reviews/history. `0013_classification_experiments` adds prediction configurations/runs/items/scores. `0014_classification_datasets` adds dataset/reference/comparison storage and dataset-linked runs. **`0015_dataset_splits`** adds frozen split records/memberships. Alembic imports classifier and split mappings in `backend/alembic/env.py`; `backend/Dockerfile` copies their tool packages. Offline migration tests verify the graph/DDL, not the installed database. **Actually applied migration and current table populations: not verified.**

## 8. Ranked gaps, overall verdict and handoff

| Priority | Finding and consequence | Next step; evidence |
|---|---|---|
| **P0** | Annotation JSON export is not a restorable database backup. No task/decision/history restore or ID remapper exists | Rehearse a full PostgreSQL backup restore before any deletion; then design/version a portable annotation restore contract. `Service.export_reviews/import_suggestions`, `EditorStore.export` |
| **P1** | Provisional handle/provenance-based identity can change; exact ZIP replay does not repair partial source deletions if the batch audit remains | Document identity reconciliation and test partial-deletion recovery in scratch; never use replay as a repair guarantee. `IngestionRepository.previous`, `import_report` early return |
| **P1** | Policy prose is runtime-loaded; taxonomy/name equality does not establish semantic equivalence across rounds | Snapshot/hash the guide and semantic policy per task/reference in a future change; retain policy copies with backups. `guide_text`, `task_export`, `reference_candidates` |
| **P1** | Test holdout is a warning, not enforced; generic dataset inference and repeated Test runs permit leakage through threshold decisions | Freeze model-selection decisions before Test; add explicit experiment governance if required. `split_workspace.launch_runner`, `gui.launch`, `workspace.launch_inference` |
| **P1** | One dimension-constraint regression test currently fails before the intended constraint exception | Diagnose pgvector/NumPy comparison and verify constraints on dedicated PostgreSQL. `test_dimension_constraint_and_atomic_rollback` |
| **P2** | Historical export omits task filters/creation metadata and suggestion import audit columns | Expand a future versioned export manifest without claiming current restore support. `task_export`, `export_reviews` |
| **P2** | Reviewed selection across tasks can encounter conflicting labels; task-local lookup can show no_review despite reviews elsewhere | Explicitly choose lookup scope, inspect coverage and freeze new references; do not mutate old snapshots. `Datasets.reviews_for_source/reviewed_selection` |
| **P2** | Unknown/legacy external review provenance is trusted input; self-reported names do not authenticate human review | Keep exploratory mode explicit and use controlled reviewer/adjudication procedures. `reference_candidates`, `Service.person/save` |
| **P2** | Social integrations are POCs, not normalized marketplace persistence; Instagram callback permits missing state | Complete account-binding/state enforcement and connector contracts before production use. `social_connect.instagram_callback`, adapter stubs |
| **P2** | Force embedding regeneration is disabled; scraper source, ranking training, RAG and LangGraph are absent/placeholder at active paths | Avoid presenting these as connected capabilities; supply actual implementations or retain explicit planned status. `registry.facilities`, `planned_tools.py`, `match_graph.py` |
| **P3** | README claims lag implemented data tooling; root and old module guides can mislead reviewers | Update status docs after implementation review, not during this read-only audit. `README.md`, actual service/route implementations |

### A. Overall verdict

**A connected local research/data-preparation workbench with strong identity/hash checks and useful synthetic coverage, not a completed production marketplace.** Annotation→reference→creator-separated split→mDeBERTa→evaluation is implemented. Annotation disaster recovery, production OAuth hardening, enforced holdout governance and real PostgreSQL/GUI/model validation are incomplete or unverified. Preserve the database and take verified full backups before destructive operations.

### B. Exact existing annotation export/import commands and actions

Existing launch commands, from repository root:

```bash
python -m tools.annotation_facility
python -m tools.brandbridge_console
```

In the console: **Annotation → Open annotation facility → Run**. In the task manager: **Export task for AI**, **Export decisions / history**, **Import AI suggestions**. Inside an editor: **Export & backup**. Programmatic entry points are `Service.task_export(task_id)`, `Service.export_reviews(task_id)`, `Service.import_suggestions(task_id, document, operator)`, and `EditorStore.export(base)`; these are APIs, not dedicated shell subcommands. The annotation `__main__.py::main` has no export/import CLI parser. **There is no existing human-annotation restore command.** Classifier optional human-review JSON can create references, but cannot restore annotation history. Portable embeddings import and classifier result import are unrelated workflows, not substitutes.

### C. Evidence still needed

A sanitized live migration/row-count inventory; isolated PostgreSQL restore and migration/concurrency results; real model-run metadata and held-out evaluation summaries without caption/reviewer personal data; Mac GUI trial results; original scraper source and its exact export schema/version; a tested account/shortcode reconciliation specification; and provider-authorized connector tests. No environment files, raw collected data, tokens, or credentials are needed for source review. Dataset_01/Reference_v1/Split_v1 record existence remains unverified until a safe database metadata check is explicitly performed.

### D. Most useful source files to share (20 maximum)

Share code only, with relevant requirements/guides available separately; do not send raw exports or environment files.

**Ingestion / identity (3):**
1. `backend/app/ingestion/export_reader.py`
2. `backend/app/repositories/ingestion_repository.py`
3. `backend/app/services/ingestion_service.py`

**Annotation policy / persistence / export (5):**
4. `tools/annotation_facility/labels.py`
5. `tools/annotation_facility/LABEL_GUIDE.txt`
6. `tools/annotation_facility/models.py`
7. `tools/annotation_facility/service.py`
8. `tools/annotation_facility/adapter.py`

**Dataset / inference / evaluation (8):**
9. `tools/caption_classifier/datasets.py`
10. `tools/caption_classifier/models.py`
11. `tools/dataset_preparation/logic.py`
12. `tools/dataset_preparation/service.py`
13. `tools/caption_classifier/core.py`
14. `tools/caption_classifier/storage.py`
15. `tools/caption_classifier/evaluation.py`
16. `tools/caption_classifier/split_runs.py`

**Embeddings / portable / console (4):**
17. `backend/app/ml/embedding_models/base.py`
18. `backend/app/ml/embedding_worker/worker.py`
19. `backend/app/ml/embedding_portable/database.py`
20. `tools/brandbridge_console/registry.py`
