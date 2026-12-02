# Database migrations — Build Manual §5.2

The backend implements the manual's complete migration sequence. Migration
`0001_initial_foundation` is unchanged. The new revisions form one linear chain,
and the SQLAlchemy 2 models describe its final schema. This is database foundation
work; the routes, services, ranking pipeline and social integrations remain separate
implementation tasks.

| Revision | Schema changes |
| --- | --- |
| `0002_dual_role_identity` | Role membership, existing-role backfill, account status; remove `users.role` |
| `0003_creator_commercial` | Creator fields, preferences, historical rate cards, availability |
| `0004_social_evidence` | Social accounts, dated metric snapshots, content, sync logs |
| `0005_campaign_requirements` | Raw briefs and lifecycle, confirmed requirements, discovery policy, competitor registry/policies, products |
| `0006_representations_vectors` | Versioned creator representations, content clusters, 384-dimensional vectors and cosine HNSW indexes |
| `0007_matching_and_labels` | Reciprocal scores, evidence, exclusions, model versions, pair labels, experiments |
| `0008_collaboration_knowledge` | Two-way proposals and versions, collaborations, agreements, messages, outcomes, documents/chunks, AI logs |
| `0009_wall` | Community posts, comments, reactions, follows |
| `0010_creator_setup` | Creator setup progress, publish state and field sources; `is_paused`; rate formats and bundles; typed content counts; `social_connections` (OAuth state and progress in the database) |
| `0011_brand_presence` | Brand setup and brand social accounts: `brand_profiles` company/contact/billing, completeness, publishing and setup progress, search and unique name; product price and status; `social_accounts.creator_id` → `profile_id` + `profile_kind`; brand connections; `campaigns.product_id` / `is_discoverable` / `setup_step`; exclusivity; `collaborations.paid_at` |
| `0015_content_intelligence` | Content intelligence (after `0014_search_representations`): `content_item_predictions`, `content_item_embeddings`, `content_item_human_labels`; `model_versions` as the one registry (task, status, approval, encoder, taxonomy; `model_version` 512 chars); `creator_content_clusters` extended (creator, role, encoder, model, source hash); `UNIQUE (id, creator_id)` on `creator_content_items`; history guard trigger. See below. |
| `0016_creator_ml_split` | `creator_profiles.ml_split` (`train` / `validation` / `test`, NULL = not in the split) and `ml_split_assigned_at`, with check constraints and a partial index; downgrade refused while a split exists. See [../ml/creator-splits.md](../ml/creator-splits.md). |
| `0017_rag_documents` | RAG v1: `documents` gains brand / product / campaign links, visibility, title, language, ingest error and `updated_at`, plus checks and one copy per brand file; `document_chunks` gains pages, section title, `text_sha256`, a generated full-text `tsv` (GIN), encoder revision and role, and a nullable embedding; `ai_execution_logs` gains `cache_hit` and the whitelisted `details` JSON. See [../rag/README.md](../rag/README.md) §13. |
| `0018_matching_inputs` | Matching v3.1 inputs, **no new table**: `brand_profiles.ml_split` / `ml_split_assigned_at` (the data freeze split, splits_v1) and `ck_brand_vertical` widened to the taxonomy category ids; `campaign_requirements.collaboration_model`, `deliverables`, `strict_budget`; `eligibility_exclusions.outcome` (FAIL / REVIEW) + index; `match_evidence.source_table` / `source_id`; `creator_content_clusters.engagement`. Downgrade refused while any of them holds data. See [../matching/0018_matching_inputs.md](../matching/0018_matching_inputs.md). |
| `0024_campaign_content_reqs` | HY matching (after `0023_rag_messages`), **no new table**: `campaign_requirements` gains seven JSONB content-requirement lists (`subcategories`, `subject_tags`, `intents`, `commercial_intents`, `language_groups`, `formats_wanted`, `formats_not_wanted`; taxonomy ids, default `[]`) and `requirement_text`, `requirement_text_hash`, `requirement_embedding` (`vector(384)`), `requirement_encoder_revision`. Additive; downgrade drops the eleven columns. See [../matching/hy_matching.md](../matching/hy_matching.md). |

The enumerated tables total **38**, including the five foundation tables. The manual's
“37 tables” headline does not match its complete list. Both `brand_products` and
`integration_sync_logs` are named in §5.2 but have no detailed DDL later in Part 5;
their minimal schemas follow the documented ownership and audit requirements:

- Products: brand owner, name, description, category and timestamps.
- Sync logs: optional account reference, platform, request class, outcome, error
  category/detail, latency, correlation ID and timestamp. Token values do not belong here.

