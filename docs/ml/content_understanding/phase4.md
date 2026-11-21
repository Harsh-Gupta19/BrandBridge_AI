# Phase 4 — local creator summaries and connected-account processing

> **Current storage (updated 21 November 2026).** After the storage squash
> (`docs/storage_review/PHASE1_RESULT.md`), snapshots and jobs are created by the single
> migration `cu_0001_content_understanding`; `0017_creator_output_aggregates` and the other
> branch revisions 0014–0019 no longer exist. `creator_output_snapshots` is now
> `creator_content_snapshots` with typed evidence columns, summary labels are taxonomy ids, and
> `creator_content_analysis` was dropped. "Storage and policy", the Output02 vector paragraph
> and "API and creator display" describe the current design; "Measured execution" is the
> 20 November record.

Implemented 20 November 2026. This is local shadow integration, not hosted
activation. The selected Output01 A+C, Output02 rules+LR and Output03 v1 models
are unchanged candidates. No new training, threshold tuning, external social call,
Test inference or source-annotation update was performed.

## Storage and policy

Migration `cu_0001_content_understanding` (replaces `0017_creator_output_aggregates`) creates:

- `creator_content_snapshots`: append-only creator snapshots, unique by creator,
  composite model/policy contract hash and source/prediction/review input digest.
  It stores the three models as `model_version_ids` (UUIDs from `content_model_versions`),
  the policy, the JSON summary (labels as taxonomy ids) and the computation time, plus typed
  evidence for matching: `posts_analysed`, `evidence_category_ids` and `evidence_iso_codes`
  (labels at 20% or more of completed posts, excluding `unclear` and `und`),
  `sponsored_share` (high-band sponsored candidates / completed Output02 posts),
  `sufficient_support` (10 or more completed Output01 posts) and `data_provenance`
  `AI_DERIVED`. Repeated identical refreshes do not create duplicates. Existing snapshots stay
  history. Reads choose a matching current digest where available; otherwise mark
  the previous snapshot stale. A new model contract is pending until refreshed.
- View `creator_content_evidence_current`: the latest snapshot's typed evidence per creator.
  View `content_item_outputs_current`: the latest Output01/02/03 labels per post.
- `content_processing_jobs`: one durable mutable job per social account, requested
  and processed generations, status, attempts, lease/token, safe error and results.
  Generation changes during processing remain pending. Claim uses SKIP LOCKED;
  expired leases recover, three failed attempts require a new enqueue/retry.

The old `creator_content_analysis` table was dropped in the squash (it never held rows).
Profiles' self-selected categories, languages and existing content_analysis JSON are not
overwritten. There is no automatic matching eligibility/competitor-filter activation.

Policy `creator_all_outputs_v1` uses all allowed current posts, all time and all
supported connected accounts. It uses explicitly pinned candidate models, not
MAX(predicted_at) across candidates. Only completed predictions enter each mix;
gated/failed/pending counts and coverage remain separate. Scores do not filter rows.
Each head reports its denominator. Multi-label tag/format/ISO percentages can overlap;
empty tag/format outputs count as observed model empty sets, not human truth.
Language and commercial mix locations in snapshot.summary are:

- `outputs.01.category`, `.subcategory`, `.subject_tags`, `.editorial_format`, `.intent`;
- `outputs.03.language_group` (language mix), `.script`, `.iso_languages`;
- `outputs.02.commercial_intent` (commercial mix), `.confidence_bands`,
  `.high_band_sponsored` (a candidate, not proof of payment).

All label `id` values in the summary are taxonomy ids (for example `food_and_cooking`,
`hinglish`, `brand_sponsored`); display names come from `GET /api/v1/taxonomy`. Scripts and
ISO codes keep their own values.

