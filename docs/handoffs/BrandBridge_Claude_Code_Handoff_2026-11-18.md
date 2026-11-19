# BrandBridge AI handover for Claude Code

Updated 18 November 2026, Asia/Kolkata. Open the existing repository and read this
before continuing work. This handover records the current context; it does not
itself authorize training, database edits, deployment or completion of later stages.
The user's next request determines the active task.

## Start here

Repository:

```text
/Users/mohitgupta1989/local_projects/GITHUB_BBAI/BrandBridge_AI
```

Read these in order:

1. Root `AGENTS.md` and `README.md`.
2. Applicable nested instructions: `frontend/AGENTS.md` for frontend work;
   `backend/app/ml/AGENTS.md` for ML work.
3. `docs/ml/category_classification_working_agreement.md` and
   `docs/ml/category_classification.md` for research protection and reproducibility.
4. `docs/ml/output_01/contract.md` for the current new experiment and its explicit
   overrides to older category-only source/scope assumptions.
5. `docs/ml/output_01_frozen_e5_multitask.md` and
   `experiments/output_01/README.md` for implemented Prompt 0 and next commands.

The root README contains historical foundation descriptions. Presence of files
is not proof of implemented behavior: inspect the relevant code/tests and current
architecture docs before changing application flows.

## Product and code structure

BrandBridge AI is an IIT Bombay AI/data-science capstone: a platform connecting
creators and brands, with content understanding and creator/campaign matching.
Keep the modular monolith appropriate for a small academic team.

| Location | Responsibility |
|---|---|
| `frontend/` | React, TypeScript, Vite; pages, profile setup, social connections and dashboard flows |
| `frontend/src/pages/`, `features/` | Page-level UI and feature workflows |
| `frontend/src/services/` | Typed frontend API clients for auth, creators, brands, campaigns and integrations |
| `frontend/src/hooks/`, `utils/` | Shared hooks/utilities; respect local styling, navigation and form conventions |
| `backend/app/main.py` | FastAPI application entry |
| `backend/app/api/v1/endpoints/` | HTTP routes and error translation |
| `backend/app/services/` | Business logic and transaction ownership |
| `backend/app/repositories/` | SQL/database queries; repositories never commit |
| `backend/app/schemas/` | Pydantic API contracts, separate from ORM models |
| `backend/app/models/` | Application ORM models |
| `backend/app/adapters/`, `integrations/` | Platform adapters, OAuth and token handling |
| `backend/app/ml/` | ML code, data helpers, training, inference and evaluation |
| `backend/app/ai/` | LLM providers, embeddings, prompts, RAG and agents; inspect implementation status per component |
| `backend/alembic/versions/` | Application migrations; isolated annotation research migrations have a separate location/version table |
| `backend/tests/unit/` | Unit tests, including annotation and Prompt 0 fixtures |
| `experiments/category_classification/` | Four historical frozen category-only methods |
| `experiments/taxonomy_database/` | Separate training database preparation, annotation tooling, previews and counts |
| `experiments/output_01/` | New frozen-E5 multitask family; currently Prompt 0 only |
| `notebooks/model_experiments/` | Experiment notebooks; keep substantial logic in reusable Python |
| `scripts/` | Thin project/experiment commands |
| `docs/architecture/`, `docs/ml/` | Architecture, research agreements and experiment documentation |
| `.local/` | Git-ignored private runtime/export/checkpoint material |

Important backend rules: routes call services, services own commits, repositories
own SQL, use SQLAlchemy 2 and Pydantic. PostgreSQL is structured data's source of
truth. Avoid new frameworks, microservices or mandatory external social API
requirements. Important collaboration actions require human approval.

Creator setup and social connections have additional rules in root AGENTS.md:
creator ownership, server-computed completeness, database-backed OAuth state/PKCE,
adapter-owned social writes, encrypted tokens and origin-specific redirects.
Do not change these based only on this short handover.

## Databases are separate

The application database is configured through the root `.env` and is shared
Supabase Postgres. Do not use it for this research task or print its credentials.
Original frozen v1/v2 databases and their historical artifacts remain preserved.
The following local annotation/training database is the current research source.