## Apply

Use PostgreSQL 16 with the `vector` extension available (the existing Compose image
already provides it). From `backend/`, in the project's Python environment:

```bash
pip install -r requirements-dev.txt
alembic upgrade head
alembic current
```

`DATABASE_URL` is read from the environment or the project root `.env` file.
Migration configuration reads only database settings, so unrelated API/provider
settings cannot prevent a schema upgrade. No migration imports live ORM models;
future model edits cannot change historical migration behavior.

### Supabase target

To create the schema in Supabase, set `DATABASE_URL` to the Supabase Postgres
connection string before running `alembic upgrade head`. The app normalizes
Supabase-style `postgresql://...` and `postgres://...` URLs to SQLAlchemy's
`postgresql+psycopg://...` driver form.

Use `sslmode=require`, and enable pgvector once in the Supabase SQL Editor if the
project does not already have it:

```sql
create extension if not exists vector;
```

Then run from `backend/`:

```bash
alembic upgrade head
alembic current
```

The current revision should be `0024_campaign_content_reqs`.

To inspect SQL without connecting:

```bash
alembic upgrade head --sql
alembic downgrade 0011_brand_presence:base --sql
```

## Existing data and compatibility

- Every existing user receives their original role in `user_roles`, retaining the
  original creation time as `activated_at`. Inactive users become `status=INACTIVE`.
  `is_active` is retained for compatibility. Future identity-service writes must keep
  the legacy flag consistent with account status until that flag is retired.
- `User.roles` replaces the former `User.role` ORM attribute. Both existing profile
  relationships remain one-to-one through their unique user references.
- Creator categories and audience summaries convert from JSON to JSONB without
  discarding values. Categories receive a GIN index.
- Campaign `brief` and `budget_amount` are retained; their values initialize
  `raw_brief` and `budget_max`. Existing campaigns remain drafts. Migration does not
  claim that a human confirmed their requirements or publish them.
- Legacy proposals default to creator initiation, consistent with their existing
  creator-profile reference. A version-1 record preserves their offer, message,
  creator author and creation time. No collaboration or approval is synthesized.
- The proposal status column is widened for `REVIEWING`, `COUNTER_OFFER` and
  `WITHDRAWN`.
- `DocumentChunk.chunk_metadata` maps to the database column `metadata`, since
  `metadata` is reserved by SQLAlchemy's declarative base.

## `0011_brand_presence` (brand setup and campaigns)

Full table-by-table detail and the reasons: [brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) §2.

- **`social_accounts` holds creator and brand accounts.** `creator_id` is renamed to
  `profile_id`, and `profile_kind` (`CREATOR` | `BRAND`, default `CREATOR`) says which profile
  table it points to. Existing rows become `CREATOR` rows unchanged. The foreign key to
  `creator_profiles` is replaced by triggers (`trg_social_profile_check`,
  `trg_creator_profile_social_cleanup`, `trg_brand_profile_social_cleanup`) that check the owner
  exists and delete a profile's accounts with it. The ORM keeps `SocialAccount.creator_id` as a
  synonym of `profile_id`, so creator code is unchanged.
- `external_account_id` may be NULL only for a BRAND row (`ck_social_external_id`: a brand's
  Instagram added by handle). Handles may repeat for accounts with a platform id (renames;
  per-app ids, as on Supabase today); `uq_social_handle_only` keeps a handle unique among
  accounts saved **without** an id, and `ix_social_handle` serves handle lookups.
- New unique index `uq_brand_name_ci` on `lower(brand_name)`. Before applying to a database with
  data, check for duplicate brand names (checked read-only on Supabase, 22 Oct: none).
- **Every backend on a database at `0011` must run code that knows `profile_id`.** On the
  shared Supabase, the upgrade, the merge and the backend redeploy happen together in one
  agreed window: see [brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) §12.

## `0015_content_intelligence` (content intelligence)

Full detail: [content_intelligence/ARCHITECTURE.md](../content_intelligence/ARCHITECTURE.md);
decision: [ADR 008](../decisions/008-lean-content-intelligence-storage.md).

- **Three new tables** for the outputs of the Output01/02/03 models (Mohit's): predictions (one
  current row per post, output type and model version), post vectors with their E5 role, and
  human corrections tied to a caption revision (`input_hash`).
- **Main's tables extended, not duplicated:** `model_versions` gains `task`, `status`
  (candidate / active / retired), approval columns and checks (`ck_model_activation_approved`,
  `ck_model_output02_reviewed`, one active row per task); `creator_content_clusters` gains
  `creator_id` (CASCADE), an optional `representation_id` (SET NULL; the old
  `creator_content_clusters_representation_id_fkey` is dropped by name), role, encoder, model and
  source hash; `creator_content_items` gains `uq_content_item_creator` for the composite foreign keys.