Current same-model/same-prediction/same-input human corrections take precedence per
head. Stale reviews do not apply. A changed reviewed category invalidates unreviewed
model subcategory/tags in the effective summary. A reviewed language group does not
retain incompatible model ISO hints. Other-language ISO hints become unknown when
that group is corrected without independent language evidence. Missing per-head
values are not negatives. Model suppression stays a model availability limitation.
A ten-completed-post support indicator is advisory only, per output.

Writers use repeatable-read transactions and per-creator locks. Only current source
hashes and selected model versions contribute. Read-time digest comparison exposes
staleness after source edits, new posts, reviews or prediction changes. Review
services schedule recovery after a committed correction. After a model change,
explicitly refresh/re-enqueue under the new contract; historical data is preserved.

## Connected account flow

Login alone does not reclassify a creator. Existing Instagram/YouTube adapters save
the connected account and posts, commit, then invoke the composite post-sync hook.
With CONTENT_PIPELINE_ENABLED=true, this hook queues durable work instead of the
old in-memory inference job. A local worker performs Output01 ->Output03 ->Output02
in bounded batches, then refreshes the creator summary across all its accounts.
Same hash/model skips existing outcomes, including failures. Source edit ->new row.
Failures cannot undo an already committed provider sync. Missing assets are safe
job failures; retries retain committed batches.
The hook runs after the raw sync commit: a crash in the narrow commit-to-enqueue
gap needs the next sync or an explicit enqueue. The queue is durable once inserted;
this is not a transactionally coupled provider outbox. Failed model rows stay immutable;
a versioned fix is needed to reclassify the same failed input/model revision.

Output02 model inference needs the matching Output01 vector. In the same job it is handed
over in memory; otherwise it comes from the local research table when present, or is
re-encoded. No vector is stored in the product. Gated/failed Output01 parent rows have no
vector and remain dependency-ineligible under this pipeline;
the standalone rule runtime can support additional rule-only cases but this flow
does not silently change the saved bulk dependency policy.

Default flags stay false in .env.example. The explicitly enabled private local
configuration is `.local/content_phase4/runtime.env`; it sets DATABASE_URL to the
same guarded localhost55440 DB for the backend, with no hosted fallback. The worker
uses the existing offline pinned Output01 environment; auxiliary workers keep
separate pinned interpreters. Its durable jobs survive worker exit; restart the
worker after a machine/session restart. No OS-level auto-start service is installed.

Fresh creators need an active local user and an OAuth-verified Instagram/YouTube
account. Admission checks every connected identity against the pinned caption-free
protected identity snapshot before fetching captions. Known pool creators retain
the research allowlist. Known blocked creator/user/account identities remain denied
under new profile IDs. The snapshot covers394 creators/users and645 platform
identities; absent/corrupt metadata fails closed. It covers known frozen v2/internal
Test identities, not an unidentified external dataset whose identities were never
provided. Extend exclusions before importing such a dataset. Bluesky remains outside
these models' supported local pool and is not silently admitted.

## API and creator display

`GET /api/v1/creators/{creator_id}/content-analysis` is CREATOR-authenticated and
owner-only (403 for another creator). Pydantic response includes pending/ready/stale/
disabled, computation time, model versions (text, resolved from the registry UUIDs), the
summary and the typed evidence fields (`posts_analysed`, `evidence_category_ids`,
`evidence_iso_codes`, `sponsored_share`, `sufficient_support`). It does not run inference or
write. It returns disabled with the feature off without requiring private ML assets.

The creator setup Content page can show a read-only Content insights card with
category/language/commercial mixes, coverage, refresh and stale/pending messaging.
Set VITE_CONTENT_ANALYSIS_ENABLED=true in the local frontend process. The card shows
taxonomy display names from `GET /api/v1/taxonomy` and falls back to readable ids if that
request fails. It uses shared
API/useApi, request cancellation, theme tokens and i18n; no form choices are changed.
The earlier private model viewer remains sample-based; it does not silently change
to stored profile aggregates or show protected posts.

## Local commands

