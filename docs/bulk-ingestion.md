# Backend raw-data ingestion

This adds a backend command and reusable service, not a frontend upload page.
Input: the Playwright research export ZIP, with per-creator `creator_data.json` and
`scraper_additional_data.json`. It reads ZIP entries without extracting files.
The source schema is required for every provenance type; this is not an adapter
for arbitrary form exports or official API response shapes.

## What changes in migration 0010_bulk_ingestion

- `creator_profiles.user_id` becomes nullable. Imported creators are unclaimed,
  have no login credentials and are not discoverable by default.
- `travel_willingness` allows NULL. Imported unknowns remain NULL; registration
  retains its existing default. Profile image URLs use text to retain full URLs.
- Provisional import keys identify creators and social accounts. Numeric platform
  account IDs remain NULL when not available. A handle key is not a permanent
  Instagram identity: rename/claim/reconciliation needs explicit review.
- Content gets a unique import key and source metadata. The existing content
  table associates a post with one creator, so shared posts have multiple rows.
  Canonical shared-post identity is the Instagram shortcode, not those row IDs.
- `ingestion_batches` stores committed import reports and mappings.
- Existing vector tables and auth registration behaviour are preserved. Claims,
  mixed-source identity reconciliation and frontend listings are future work.
- Downgrade is refused when it would discard imported records or unknown values.

## Backend commands

From backend/:

```bash
python -m app.ingestion /path/creator_import.zip --report-dir /path/dry_run
python -m app.ingestion /path/creator_import.zip --report-dir /path/imported --commit --uploaded-by "Your name"
```

The default command is an offline validation/ID-planning run. It does not connect
to the database, so it cannot discover existing database conflicts. A committed
import checks those conflicts and returns the actual mapped IDs. No server or
social API credentials are needed for dry run. Commit uses DATABASE_URL.

UUID5 internal IDs are generated deterministically from the provenance namespace,
platform, provisional account handle and, for content, shortcode. They are NOT
platform numeric IDs. Synthetic records have separate internal identity keys.
An identical ZIP plus provenance is a no-op on repeat. A different ZIP updates
existing imported records without adding duplicate creator/post associations.
Missing captions/metrics do not erase existing values. Existing claimed profiles
are protected. The entire batch is transactional: any database conflict rolls
back all its writes. Imports serialize with a PostgreSQL transaction advisory lock.

## Provenance

The default is PUBLIC_OBSERVABLE. Source metadata must agree with the selected
`--provenance`: PUBLIC_OBSERVABLE, SYNTHETIC, CREATOR_PROVIDED or AUTHORIZED_API.
AUTHORIZED_API requires verified_by_oauth=true in each account's source metadata.
This is trusted local input validation, not independent OAuth verification.
A creator form has CREATOR_PROVIDED provenance; OAuth-retrieved posts have
AUTHORIZED_API provenance. Existing collected records are never relabelled.
Importing a different real source for an existing handle requires identity
reconciliation, rather than silently creating a second real creator.

Do not change this collected ZIP's source labels to import it as synthetic/API.
No inferred language, topics, sponsorship status, rates or audience demographics
are generated. Unobserved sponsorship remains UNKNOWN. Zero is a valid metric.

## Source data and missingness

Full original profile fields, URLs, website and extra profile evidence are retained
in import_metadata. Post URLs, thumbnails, hashtags, count precision, day-only
publication dates and supplemental evidence are retained in source_metadata.
A day-only publication date is not converted into a fabricated exact timestamp.
Observed metric counts can be rounded: retained count_precision records this.
Collection time and publication time are distinct. Metric snapshots use supplied
observation times, not the import clock. Unknown observation times produce no
fabricated snapshot; available profile counts remain in raw profile metadata.
Imported profile completeness_score retains the schema default, not an invented
assessment. Empty topic/language arrays mean not supplied, not verified absence.
Travel willingness is NULL. No email/password or users rows are generated.

Outputs:

- summary.txt: overall counts and missing source-field counts.
- report.json: summary, errors, warnings, proposed/actual mappings and audit.
- creator_missing_fields.csv: per-creator missing source fields; after import,
  actual empty creator-profile columns too. user_id=NULL means deliberately unclaimed.
- post_missing_fields.csv: per-association missing caption, timestamp, numeric ID,
  transcript. Day-only dates may still exist in preserved source evidence.
- id_mapping.csv: handle -> creator/account UUID -> shortcode -> content UUID.

Reports from offline dry runs contain proposed IDs and no database audit.
Successful import reports contain actual IDs and missing_database_fields. A replay
returns the previously committed audit, with records_written=0 for this invocation.
Import errors leave the dry-run report available and exit nonzero.

## Validation

62 unit/contract tests passed in the build environment, including existing auth
checks. The full source dataset was validated offline and imported/replayed in a
SQLite transaction test harness (114 profiles, 114 accounts, 4,198 associations;
113 metric snapshots; 0 users; all 114 travel willingness values NULL).
The harness substitutes JSONB compilation and the advisory-lock function only;
it does not verify PostgreSQL's actual locking or migration execution.
14 PostgreSQL tests were skipped because TEST_DATABASE_URL was unavailable.
The suite includes a PostgreSQL bulk-ingestion test and migration metadata tests:

```bash
TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest tests/integration/test_migrations.py
```

Run these against an explicitly designated test database. The test fixture uses
isolated schemas and transaction rollback. Offline Alembic upgrade SQL and the
linear migration chain were checked. This package has not modified the user's
local Docker database.

## Boundaries

No embedding/classification import is included yet. The raw IDs provide the join
keys for the next integration step. A frontend creator list/search is not added.
The command accepts one declared provenance per ZIP; split mixed-origin batches.
ZIPs are limited to 20,000 entries / 1 GB declared uncompressed total, and creator
JSON files to 20 MB. No referenced URLs are fetched and no video is downloaded.

## Uploader audit

Every database import requires --uploaded-by with a name of 1–120 characters.
The name is stored in ingestion_batches.report.uploaded_by and in exported
JSON/text reports. The batch's created_at column records its creation time.
This is self-reported attribution, not an authenticated user identity. A replay
preserves the original uploader and identifies the current requested_by in the
returned report. No new migration is needed because the batch report is JSONB.

```sql
SELECT created_at, source_name, report ->> 'uploaded_by' AS uploaded_by,
       report -> 'summary' AS summary
FROM ingestion_batches ORDER BY created_at DESC;
```