- **Foreign keys:** posts and creators CASCADE; model versions RESTRICT; reviewers and approvers
  SET NULL; the Output02 → Output01 dependency NO ACTION.
- **History:** `content_history_guard` (BEFORE UPDATE) only allows retiring a row (`is_current`
  true → false) and SET NULL of label references.
- **Downgrade** to `0014_search_representations` is refused while content data exists.
- **Supabase:** guarded `docs/content_intelligence/sql/0015_upgrade.sql`, `0015_verify.sql`
  (16 checks) and `0015_rollback.sql`; order in
  [content_intelligence/RUNBOOK.md](../content_intelligence/RUNBOOK.md).
- `tests/unit/test_migration_contract.py` asserts the single head (now `0024_campaign_content_reqs`);
  `tests/integration/test_migrations.py` lists the 0014 and 0015 tables.

## Downgrade behavior

Downgrades remove the tables/columns introduced by each revision, in dependency
order. As usual, data in removed features is lost; retain a database backup when
rolling back an environment containing useful data. The shared vector extension is
kept when downgrading to base, matching `0001`.

Two explicit guards prevent silently changing account/commercial meaning:

- `0002 → 0001` refuses if any user has zero or multiple roles. Select the intended
  legacy role deliberately before attempting that downgrade.
- `0011 → 0010` deletes BRAND rows from `social_accounts` (they can't fit a creator-only
  table), then renames `profile_id` back to `creator_id` and restores the foreign key with
  `ON DELETE CASCADE`.
- `0008 → 0007` refuses while proposals use a status unavailable in the old schema.
  For representable statuses, the current proposal version's amount and message
  are copied back into the legacy fields before version history is removed.

A PostgreSQL transactional migration failure rolls back the attempted changes.

## Validate

The integration tests require an explicitly supplied `TEST_DATABASE_URL`; they do
not default to the application's database. Use a disposable PostgreSQL/pgvector
instance. The test role needs extension and schema creation permission. Tests create
unique schemas and roll back their contents; pgvector is installed in `public` if
needed.

```bash
TEST_DATABASE_URL=postgresql+psycopg://brandbridge_test:brandbridge_test@localhost:5432/brandbridge_test \
  pytest tests/integration/test_migrations.py tests/unit/test_migration_contract.py
```

The suite checks fresh upgrades, full downgrade/re-upgrade, seeded foundation-data
preservation, ORM/schema drift (including defaults), dual-role persistence and
rollback guards, historical-rate uniqueness, vector dimensions/indexes, score
uniqueness in both directions, proposal evidence references, generated mutual labels,
proposal-version and collaboration uniqueness, and Wall cascade behavior.

GitHub Actions supplies a PostgreSQL 16/pgvector service and runs these tests as part
of the backend suite. Without `TEST_DATABASE_URL`, PostgreSQL tests are explicitly
skipped and the offline migration test still runs.

## Boundaries still owned by services

The schema stores history, audit evidence and approvals. It does not implement
append-only application policies, owner authorization, proposal state transitions,
role validation, document visibility, or automatic Wall counters. Those belong in
the later service/repository implementations. Polymorphic document owners and Wall
profile references require explicit ownership checks there.

Other manual flows mention fields beyond the §5.2 DDL, including campaign query
embeddings, a “not interested” log and Wall-to-proposal context. Those should be
specified in later migrations alongside the corresponding feature, rather than
silently added to this sequence.

## Complete Part 5 contracts

`app/models/enums.py` defines all ten enumerations from §5.3. The mapped scalar
fields use those enums while retaining the manual's VARCHAR storage and column
lengths. `User.has_role()` provides the membership predicate shown in §5.4.
`app/integrations/base.py` implements §5.7's `NormalisedMetrics`,
`NormalisedAccount` and `SocialAdapter`, with supporting content and OAuth token
models. Missing metrics remain `None`; engagement rates are fractions, timestamps
are timezone-aware, and provider-specific field names are rejected outside the
explicit extension dictionaries. OAuth secrets are redacted in representations.
Adapter implementations and persistence services are separate work.

## Local database created on 26 September 2026

All revisions have been applied to `brandbridge` at `localhost:5432`, using the
credentials already configured in `.env`. It contains 38 application tables plus
`alembic_version`, at revision `0009_wall`. The vector extension and all three HNSW
indexes are installed. `alembic check` reports no pending schema changes.

