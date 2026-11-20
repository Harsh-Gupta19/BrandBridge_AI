# Output01 A+C integration — Phase 3 local shadow

Phase 3 uses a separate persistent local database. It does not activate the candidate,
compute creator aggregates, change marketplace APIs, train models, or touch hosted databases.
The frozen source and annotation/training databases are preserved.

## Migration and input revisions

Start branch: `feature/mohit-work-2026-11-12`; HEAD:
`f40f69bf19ebf1504544c2ff1a3255bb518aef19`.
Migration 0014 is already contained in `origin/feature/mohit-work-2026-11-12`,
so the approved revision design is implemented as `0015_output01_input_revisions`.
0014 has not been amended. No commit or push was performed by this implementation.

The 0014 history triggers reject UPDATE and DELETE of predictions and human labels.
The supersede trigger checks the previous human-label leaf. 0015 keeps the immutable
history triggers and scopes supersession to item/head/input hash. Its downgrade restores
0014's function and removes the new columns/index/constraint. It refuses to conflate
multiple input revisions. Downgrading 0014 drops its history tables/triggers and then the
trigger functions; the vector extension is retained.

The earlier `23a50f4…` commit identifies `mohitgupta1989` as author and committer.
Git metadata cannot establish whether a human or another tool initiated that commit.
The inspected migration chain has one head, now 0015; no conflicting migration was found.

Predictions are unique by `(content_item_id, model_version, input_hash)`. Existing rows
remain immutable. `source_input_revision_v1` hashes exact caption, stored hashtag values,
and preprocessing version through canonical JSON. Thus URL/hashtag edits invalidate a
human review even when preprocessing removes them. Other metrics do not affect identity.
The separate model-text hash is used only to find an exactly matching encoder vector.
A failed preprocessing attempt still has a source revision hash.

A current prediction matches the item's current source hash. Older rows are history,
and an unmatched item is pending. Human labels reference the reviewed prediction and
hash; supersession stays within that input revision. New predictions after a human
review receive `input_changed_after_human_label` in their review reasons. Legacy 0014
human labels remain unmodified with NULL revision columns, so they do not silently
apply to a new input. Embedding uniqueness remains item/encoder revision/input hash.
Future Phase 4 aggregates must use current revisions only.

## Dedicated local database and exclusions

- Container: `bb-output01-phase3-dev-20261119-c39b`.
- Named volume: `bb_output01_phase3_dev_20261119_c39b` (new, persistent).
- Host: `127.0.0.1:55440`; database: `bb_output01_phase3_dev`; user: `bb_output01_dev`.
- PostgreSQL 16 + pgvector; application migration head 0015.
- Credentials are supplied explicitly; examples below intentionally use environment variables.
- Neither `DATABASE_URL` nor application settings are used as a fallback.

The source was frozen v2, `localhost:5435/brandbridge`, PostgreSQL 17.11, accessed
through a repeatable-read READ ONLY transaction as trainer. Source credentials are not
copied. Minimal local users have synthetic identifiers and disabled passwords, and no
provider tokens were loaded.

| Scope | Posts |
|---|---:|
| Original frozen v2 | 155,607 |
| Loaded local pool | 120,940 |
| Instagram loaded | 30,010 |
| YouTube loaded | 90,930 |
| Excluded | 34,667 |

Loaded creators: 1,226; social accounts: 2,203. Provenance: 92,873 public-observable
and 28,067 synthetic posts. Primary exclusion reasons are disjoint: 16,264 internal-Test
identity-component posts, 16,191 source test-only posts, and 2,212 quarantine/gate posts.
Quarantine/gate membership overlaps total 2,278; the additional 66 were already excluded
by identity. Source non-pool/unknown roles are denied. Identity grouping joins source
user IDs, same platform/account identity, and recorded component assignments. All
caption fetches were restricted to the final allowlist; Test caption data was not loaded.
External unseen data was not fetched.

Authoritative local evidence, including exact hashes:
`.local/output_01/phase3/load_report.json` and `exclusion_policy.json`.
Split membership comes from `step2/snapshot_20261118T131611050618Z/membership.csv`
and `creator_component_assignments.csv`, with actual file hashes recorded in the load report.
Private ID allowlists are not copied into public documentation.

## Worker and offline backfill