From the repository root; these explicitly select the local DB. No credentials
belong in this document. The private env file exports the existing offline assets,
new metadata path/hash and local feature flags.

```sh
source .local/content_phase4/runtime.env
# Refresh all allowed creator snapshots, without model inference:
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python scripts/content_understanding.py \
 --database-url "$OUTPUT01_DEV_DATABASE_URL" refresh
# Durable worker (one watcher was started during implementation):
PYTHONPATH=backend:. .local/output_01/runtime_phase1/venv/bin/python scripts/content_understanding.py \
 --database-url "$OUTPUT01_DEV_DATABASE_URL" worker --watch
# One bounded worker pass or an explicitly requeued account:
# worker --max-jobs 1
# enqueue --account-id ACTUAL_LOCAL_ACCOUNT_UUID
```

Start/restart the actual local API process with that same environment, e.g.:

```sh
source .local/content_phase4/runtime.env
PYTHONPATH=backend /opt/anaconda3/envs/brandbridge/bin/python -m uvicorn app.main:app \
 --host 127.0.0.1 --port 8000
```

Do not start a second process on an occupied port. This does not configure or prove
real OAuth credentials/redirect registrations; preserve the existing connection
flow. The implementation did not sign in as a user or perform live OAuth.
For the local frontend, launch with VITE_CONTENT_ANALYSIS_ENABLED=true and its
normal API base configured to this local backend. Do not enable this flag against
an older hosted backend. All hosted migration/activation is separate.

## Measured execution (20 November record)

After the squash the same 1,226 snapshots were copied to `creator_content_snapshots` with
labels mapped to ids and typed evidence computed; all matched, and 20 sampled creators read
as current with identical recomputed summaries (`docs/storage_review/PHASE1_RESULT.md`).

- Dedicated disposable migration up/down/up and ORM/schema parity passed; local
  upgrade also returned no metadata diff. Backup before0017 is
  `.local/content_phase4/dev_before_0017.dump`; SHA and archive-list verification
  are recorded in backup_manifest.json. Populated downgrade refuses history loss.
- 1,226 snapshots stored for120,940 approved posts. Original raw post/creator
  fingerprints and prediction/vector/review counts stayed unchanged. All model
  registrations remain candidates; no source field or product filter changed.
- Output01 totals:120,783 completed,144 gated,13 failed.
- Output02 totals:120,756 completed,27 failed,157 missing-dependency/pending.
- Output03 totals:119,427 completed,1,500 gated,13 failed.
- Read-only verification reconciled every snapshot's status/denominator counts and
  recomputed ten deterministic snapshots. Safe per-creator mix CSV contains no captions.
- Simulated adapter post-commit enqueue completed all outputs for30 existing posts:
  all were exact-revision skips; no additional predictions or summary duplicate.
- Real offline smoke:three new synthetic posts under a fresh OAuth-verified creator
  fixture were admitted, all three models completed all three posts, and one summary
  was stored in a disposable schema subsequently rolled back. This was not OAuth,
  training, performance evaluation or a protected-data test.

Private evidence: `.local/content_phase4/verification.json`, `creator_mix_counts.csv`,
`migration.json`, `backup_manifest.json`, `identity_manifest.json`, `sync_smoke.json`,
`real_pipeline_smoke.json`, `worker.log`, scoped/focused/frontend test logs.
No private metadata/captions/assets are committed or uploaded.

## Tests and changed code

```sh
OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 /opt/anaconda3/envs/brandbridge/bin/python \
 scripts/test_output01_storage_local.py --database-url "$OUTPUT01_STORAGE_TEST_DATABASE_URL" --with-output01
# 339 passed. Test URL must be the dedicated disposable localhost55439.
# After small lease safeguards:8 focused Phase4 tests passed again.
cd frontend
npm run lint
npm test
npm run build
```

