# Global Search — database handover for Supabase

Prepared: **14 November 2026**. Updated: **18 November 2026**. Scope: migration
**`0014_search_representations`**, based on **`0013_brand_vertical`**.

Supabase was inspected on 18 November: migration 0014, its columns, constraints, indexes,
and vector types were already present. The user then approved the E5 representation backfill.
It inserted 1,922 derived representations (326 brands, 216 campaigns, 1,380 creators) using
Supabase's own source rows. No schema migration or marketplace source-data update was performed.
The following deployment instructions remain for another database; do not reapply 0014 to
this already-migrated project.

## Quick deployment order

1. Confirm the correct Supabase project, take a backup, and pause representation rebuilds.
2. Run the preflight below. The revision must be exactly `0013_brand_vertical`.
3. In Supabase SQL Editor, execute the **entire** [upgrade SQL](sql/0014_upgrade.sql) once.
4. Run [verification SQL](sql/0014_verify.sql). New brand/campaign tables being empty is expected.
5. Configure server-only database access; do not expose representations through browser roles.
6. Generate embeddings from **Supabase's own source rows**, using the separate backfill below.
7. Run verification again, then smoke-test authenticated `/api/v1/search`.

Do not run the upgrade SQL and `alembic upgrade head` as two independent schema changes.
The supplied SQL is generated from the Alembic migration, with guards and Supabase access
hardening added. It updates `alembic_version` in the same transaction as the DDL. If any
statement fails, the whole transaction must roll back; do not continue with later fragments.
If revision 0014 is already present, verify it instead of rerunning or forcing the marker back.

## What changed

Global Search now stores its generated E5 vectors and source text in PostgreSQL. Query-time
search reads them and generates only a temporary query vector in RAM. No `.npy`, `.npz`, or
source-manifest files are maintained. Downloaded model weights remain on the application host.

| Table | Change | Vector column | Docker at handover | Supabase, 18 Nov |
|---|---|---|---:|---:|
| `creator_representations` | Extend existing table | Existing `overall_embedding vector(384)` | 1,378 | 1,380 |
| `brand_representations` | New table | `embedding vector(384)` | 326 | 326 |
| `campaign_representations` | New table | `embedding vector(384)` | 216 | 216 |

Docker counts are illustrative, **not required Supabase counts**. No source-profile,
campaign, social-account or rate-card rows were altered to create these representations.
`creator_content_clusters` and `document_chunks` were not changed or populated by this feature.
Opportunities now uses read-only rule-based reciprocal scoring over these representations;
it does not persist match scores. Campaign query-role vectors remain later work.

## Exact creator-table changes

| Added column | Type | Nullable | Default | Purpose |
|---|---|---|---|---|
| `source_hash` | `varchar(64)` | Yes | None | SHA-256 of the assembled source text; nullable for historical rows |
| `encoder_revision` | `varchar(64)` | No | `'legacy'` | Exact encoder snapshot; old rows retain unknown/legacy provenance |
| `recipe_version` | `varchar(80)` | No | `'legacy'` | Text/chunking/aggregation recipe |
| `embedding_role` | `varchar(16)` | No | `'passage'` | E5 encoding role: `query` or `passage` |

Other existing columns remain, including `source_text`, `encoder_name`,
`representation_version`, `overall_embedding`, metadata JSON, `is_current` and `created_at`.

- Add check `ck_creator_repr_role`: role must be `query` or `passage`.
- Replace `uq_repr_current`: uniqueness becomes `(creator_id, embedding_role)` **where
  `is_current = true`**, rather than just `creator_id`.
- Keep existing HNSW cosine index `ix_repr_vec`.
- Preserve historical creator rows; adding defaults does not regenerate their embeddings.

## Columns in both new tables

| Column | Type / rule | Purpose |
|---|---|---|
| `id` | UUID primary key, no SQL default | Application supplies UUID |
| `brand_id` / `campaign_id` | UUID, required FK, `ON DELETE CASCADE` | Owner in `brand_profiles` / `campaigns` |
| `source_text` | Text, required | Assembled descriptive text used for encoding |
| `source_hash` | `varchar(64)`, required | SHA-256 source hash |
| `encoder_name` | `varchar(80)`, required | Encoder identifier |
| `encoder_revision` | `varchar(64)`, required | Pinned model snapshot |
| `recipe_version` | `varchar(80)`, required | Representation algorithm version |
| `representation_version` | `varchar(32)`, required | Fingerprint of source/model/recipe/role |
| `embedding_role` | `varchar(16)`, required, default `'passage'` | Checked against `query`, `passage` |
| `embedding` | `vector(384)`, required | Normalized dense vector |
| `is_current` | Boolean, required, default `true` | Current representation for this owner/role |
| `created_at` | Timestamptz, required, default `now()` | Version creation timestamp |