`OUTPUT01_SHADOW_ENABLED` defaults to false. With it off the hook does no SQL or model
loading. Instagram, YouTube and Bluesky adapters invoke the hook after committing and
refreshing their provider writes. With the flag on, it permits only the dedicated local
DB, schedules a background daemon job, and initializes the runtime once per process.
Initialization/scheduling failures log only safe error types and leave sync successful.
No OAuth/provider calls are needed for the simulated-sync fixtures.

Set these explicitly in the shell used for inference:

```sh
export OUTPUT01_DEV_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@127.0.0.1:55440/bb_output01_phase3_dev'
export OUTPUT01_BUNDLE_DIR="$PWD/.local/output_01/runtime/AC/bundle"
export OUTPUT01_ENCODER_DIR="$PWD/.local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=4 MKL_NUM_THREADS=4
export HF_HOME="$PWD/.local/output_01/phase3/hf_cache"
```

Model version (required CLI value):
`output01_aligned_v13_a92c9d58ccea/aligned_eaca8ad3c39d40f79733/per_head_296798695764e72e7db7382c@sha256:a9776878734bbe4c5ce6ad93dedb904b3a5fdce782b46b1418afad097a5ffe87`.
The registry remains candidate-only with 47 suppressed tags. The immutable master URI
is `gdrive://1QdZDfI2wj7E74trOhoDZckZZCdct-rqA`.

```sh
PY=.local/output_01/runtime_phase1/venv/bin/python
"$PY" scripts/output01_backfill.py --database-url "$OUTPUT01_DEV_DATABASE_URL" \
  --model-version "$MODEL_VERSION" --dry-run
"$PY" scripts/output01_backfill.py --database-url "$OUTPUT01_DEV_DATABASE_URL" \
  --model-version "$MODEL_VERSION" --limit 500 --resume
"$PY" scripts/output01_backfill.py --database-url "$OUTPUT01_DEV_DATABASE_URL" \
  --model-version "$MODEL_VERSION" --resume
```

`--batch-size` defaults to 64; `--platform INSTAGRAM|YOUTUBE` is optional. Dry-run does
not register models, initialize inference, create reports, or write database rows. Resume
rescans in stable UUID order and skips exact stored source hashes, including gated/failed
rows. A process interruption preserves already committed batches. Predictions and exact
captured vectors use one atomic storage transaction per batch. The queue is recoverable
separately; it never invents embeddings for failed or gated rows.

Optional verified-cache reuse:

```sh
export OUTPUT01_VERIFIED_CACHE_ROOT="$PWD/.local/output_01/phase3/verified_caches"
export OUTPUT01_FROZEN_MEMBERSHIP="$PWD/.local/output_01/step2/snapshot_20261118T131611050618Z/membership.csv"
```

Only the existing Train and validation caches were downloaded with the
[Google Drive skill](/Users/mohitgupta1989/.codex/plugins/cache/openai-curated-remote/google-drive/0.1.27/skills/google-drive/SKILL.md).
Each completion/job/file checksum, encoder identity, max length 128, pooling,
normalization, float32/384 shape, finite norms, index order and split membership is checked.
83,394 unique model-text hashes are available. Original vectors were computed on Colab L4;
unmatched texts use the pinned CPU runtime. Reuse does not change labels or access Test.
It is an operational optimization, not a fresh accuracy measurement.

## Review

Threshold: 0.50, uncalibrated; fixed sample seed: `output01_shadow_v1`; deterministic
sample probability: 5%. A CSV includes only unresolved current revisions, captions,
predicted IDs/names/scores, revision IDs/hashes, reasons, and blank correction fields.
Files stay under ignored `.local/output_01/phase3_review/`. They must not be committed.

```sh
"$PY" scripts/output01_review.py export --database-url "$OUTPUT01_DEV_DATABASE_URL" \
  --model-version "$MODEL_VERSION"
"$PY" scripts/output01_review.py import --database-url "$OUTPUT01_DEV_DATABASE_URL" \
  --csv /absolute/path/to/private/review.csv --reviewer-id ACTUAL_LOCAL_REVIEWER_UUID
```

Corrections use canonical taxonomy IDs. Multi-label corrections use JSON lists; `[]`
records an explicitly reviewed empty set. Blank correction cells mean no change. A real
reviewer user must exist locally. Import rejects stale/mismatched revision IDs, then
appends through the human-label storage service. It does not treat AI predictions as
human labels. Per-label commits mean an interrupted import can be partially complete;
review its output before importing again. Spreadsheet formula-like captions are escaped.