Backend additions:models/content_analysis.py;schemas/content_analysis.py;
repositories/content_analysis_repo.py;services/content_aggregate.py,
content_pipeline.py,content_scope.py;0017 migration (now part of
cu_0001_content_understanding);content_understanding.py CLI.
Existing review services schedule invalidated summaries;composite hook dispatches
new jobs;creator routes expose owner-only summaries;viewer/backfill head guards and
migration tests recognize0017. Existing social adapters already call this hook.
Frontend adds the optional summary card,typed service response,i18n and tests.
Font CSS import moved to the JS entry so Vite resolves bundled font assets directly.
No model training logic was moved into product routes.

Not implemented:hosted deployment/model activation,matching consumption,automatic
profile overwrites,production deletion/retention policy,unified Output02/03 review
queue,or an OS-managed worker service. Output04 remains paused. Local Phase4 is a
shadow summary pipeline,not authorization for any of those separate changes.

Final frontend checks:83 tests passed; ESLint passed with zero warnings; production
build passed with zero warnings after the font import placement correction. The
actual summary component was inspected in light and dark themes via an isolated
loopback synthetic preview, then the temporary preview entry was removed. Screenshots
are private under .local/content_phase4/preview_light.png and preview_dark.png.

Focused backend lint command:

```sh
/opt/anaconda3/envs/brandbridge/bin/ruff check \
 backend/app/models/content_analysis.py backend/app/repositories/content_analysis_repo.py \
 backend/app/schemas/content_analysis.py backend/app/services/content_aggregate.py \
 backend/app/services/content_pipeline.py backend/app/services/content_scope.py \
 backend/alembic/versions/cu_0001_content_understanding.py scripts/content_understanding.py \
 backend/app/api/v1/endpoints/creators.py backend/app/services/output01_storage.py \
 backend/app/services/output02_03_storage.py backend/app/services/output02_03_shadow.py \
 backend/tests/unit/test_content_aggregate.py backend/tests/integration/test_content_analysis.py
```

## Local processes started and final readiness

At completion the actual local API (8000), frontend (5173, insights flag enabled),
worker watcher and read-only viewer (8765) were running. HTTP checks returned200
for health/frontend/viewer,401 for unauthenticated private analysis, and allowed
the local frontend origin in CORS. No real account login/connection was attempted.
The imported research users are inactive placeholders;register/use a genuine local
account. Provider credentials and redirect registrations remain prerequisites for
real OAuth. Processes need restarting after a session/machine restart.

Frontend restart command from repo root:

```sh
VITE_CONTENT_ANALYSIS_ENABLED=true VITE_API_BASE_URL=http://localhost:8000 \
 VITE_API_PREFIX=/api/v1 VITE_API_MOCKS=false npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173
```

The backup before0017 is361,157,674 bytes, SHA256
`bbd364c6cd701d5c2b8e776c613ede4425c4efd23ff19b5c33d9588d6e6af507`.
No commit,push or deployment was performed. Existing annotations, source database
volumes and frozen model/experiment artifacts were preserved.

### Combined creator findings display

The Content setup page now shows one "What we found in your recent posts" card
when the model integration is enabled, replacing the duplicate legacy findings
and Content insights cards. It includes category/subcategory/tag/format/intent
mixes,language/script/ISO coverage,commercial mix/bands/high-band candidates,
per-output coverage and pending/gated/failed counts. Existing hashtag,platform-post
format and provider-language metadata are retained in an expandable details area
when present,explicitly separated from model subject tags and language. Legacy
analysis progress alerts are not shown as model progress in this card; it polls
the stored model summary pending/stale status. The old card remains the flag-off
fallback. No predictions,source labels or profile form choices were changed.

Creator-screen display preferences:subcategory,subject tags,script mix,ISO language-code
coverage,editorial format and intent are hidden. Category,language and commercial
activity show percentage bars. Full model outputs remain stored and available to
the API;this is solely a display preference,not a model/storage change.