Each new table has an HNSW `vector_cosine_ops` index and a partial unique current-owner/role
index. Foreign keys prevent orphan vectors. Updates create a new version and atomically
deactivate the old version; historical rows remain. Current Search generates `passage` only.

## Preflight in Supabase SQL Editor

Confirm the project name/reference in the dashboard first; a database name such as
`postgres` alone does not identify the project.

```sql
SELECT current_database(), current_user;
SELECT version_num FROM public.alembic_version;
SELECT e.extname, e.extversion, n.nspname AS extension_schema
FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
WHERE e.extname = 'vector';
SELECT to_regclass('public.creator_representations') AS existing_creator_table,
       to_regclass('public.brand_representations') AS new_brand_table,
       to_regclass('public.campaign_representations') AS new_campaign_table;
```

Expected before upgrading: revision `0013_brand_vertical`, vector installed, creator table
present, new tables absent. Existing columns must match migrations 0001–0013; the revision
marker alone cannot prove this. If there is schema drift, reconcile it rather than adding
`IF NOT EXISTS` throughout the script or changing the marker to bypass the guard.

The upgrade detects pgvector's actual schema and sets a transaction-local search path.
It works whether vector is in `public` or `extensions`. It does not install or upgrade
pgvector automatically. See [Supabase pgvector documentation](https://supabase.com/docs/guides/database/extensions/pgvector).
For an Alembic metadata comparison, include the actual vector schema in that connection's
search path too; do not ignore an `unrecognized extensions.vector` reflection warning.

## Supabase permissions and RLS

The final section of the upgrade SQL enables RLS on the **two new tables** and revokes direct
privileges from `PUBLIC`, `anon`, and `authenticated` (when those roles exist). This is
Supabase-specific hardening **in addition to** the portable Alembic DDL. If you deploy using
Alembic instead of the manual SQL, apply that access-hardening section separately before
populating the new tables. Existing creator-table policies are not changed; review them too.

FastAPI uses a server-side database connection and enforces authentication/visibility.
Do not add a broad policy for `anon` or `authenticated`. RLS without an appropriate policy
blocks ordinary-role reads even when SELECT is granted. A table owner/bypass role behaves
differently; verify using the actual runtime role. [Supabase RLS documentation](https://supabase.com/docs/guides/database/postgres/row-level-security)

If using a dedicated **server-only** `bb_search_reader` role, the following is an access
template, **not part of the automatic upgrade**. Create/manage that role separately, confirm
it has no browser-role membership, and replace its name if needed:

```sql
GRANT USAGE ON SCHEMA public TO bb_search_reader;
GRANT SELECT ON public.brand_representations, public.campaign_representations
TO bb_search_reader;
CREATE POLICY brand_repr_backend_read ON public.brand_representations
FOR SELECT TO bb_search_reader USING (true);
CREATE POLICY campaign_repr_backend_read ON public.campaign_representations
FOR SELECT TO bb_search_reader USING (true);
```

This reader also needs the existing application permissions/policies for creator
representations, public source tables, and authentication lookups. Use a separate writer
for backfills. The Docker role `trainer` is local-specific; do not copy that grant blindly.
Never place database passwords or a Supabase service-role key in frontend variables.

## Populate embeddings: separate from schema deployment

**The SQL scripts do not generate embeddings or transfer Docker vectors.** Use the current
Supabase source text and IDs. Do not restore the frozen Docker database over Supabase.

Current recipe:

| Setting | Value |
|---|---|
| Encoder | `intfloat/multilingual-e5-small` |
| Pinned revision | `fd1525a9fd15316a2d503bf26ab031a61d056e98` (`app.core.content_policy.ENCODER_REVISION`, shared with RAG and content intelligence) |
| Recipe | `e5-search-400token-normalized-mean-v1` |
| Documents | `passage:`; 400-token chunks, normalized mean, normalized again |
| Queries | `query:`; computed in memory |

| Entity | Source fields assembled by `SearchRepository` |
|---|---|
| Creator | Display name, headline, bio, categories, topics; up to ten recent nonempty captions, 400 characters each |
| Brand | Name, description, industry, vertical; active product names/descriptions/categories |
| Campaign | Title, brief (raw brief fallback), objective, confirmed category/preferences, brand name, selected product context |

Only discoverable creators/brands and published, discoverable campaigns of discoverable
brands with confirmed requirements are indexed. Private contact/billing fields are excluded.

`scripts/local_search.py` defaults to Docker. Its explicit `--database supabase` mode permits
only read-only actor/query/opportunity/server commands and rejects all indexing/migration
commands. Do not use it as the
Supabase launcher or expect editing the root `.env` to redirect it. For an approved Supabase
backfill, reuse `SearchIndexService` in a separate deployment job. Example job body below;
it is **not executed as part of this handover**.

Prepare an ignored `.env.search.supabase` file with a server-side **writer** `DATABASE_URL`
(psycopg driver and SSL), `EXPECTED_DATABASE_HOST`, and an absolute `SEARCH_MODEL_PATH`
pointing to the pinned downloaded snapshot. Do not paste credentials into SQL or chat.

```python
# Run from repository root using the backend/ML Python environment.
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path("backend").resolve()))
import app.models  # register all mappings
from app.ai.embeddings.search_encoder import E5SearchEncoder
from app.services.search import SearchIndexService

cfg = dotenv_values(".env.search.supabase")
url = make_url(cfg["DATABASE_URL"])
if not cfg.get("EXPECTED_DATABASE_HOST") or url.host != cfg["EXPECTED_DATABASE_HOST"]:
    raise RuntimeError("Confirm the intended Supabase database host first")
if url.host in {"localhost", "127.0.0.1"}:
    raise RuntimeError("This is the Supabase deployment example, not Docker")
model_path = Path(cfg["SEARCH_MODEL_PATH"])
if model_path.name != "fd1525a9fd15316a2d503bf26ab031a61d056e98":
    raise RuntimeError("Use the pinned E5 snapshot")
engine = create_engine(url, hide_parameters=True)
try:
    with engine.connect() as conn:
        revision = conn.scalar(text("SELECT version_num FROM public.alembic_version"))
        if revision != "0014_search_representations":
            raise RuntimeError("Deploy and verify migration 0014 first")
    with Session(engine) as db:
        encoder = E5SearchEncoder(model_path)
        print(SearchIndexService(db, encoder).rebuild())
finally:
    engine.dispose()
```

For a shared pooler host, host equality alone cannot identify the project: also confirm the
project-specific connection username and project reference before running the job.
The writer must have SELECT on source rows and SELECT/INSERT/UPDATE on representations,
including suitable RLS access. The current repository also locks the owning creator,
brand or campaign row with `SELECT ... FOR UPDATE`; PostgreSQL requires appropriate
UPDATE privilege on that parent table for the row lock, even though this backfill never
updates its source values. Use an approved trusted writer/owner for this job, not the
read-only runtime role. Each entity is committed independently; a failed run can
be resumed. Matching source/model/recipe versions are skipped. The API must use the same
model revision and recipe, otherwise Search returns 503 until representations are rebuilt.

After backfill, run the verification SQL and test the API with real authenticated accounts.
Check dimensions, model revision, duplicate-current checks, and missing/stale coverage;
counts alone do not prove every source hash is current. Do not use a frozen account's
missing password as a reason to bypass authentication. Relevance tuning is separate:
English examples were plausible, while Hindi retrieval still needs evaluation.

## Rollback and troubleshooting

- **Wrong revision / objects already exist:** stop and inspect; do not force the version marker.
- **`vector` type/operator class missing:** check the extension and its schema; do not replace vectors with text.
- **Permission denied / zero rows under a reader:** check grants AND RLS for the actual server role.
- **Search 503 after DDL:** model missing, unbuilt representations, changed source text or model/recipe mismatch; schema deployment alone is insufficient.
- **Need schema rollback:** back up representation data first, then execute the complete
  [rollback SQL](sql/0014_rollback.sql). It drops brand/campaign representations and creator
  provenance columns, marks current query-role creator rows non-current, and restores
  revision 0013 and the old creator unique index. It cannot restore deleted vector/history
  data after commit; source marketplace tables are retained.

## Validation evidence and code references

- Alembic migration: [`0014_search_representations.py`](../../backend/alembic/versions/0014_search_representations.py).
- Models: [`search_representation.py`](../../backend/app/models/search_representation.py),
  [`creator_representation.py`](../../backend/app/models/creator_representation.py).
- Backfill: [`search.py`](../../backend/app/services/search.py).
- Storage SQL: [`search_repo.py`](../../backend/app/repositories/search_repo.py).
- Broader feature guide: [README](README.md).
- Docker upgrade → downgrade → upgrade passed; Alembic autogenerate reported zero differences.
- The manual SQL files were also exercised in a disposable local database with vector in
  both `public` and `extensions`: upgrade, verification, duplicate-deployment refusal and
  rollback passed. The temporary database was removed afterward.
- All 1,920 Docker vectors were finite, unit-normalized and 384-dimensional; unchanged rebuild skipped all rows.
- Focused search/migration tests passed. Existing full-suite failures were reproduced on the unchanged baseline.