```text
Holder:
/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder

Host: 127.0.0.1
Port: 5436
Database: brandbridge_annotation_training
Docker container: brandbridge_taxonomy_training_v1
Read-only account: training_reader
```

The holder contains:

- `compose.yaml` and `postgres-data/`: local PostgreSQL runtime and live storage.
- `inputs/`: imported taxonomy, mapped selected rows and preparation evidence.
- `annotation_runs/`: versioned annotation inputs, drafts, QC and commit records.
- `reports/`, `backups/`, `preview/`, `code/`: audit artifacts, dumps and supporting tools.

Credentials are in the holder's private `.env.training`. Read only the needed
secret at runtime; never print, copy into a prompt, commit or distribute it.
Do not copy live PostgreSQL files while running or use `docker compose down -v`.
Use a verified new dump for transfers. Original baseline backups are historical,
not evidence that the latest annotations have been backed up.

To start an existing stopped training database:

```sh
cd '/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_Taxonomy_Database_v1_Final_Holder'
docker compose up -d
```

Do not initialize/reset the database or substitute the old freeze/production
when it cannot be reached. Report the actual connection problem.

## Current dataset and completion

Last verified local source audit: 18 November 2026. Scope is **95,877 posts from
1,437 pool creators**. All have a category. Public/test protection remains in force.

| Platform | Posts | Workflow finalized | Partial |
|---|---:|---:|---:|
| Instagram | 35,252 | 12,654 | 22,598 |
| YouTube | 60,625 | 54,622 | 6,003 |
| Total | 95,877 | 67,276 | 28,601 |

Instagram contains 2,735 PUBLIC_OBSERVABLE posts, all finalized, and 32,517
SYNTHETIC posts, of which 9,919 are finalized. YouTube has 60,625 public-observable
posts. Creator counts by platform overlap; do not sum them as unique creators.

The additional 10,000 Instagram annotation run (81 public + 9,919 synthetic)
is **complete in the database**. Earlier handovers saying 6,081 or 7,081 are stale.
Do not restart that task or generate more labels unless asked.
Run ID: `ai_caption_ig10k_20261118_v1`.

Annotation evidence:

```text
<holder>/annotation_runs/2026-11-18_instagram_10k_ai_caption_v1/
<repository>/.local/ig10k_resume/
```

Saved draft/review checkpoints are evidence, not current database truth. For a
fresh count, query `annotation.current_post_annotations`. Some batches have
`active_final_revision.json`; use `caption_finalization.final_paths()` when reading
those final files. Do not rerun one-off amendment scripts blindly. The b012
four-row relatable-meme correction preserved earlier artifacts and DB before-images.
This handover does not newly certify the annotation run's final backup/export;
inspect its actual reports/manifests if that is requested.

## Taxonomy and annotation semantics

User taxonomy root:

```text
/Users/mohitgupta1989/Documents/00. ePGD AI and DS/06. AI in Practise/BrandBridge_taxonomy_v1-3
```

It contains unpacked XLSX files (`xl/workbook.xml`, worksheets and relationships).
Workbook sheets include `Post Rows (mapped)`, `Taxonomy v1.0`, `Subcategory list`,
`Subject tags`, `Content formats` and `Intent`.

Verified release: `user_taxonomy_zip_v1_0_20261118`, internal display `v1.0`.
The folder/ZIP name v1-3 is not a different inferred taxonomy version.
Definitions and exact label indexes are recorded at:
`experiments/output_01/taxonomies/user_taxonomy_v1_0.json`.
Counts: 15 category outcomes including rule-only Unclear, 74 subcategories,
90 subject tags, 16 editorial formats, 7 intents, 4 commercial intents, 5 language groups.

Database tables/views:

| Object | Purpose |
|---|---|
| `public.creator_content_items` | Selected source posts/captions |
| `public.creator_profiles`, `social_accounts` | Creator/platform support records |
| `splits.creator_role` | Pool membership |
| `annotation.dataset_membership` | Existing partition, identity grouping and provenance |
| `annotation.content_taxonomy_versions`, `content_taxonomy_terms` | Versioned definitions |
| `annotation.content_annotation_runs` | Import/model provenance |
| `annotation.content_post_annotations` | Versioned labels |
| `annotation.current_post_annotations` | Current selected version per post |
| `annotation.training_examples` | Joined training view; inspect fields before use |
| `annotation.creator_content_summary` | Derived creator summaries |

