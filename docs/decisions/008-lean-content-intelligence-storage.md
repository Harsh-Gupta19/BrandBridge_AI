# 008 - Lean Content Intelligence Storage

## Status

Accepted (migration `0015_content_intelligence`)

## Context

Three models built by Mohit label every connected post: Output01 (category, subcategory, subject
tags, editorial format, intent), Output02 (commercial intent) and Output03 (language). The product
needs to store their outputs per post and caption revision, keep history, let people correct a
label, summarise a creator, build content clusters for matching, and run a candidate model beside
the active one.

Mohit's branch (`feature/mohit-work-2026-11-12`) stored this in its own schema: revisions
`cu_0001`…`cu_0003`, a separate content model registry (`content_model_versions`), a
`taxonomy_terms` table, `creator_content_snapshots`, a durable `content_processing_jobs` queue,
three separate prediction tables, history and prune triggers, and a research schema.

## Decision

Store content intelligence in **three new tables** on top of `main`, and extend `main`'s existing
tables instead of adding parallel ones:

- `content_item_predictions` (one table for the three outputs, keyed by `output_type`; one current
  row per post, output type and model version), `content_item_embeddings` (post vectors with their
  E5 role) and `content_item_human_labels` (corrections tied to a caption revision);
- `model_versions` extended into the single registry (task, status, approval gate, encoder and
  taxonomy columns); `creator_content_clusters` extended (creator, role, encoder, model, source
  hash); `creator_content_items` gains `UNIQUE (id, creator_id)` only;
- the taxonomy is the JSON file in `backend/app/core/taxonomy/` (no table), the creator summary is
  `creator_profiles.content_analysis["output01"]`, the work queue and the review queue are queries;
- history is protected by one UPDATE trigger (only retiring a row), deletes cascade from posts and
  creators, and retention is `ContentRetentionService.prune`.

## Alternatives Considered

- **Mohit's eight-table design** (registry, taxonomy table, snapshots, job queue, three prediction
  tables, plus the research schema): complete for research, but it duplicates `main`'s
  `model_versions`, needs a job table that a query can replace, and keeps a second copy of the
  taxonomy that can drift from the file.
- **Writing labels onto `creator_content_items`**: simplest to read, but breaks repository rule 5
  (only the platform adapters write that table) and loses history and per-model shadow runs.
- **One JSON column per post**: no per-model current row, no foreign keys, hard to query for review
  and matching.

## Consequences

- One linear migration after `0014_search_representations`; models and migrations match (compare
  shows no difference) and a guarded SQL upgrade / verify / rollback exists for Supabase.
- Candidate and active models coexist per post; matching reads active models only, and a summary
  from candidate models is never used for matching.
- Writes go through one service (`ContentStorageService`): taxonomy-checked and idempotent per
  caption revision, so a crashed or repeated worker run can simply run again.
- The design gives up Mohit's durable job history and research tables; those stay on his branch,
  which is closed without merging after this work.
- Every stored vector and cluster records its E5 role and encoder revision; one pinned encoder
  (`fd1525a9`) is shared by Output01, search and clusters.