Because Docker was unavailable, this workspace has a project-local PostgreSQL 16
runtime in `.local/postgres-runtime` and persistent database files in
`.local/postgres-data`. Both are excluded from Git. The server is running; it does
not automatically restart after a reboot. From the repository root:

```bash
# Check whether the local server is running
./.local/postgres-runtime/bin/pg_ctl -D .local/postgres-data status

# Start it again after a reboot or explicit stop
mkdir -p -m 700 /tmp/brandbridge-local-pgsocket
./.local/postgres-runtime/bin/pg_ctl -D .local/postgres-data -l .local/postgres.log start

# Stop it, for example before starting Compose's PostgreSQL on the same port
./.local/postgres-runtime/bin/pg_ctl -D .local/postgres-data stop -m fast
```

This local instance and Compose's `postgres_data` volume are separate databases.
The connection settings did not change. Future schema changes should be new Alembic
revisions; applied revisions must remain immutable.

**Update (16 Oct 2026):** a local PostgreSQL 16 install (Windows service, port 5432, database
`brandbridge`, pgvector built from source) is at `0011_brand_presence`. `0011` was tested
upgrade → downgrade → upgrade with `alembic check` clean, and the brand review accounts are
seeded with `backend/scripts/seed_review_data.py` (local hosts only). Supabase is still at
`0010_creator_setup` until the team agrees the upgrade.

Validation: 25 migration/contract/unit tests passed against a separate test
database, which was removed afterwards. Project database contents were not used as
test fixtures.

## `0016_creator_ml_split` (creator split for model work)

- `creator_profiles.ml_split VARCHAR(16)` and `ml_split_assigned_at TIMESTAMPTZ`, both nullable;
  `ck_creator_ml_split` (only `train`, `validation`, `test`), `ck_creator_ml_split_assigned` (both
  set or both NULL), partial index `ix_creator_ml_split`.
- Written once by `backend/scripts/creator_splits.py`; never read by the API.
- Downgrade and `docs/ml/sql/0016_rollback.sql` are refused while any creator has a split.
- **Supabase:** `docs/ml/sql/0016_upgrade.sql`, then `0016_verify.sql` (4 checks).

## `0018_matching_inputs` (Matching v3.1 inputs; no new table)

- `brand_profiles.ml_split VARCHAR(16)` and `ml_split_assigned_at TIMESTAMPTZ` (same checks and
  partial index as 0016, named `ck_brand_ml_split`, `ck_brand_ml_split_assigned`,
  `ix_brand_ml_split`). Carried once from the freeze's `splits_v1.json` **file** (no freeze database)
  by `backend/scripts/brand_splits.py`: 231 / 51 / 44 brands, campaigns checked against their
  brand, and `creator_profiles.ml_split` revised to match v2 (the 1,648 v2 creators 70 / 15 / 15 with all 173 held-out creators in test; creators added later NULL). Brands created
  after the freeze stay NULL; never read by the API.
- `ck_brand_vertical` accepts the 12 legacy verticals **and** the 14 selectable taxonomy 1.1-draft
  category ids.
- `campaign_requirements.collaboration_model VARCHAR(16)` (PAID / AFFILIATE / BARTER /
  GIFTING; BARTER_PLUS_FEE is not supported; filled where NULL by `backend/scripts/deal_models.py`,
  which also remaps legacy BARTER_PLUS_FEE in creator preferences), `deliverables JSONB NOT NULL DEFAULT '[]'` (array of
  `{content_type, count}`), `strict_budget BOOLEAN NOT NULL DEFAULT false`.
- `eligibility_exclusions.outcome VARCHAR(8)` (FAIL / REVIEW; NULL = before 0018) and
  `ix_excl_campaign_outcome (campaign_id, outcome, rule_code)`.
- `match_evidence.source_table VARCHAR(48)`, `source_id UUID`;
  `creator_content_clusters.engagement JSONB`.
- `pair_labels.ml_split VARCHAR(16)` (`ck_pair_label_ml_split`: train / validation / test;
  partial index `ix_pair_label_ml_split (ml_split, label_source)`): the label's campaign brand split.
  `backend/scripts/pair_label_splits.py` marks the existing labels (all on test campaigns) `test`;
  the loader sets it on the AI train / validation labels (`pairs-v4-ai-train` / `-val`).
- Downgrade and `docs/matching/sql/0018_rollback.sql` are refused while a brand split, a taxonomy
  vertical id or any 0018 column holds data.
- **Supabase:** `docs/matching/sql/0018_upgrade.sql`, then `0018_verify.sql` (12 checks).
