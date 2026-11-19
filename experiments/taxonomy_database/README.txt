BrandBridge taxonomy annotation/training database

Purpose
A separate writable local PostgreSQL database derived from frozen v2, the user-supplied taxonomy workbook and saved AI annotations. Never use the production DATABASE_URL. Original v1/v2 containers and annotation files are unchanged.

Scope
95,877 posts from 1,437 pool creators. This comprises 93,205 originally categorized v2 posts plus 2,672 subcategory-inferred parents. There are 57,276 previously finalized annotations within this selected scope and 38,601 partially annotated posts. Import does not complete missing labels. No protected/test content, campaigns, pair labels or OAuth credentials are copied.

Schema
public: source-v2 application schema. Only users, creator_profiles, social_accounts and creator_content_items have selected supporting records; unrelated application tables remain empty.
splits.creator_role: selected pool creator memberships only. Other original split tables are empty.
annotation.content_taxonomy_versions: exact versioned workbook definitions/rules.
annotation.content_taxonomy_terms: 15 category outcomes, 74 subcategories, 90 subject tags, 16 editorial formats, 7 intents, 4 commercial intents and 5 language groups.
annotation.content_annotation_runs: import/model version and provenance.
annotation.content_post_annotations: versioned results, source hashes, field provenance, original labels, weak-label status and relabel-pool metadata.
annotation.dataset_membership: explicit train/validation membership and inclusion source.
annotation.current_post_annotations: current selected result per post.
annotation.training_examples: captions joined to current labels and membership, ready for task-specific dataset exports.
annotation.creator_content_summary: derived category/language counts and annotation coverage, kept separate from the creator's own profile choices.

Important interpretation
The ZIP filename says v1-3; internal taxonomy sheets say v1.0. The stored release ID is user_taxonomy_zip_v1_0_20261118, with the original ZIP SHA-256, to distinguish these meanings.
Existing labels are accepted under the user assumption but retain actual recorded AI/rule provenance; they are not relabeled human verified.
Mapped subcategories, subject tags, formats and commercial intent remain rule/weak outputs. Fields can be missing. A finalized earlier annotation does not mean every new taxonomy field has been manually checked.
Unclear is an explicit supported taxonomy outcome, not a substitute for missing work. Historical v1 AI category judgments are retained in original_labels.v1_ai_annotation where available.
The workbook language mapping (including hi-latn -> Hinglish) is preserved as a mapping. Latin script itself does not prove Hinglish. Script is separately computed from the original caption by a Unicode rule, with no model call.
Commercial labels do not overwrite original organic_or_sponsored values. Self-declared profile fields are preserved and not overwritten by post-derived labels.
Editorial formats (tutorial/review/skit) are separate from existing profile content_formats (platform deliverables).
The exploratory development split groups linked-user identities and identical captions into connected components. It contains no untouched final Test set. This is not a new benchmark and does not replace earlier frozen experiment splits. No model training was performed.

Storage and access
The chosen holder contains compose.yaml, postgres-data/, inputs/, code/, reports/ and backups/.
Connection: localhost:5436; database brandbridge_annotation_training; read-only user training_reader. Password is in the holder's private .env.training file under TRAINING_READER_PASSWORD. Never commit or share that file.
The postgres administrator password is also private in .env.training. Use it only for intentional annotation/version imports or database maintenance.
Docker container: brandbridge_taxonomy_training_v1.
The database currently uses the locally loaded brandbridge-freeze:v2 image as a PostgreSQL runtime, with an EMPTY initialization directory mounted over its original initializer. The original frozen dataset is never automatically loaded into this database.

Open a SQL shell
  docker exec -it brandbridge_taxonomy_training_v1 psql -U training_reader -d brandbridge_annotation_training

Start/stop
Run docker compose up -d or docker compose stop from the holder folder. Do not use down -v or delete postgres-data.

Backups
backups/brandbridge_annotation_training_v1.dump is a compressed PostgreSQL custom-format backup, not a Docker image. Restore it into a new empty database using PostgreSQL 17 with pgvector available. The original image archive remains in the original v2 package; this holder does not duplicate that large archive.
PostgreSQL login roles/passwords are not part of the pg_dump archive. On another PostgreSQL instance, create a fresh training_reader login and grant CONNECT on the restored database, USAGE on public/splits/annotation, and SELECT on those schemas; set default_transaction_read_only=on. Do not distribute the original secret file.
The compressed inputs/prepared_import.sqlite.gz preserves the complete temporary import staging database; its uncompressed hash was verified before removing the generated scratch copy.
Live PostgreSQL files should not be copied while the database is running. Share a fresh pg_dump backup instead of sharing or syncing an active postgres-data directory.

Versioned changes
Do not overwrite human corrections with a new model run. Insert another run and annotation version, then explicitly select the current result. Per-field sources/confidence remain separate. Unknown labels must be validated against their taxonomy release.
Research migrations use a SEPARATE Alembic version location under backend/alembic/versions/annotation_training and annotation.alembic_version. They do not advance the production application migration head, and are not migrations already applied to Supabase.

Verification
reports/validation.json records import counts, source hashes, source read-only access, real PostgreSQL upgrade/down/upgrade, model/migration drift and split checks. The new fixture/contract tests pass. The broad backend suite had 614 passes, 7 skips and 34 failures in unrelated social integration tests (including missing local saved payload fixtures and existing loader/OAuth issues); those were not changed as part of this work.