## Execution evidence and remaining boundary

Actual pilot/full results, resource use, truncation, queue counts, distributions and
verification are stored under `.local/output_01/phase3/`. These are shadow counts, not
accuracy. Historical experiments/results remain frozen. The first 500-row pilot used the
older model-text-only identity; those rows are preserved as history. The definitive pilot
and full run use source revisions. Historical and current row totals therefore differ.

Phase 4 remains separate: approve activation, current-only aggregates, matching semantics,
review/retention access controls and any hosted migration before implementing them.

## Final execution results — 19 November 2026

Final read-only verification: **PASS**. All 120,940 eligible local posts have a current
prediction revision; none remain pending.

| Platform | Completed | Rule-gated Unclear | Failed input | Total |
|---|---:|---:|---:|---:|
| Instagram | 30,010 | 0 | 0 | 30,010 |
| YouTube | 90,773 | 144 | 13 | 90,930 |
| Total | **120,783** | **144** | **13** | **120,940** |

All 13 failures are malformed stored hashtags rejected by the unchanged preprocessing
contract. They have explicit failed records, no invented labels or vectors, and their
source values remain unchanged. The 144 gated rows have rule Unclear, null confidence,
and non-executed model heads. Every completed current prediction has a matching unit
384-dimensional embedding. Hierarchy/suppression checks found no violations.

There are 121,445 total immutable prediction rows: 120,940 current and 505 historical.
History includes the initial 500-row model-text-hash pilot plus five invalid-input
attempts made before source hashes were retained for invalid inputs. No history was
updated or deleted. There are 121,282 embedding rows, including 499 historical pilot
embeddings. Queue totals are 41,887 current pending reviews and 179 historical entries.
No real human corrections have been imported. Active models: **0**; computed creator
aggregates: **0**. All 1,226 placeholder login users are explicitly inactive. Database
size at verification was 650,845,207 bytes, including raw copied posts and indexes.

The resumed segment processed 89,649 revisions in 1,518.67 seconds (59.03 posts/second),
with reported peak RSS 1,081,901,056 bytes (1.008 GiB). It newly encoded 28,421 unique
inputs; other successful rows reused exact verified/captured embeddings. These reuse
counts describe that segment, not the entire job. Total observed execution time across
pilots, interrupted run and resume was approximately 2,551.64 seconds (42.5 minutes),
including repeated pilot work and resume scans: 47.40 unique final posts/second. The
interrupted process had no final peak-memory report; do not interpret the maximum from
completed reports as a proven peak across that interrupted process.

45,873 of 120,783 completed inputs were truncated at the unchanged 128-token limit
(**37.98%**). Supplied language metadata is absent for all 90,930 YouTube inputs; these
are reported as unknown. The verifier contains the available language breakdown.
These counts and low-score rates are not accuracy estimates, and platform/provenance
mixes should not be interpreted as performance comparisons.

A fresh actual dry-run skipped all **120,940** identical current hashes, planned **zero**
new predictions, and did **not** import/load the encoder. Resume also recovered 23 review
queue entries interrupted after successful prediction persistence. Every downloaded
cache row was checked against the source allowlist: Train 75,346 and validation 9,150,
with zero outside the allowed pool. No Test cache was downloaded.

### Files to open

- `.local/output_01/phase3_review/shadow_review.csv`: private captions, current predictions,
  scores, reasons and blank corrections; 41,887 rows, approximately 55 MB.
- `.local/output_01/phase3_review/shadow_review.counts.csv`: compact distributions and
  completed-row low-score shares; no captions.
- `.local/output_01/phase3_review/shadow_review.summary.json`: corresponding summary and
  explicit denominators; not accuracy.
- `.local/output_01/phase3/implementation_report.json`: consolidated results, source
  identity, artifact checksums, run timings, caveats and test scope.
- `.local/output_01/phase3/verification_20261119T144708276204Z.json`: final integrity check.
- `.local/output_01/phase3/idempotency_dry_run.json`: zero-remaining/no-encoder evidence.
- `.local/output_01/phase3/storage_and_failures.json`: storage facts and failure reasons.
- `.local/output_01/phase3/runs/`: preserved individual run/progress reports, including
  interrupted progress. The resumed-segment report is also preserved separately.

