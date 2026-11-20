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

The current revision should be `0011_brand_presence`.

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

## Output01 storage —0014 (19 November2026)

Application head is now `0014_output01_storage`, after the existing
`0012_creator_gender` and `0013_brand_vertical`. It adds only six Output01 tables,
checks/indexes and history guard functions/triggers; existing content/profile
columns and matching registry are unchanged. Vector384uses the already shared
pgvector extension; no new ANN index and no extension drop on downgrade.

The new revision was validated upgrade→downgrade-1→upgrade and ORM parity against
PostgreSQL16.15/pgvector0.8.7 in a new disposable localhost55439container. It has
**not** been applied to Supabase, frozen sources, training DB or the local app DB.
See [the Phase2 guide](../ml/output_01/ac_integration_phase2.md) for the schema,
exact guarded test command, storage estimate and Phase3 boundary. Earlier
0010/0011 local/shared deployment observations above are historical, not a claim
that0014has been deployed anywhere.

## Combined search and content-understanding history (PR #43 integration)

The combined head is `0018_merge_search_and_content`. Its parents are
`0017_creator_output_aggregates` and `0014_search_representations`. Both branches
retain their existing revision IDs and migration files. The merge revision itself
performs no SQL; upgrading from either branch applies the other missing branch.
It does not copy embeddings or application data between databases.

Pulling or merging Git does not upgrade a database. No existing local or shared
database was migrated during this integration. Review generated upgrade SQL and
back up the intended database before a separately scheduled upgrade. Never use
the frozen databases as a migration target. In particular, the search encoder
needs an explicit local `SEARCH_MODEL_PATH` and populated search representations
in the application's configured database; caption embeddings are separate assets.

Rollback of the merge revision alone is a no-op, but downgrading its parent
branches removes their feature tables. Exercise that only on a disposable test
database; it is not a data-preserving rollback for a populated installation.

## `0019_content_access_hardening` and the Supabase upgrade

`0019_content_access_hardening` (parent `0018_merge_search_and_content`) changes no tables,
columns or rows. It enables row-level security, with no policies, on the ten
content-understanding tables from 0014–0017: `ml_model_versions`, `content_item_predictions`,
`content_item_embeddings`, `content_item_human_labels`, `content_item_review_queue`,
`creator_content_analysis`, `content_item_commercial_intent_predictions`,
`content_item_language_predictions`, `creator_output_snapshots` and `content_processing_jobs`.
It revokes their privileges, and EXECUTE on `output01_scored_labels_valid`, from `PUBLIC` and,
when those roles exist (Supabase), from `anon` and `authenticated`. This matches the search
tables' hardening in `docs/search/SUPABASE_HANDOVER.md`. FastAPI uses the owning server-side
connection, which bypasses RLS, so the application is unaffected. Downgrade disables RLS but
re-grants nothing.

Supabase was at `0014_search_representations`. Upgrading it applies `0014_output01_storage`
through `0019_content_access_hardening` and creates the ten tables **empty**: migrations
never copy predictions, embeddings or other local data. Use the guarded runner, which reads
only `SUPABASE_DATABASE_URL` (root `.env`, git-ignored) and never `DATABASE_URL`:

```bash
python scripts/upgrade_supabase.py preflight          # read-only: revision, pending, conflicts
python scripts/upgrade_supabase.py backup             # pg_dump via postgres:17 into .local/supabase/backups
python scripts/upgrade_supabase.py apply --backup .local/supabase/backups/<file>.dump
```

`apply` refuses an unexpected starting revision or pre-existing target tables, runs all
migrations in one transaction, then checks the head, RLS on all ten tables and that the
schema matches the models. Generate the SQL for review with
`alembic upgrade 0014_search_representations:head --sql` from `backend/`.