Category, subcategory, subject tags, formats, intent, language, commercial intent,
topics, hashtags and original style/purpose are stored, but coverage differs.

**The 16-label output is now named `editorial_format`.** Its workbook source was
`content_formats`, already mapped from earlier style/topic annotations. In the
training DB the current values are `editorial_format_ids`. Do not rederive them
from `original_style`, and do not use platform deliverables (reel/short/video).
The newer AI annotation versions have explicit current taxonomy targets; their
preserved `mapping_metadata` still describes the older import.

The user explicitly groups 10,000 AI-finalized rows with 57,276 imported-finalized
rows for experiment eligibility: **67,276 effective-finalized**. Preserve actual
statuses, AI/rule/mapped provenance and original workbook flags. Do not claim
human verification or update statuses to imported_finalized.

Latest owner clarification: empty fields in those finalized rows mean **assessed
and none apply**. Thus empty tag/format arrays can be negative multilabel targets.
Empty subcategory/intent still skip the single-label head, not a new None class.
Partial/category-only rows retain unknown annotations elsewhere. Record assessed
vs target-known separately. Never assume all five labels on every row.

## Existing splits

Preserve `explored_pool_identity_sha256_v1`:

| Platform | Train | Validation |
|---|---:|---:|
| Instagram | 30,204 | 5,048 |
| YouTube | 48,575 | 12,050 |
| Total | 78,779 | 17,098 |

No Test rows are available in this training holder. These are explored pool
partitions, not a final untouched benchmark. Prompt 0 verified zero overlap by
creator, linked identity group and stored exact-caption hash. It did not establish
absence of near-duplicate synthetic templates. Do not fetch protected/Test captions
or invent a new Test split to satisfy an unavailable evaluation stage.

## Four historical methods remain frozen

The four category-only experiment families are preserved independently:
TF-IDF classifiers, frozen embeddings, transformer fine-tuning and adapted
embeddings. Read the register for actual selected candidates and historical status:

```text
experiments/category_classification/registries/frozen_candidates_v1.json
experiments/category_classification/registries/frozen_candidates_v1_1_0.json
docs/ml/category_classification_frozen_register.md
```

Do not retrain, overwrite models/caches, change old datasets/splits or pick a newest
run. Read current register/docs instead of relying on stale foundation notes or
assuming that every historical scaffold completed training. Drive locations and
artifact availability must be verified in the intended account before future use.
The new Output 01 family does not supersede the preserved old methods.

## Output 01 Prompt 0 is implemented

Family: `output_01_method_01_FROZEN_E5_MULTITASK`.
Only Prompt 0 was supplied and implemented. Prompts 1–8 will arrive later.

Implemented files:

```text
docs/ml/output_01/
  prompt_0_original.txt
  reference_specification_original.txt
  contract.md
  source_audit_2026-11-18.json
docs/ml/output_01_frozen_e5_multitask.md
experiments/output_01/
  README.md
  audit.py
  source_audit.sql
  configs/prompt_0.yaml
  taxonomies/user_taxonomy_v1_0.json
backend/tests/unit/test_output01_prompt0_audit.py
```

Verbatim input documents are preserved; later clarifications in `contract.md`
take precedence. All appendix label lists match actual definitions. The audit
compared unpacked definition sheets, imported taxonomy and live DB terms, verified
input hashes, and used a repeatable-read **READ ONLY** reader transaction.
No production/frozen-source writes, training, model downloads, API spend, Drive
uploads, commits or pushes were performed for Prompt 0.

Latest successful private audit:

```text
<repository>/.local/output_01/source_audits/prompt0_20261118T123914733965Z/
```