The earlier `shadow_review_final.csv` is preserved as the first full-run export; use
`shadow_review.csv` and its companion summary/counts files as the final deliverable.

### Changed/new code

| Path | Purpose |
|---|---|
| `backend/alembic/versions/0015_output01_input_revisions.py` | Add revision uniqueness and scoped human-review linkage, retaining 0014 |
| `backend/app/models/output01_storage.py` | Matching SQLAlchemy model changes |
| `backend/app/schemas/output01_storage.py` | Reviewed prediction/hash fields in human-label DTO |
| `backend/app/repositories/output01_storage_repo.py` | Revision reads, guarded text fetches and bulk immutable inserts |
| `backend/app/services/output01_storage.py` | Atomic persistence, current-only effective labels and revision review policy |
| `backend/app/core/output01_inputs.py` | Source-revision and exact preprocessed-text hash identities |
| `backend/app/core/output01_preprocessing.json` | Byte-identical pinned preprocessing asset |
| `backend/app/core/output01_shadow_config.py` | Explicit local URL guards and default-off flag |
| `backend/app/services/output01_shadow.py` | Background hook, cached runtime, vector capture and candidate-only worker |
| `backend/app/services/output01_cache.py` | Verified Train/validation-only embedding reuse |
| `backend/app/adapters/{instagram,youtube,bluesky}/social_data_adapter.py` | Post-commit optional hook; unsupported runtime platforms are skipped |
| `scripts/output01_load_dev.py` | Read-only frozen-v2 allowlisted copy into a new empty local DB |
| `scripts/output01_backfill.py` | Required explicit-URL/model CLI, dry-run and safe resume |
| `scripts/output01_review.py` | Private review/summary/counts export and scoped human corrections import |
| `scripts/output01_verify_shadow.py` | Read-only completeness, isolation, hierarchy and vector verification |
| `backend/requirements-output01-shadow.txt` | Optional pinned runtime/database-client environment |
| `backend/tests/integration/test_output01_shadow.py` | Worker, exclusions, interruption/resume and review round trips |
| `backend/tests/{integration,unit}/test_output01_*` and migration tests | Revision/cache safety, up/down/up and schema parity |
| `scripts/test_output01_storage_local.py` | Guarded disposable-DB test runner, expanded for shadow tests |

### Validation and reproducible commands

```sh
export MODEL_VERSION='output01_aligned_v13_a92c9d58ccea/aligned_eaca8ad3c39d40f79733/per_head_296798695764e72e7db7382c@sha256:a9776878734bbe4c5ce6ad93dedb904b3a5fdce782b46b1418afad097a5ffe87'
# Supply TEST_URL only for localhost:55439/bb_output01_phase2_test, never an app DB.
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 /opt/anaconda3/envs/brandbridge/bin/python \
  scripts/test_output01_storage_local.py --database-url "$TEST_URL" --with-output01
# Read-only verification of the separate persistent dev copy:
/opt/anaconda3/envs/brandbridge/bin/python scripts/output01_verify_shadow.py \
  --database-url "$OUTPUT01_DEV_DATABASE_URL" --model-version "$MODEL_VERSION"
```

The scoped suite passed **299 tests** in 92.10 seconds. After the final small hash,
exclusion and export changes, **12 focused tests passed** in 3.25 seconds; the updated
review CSV round trip passed independently, and four cache/hash unit tests passed.
The migration suite includes up/down/up, downgrade history-loss refusal and empty
SQLAlchemy/Alembic metadata diffs. Ruff passed on every changed/new Python path;
`git diff --check` passed. The isolated runtime's `pip check` reported no broken requirements.

An expanded social-adapter/fixture run had 79 passes and 30 failures because existing
local provider sample JSON files were missing: YouTube
`UC6d8aBuqhJeV721ZhUzvfMw.json`, and Instagram `28343405315268585.json` and
`28627587253541998.json`. Those tests were not hidden or weakened, and no provider
calls were made to recreate private samples. The full backend suite was not run.

No activation, hosted migration, matching integration, aggregate computation, source
label repair, new training, commit or push was performed. Review the private outputs
and decide how to handle the 13 malformed inputs before a separately authorized Phase 4.