Contents: `source_audit.json`, `eligibility_before_gate.csv`,
`label_index_candidates.json`, `resolved_config.json`, `manifest.json`.
The 95,877-row eligibility CSV contains IDs and flags, **no captions**. Checksums,
unique IDs and the code/config binding were verified. Ignore incomplete audit
attempts without a successful manifest. The tracked aggregate JSON links this
final private export and its hash.

| Head | Selected import baseline | Current eligible before gate |
|---|---:|---:|
| Category | 95,877 | 95,877 |
| Subcategory | 54,593 | 64,236 |
| Subject tags | 89,724 | 89,807 |
| Editorial format | 69,975 | 76,125 |
| Intent | 51,931 | 60,777 |
| All five known | 49,454 | 57,986 |

Before-gate eligibility is not the final training mask. Later gate, hierarchy,
known-parent and elementwise target constraints still apply. The user quoted a
historical workbook intent total of 54,404; selected import has 51,931 (difference
2,473). A wider workbook scope may explain it, but this has not been established.
Record that discrepancy; do not modify labels to force a match. Current target
counts above were read from the authoritative updated database.

## Planned later pipeline

Frozen `intfloat/multilingual-e5-small` → cached 384-dimensional embeddings →
(A) independent LR heads and (B) a shared 512-unit MLP with five heads:
14-category, 74-subcategory, 90-tag, 16-editorial-format and 7-intent.
Category Unclear is rule-only; Intent Unclear is trained. Model download/revision
pinning occurs explicitly in later Colab preparation. Mac CPU handles source
and preprocessing work; Colab handles embedding/training work; Drive stores
minimal verified bundles, not a whole database/application.

Follow all 17 mandatory corrections in Prompt 0. Highlights:

- No all-five complete-case filtering for normal training/evaluation.
- Preserve existing splits; fit transforms/weights/estimators on Train only.
- Use Validation for checkpoint selection and thresholds; no routine Test evaluation.
- True category for training masks; predicted category for deployed validation/inference.
- Finite elementwise masked BCE; never multiply NaNs by zero.
- Exact input template, original hashtag spans and complete emoji graphemes.
- Full cache identity, ordered IDs/input hashes and completion validation.
- Fixed-taxonomy primary metrics; consistent LR/MLP hierarchy and thresholds.
- Preserve reviewed-empty versus unknown and all annotation provenance.
- Standalone inference must not require application startup or DB access.

No preprocessing/gate, encoder cache, LR/MLP training, threshold tuner, prediction
bundle, metrics/bootstrap or new Colab notebooks exist yet for this family.
Proposed modules/commands are explicitly listed in the implementation guide.
Do not treat proposed filenames as working commands.

## Commands and checks

Python used locally:
`/opt/anaconda3/envs/brandbridge/bin/python`.

From the repository root, use the exact environment-root setup and read-only audit
command in `experiments/output_01/README.md`. There is no training CLI yet.

Prompt 0 fixture checks:

```sh
/opt/anaconda3/envs/brandbridge/bin/python -m pytest backend/tests/unit/test_output01_prompt0_audit.py -q
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_01/audit.py backend/tests/unit/test_output01_prompt0_audit.py
```

Verified: **7 fixture tests passed**, Ruff passed, documentation links/JSON checked,
private export manifest and source-state consistency checked. No new production
backend behavior was introduced; unrelated application integration tests were not
rerun. For future backend behavior, follow AGENTS.md and run appropriate pytest
and Ruff checks; migrations require their prescribed local up/down/up validation.

## Working tree and continuation

There are pre-existing uncommitted annotation tools, research migrations/tests,
handoffs and unrelated modified files. Prompt 0 files are also uncommitted.
Start with `git status --short`; do not clean/reset, stash away, overwrite or commit
other work. Root AGENTS.md and old-method artifacts were left unchanged.
The earlier `docs/handoffs/claude_code_2026-11-17/` material remains historical;
use this current handover and the live audit for updated counts/source direction.

Read the user's next stage, restate its scope briefly, inspect applicable modules,
and implement only that authorized work. Persist with routine reversible work
without per-batch approvals. Ask only for material unresolved source/policy choices
or permissions required by the environment. Never expose protected/test captions
or secrets, infer human review from AI finalization, or silently use another DB.
