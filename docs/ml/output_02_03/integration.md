# Outputs 02 and 03 — local candidate shadow integration

> **Current storage (updated 21 November 2026).** After the storage squash
> (`docs/storage_review/PHASE1_RESULT.md`), Output02 and Output03 are stored by the single
> migration `cu_0001_content_understanding`; `0016_output02_03_predictions` and the other
> branch revisions 0014–0019 no longer exist. Stored labels are taxonomy ids, the registry is
> `content_model_versions` (UUID), and the full diagnostic payload is no longer stored. "Phase2
> storage", "Code by phase" and the notes in "Frozen identities" describe the current design;
> the measured results below are the 20 November record (display names shown with their ids).

Scope: the dedicated local Phase3 DB at127.0.0.1:55440 only. No hosted/frozen/
training database, production routes, deployment, activation, retraining or
threshold refitting. Output04 remains paused. Both background flags default off.

## Frozen identities and runtime dependencies

| Output | Source bundle | Bundle manifest SHA256 |
|---|---|---|
|02|`.local/output_02/runs/output02_20261120T052014625384Z_f8b957a0/lr_full/bundle`|`56b3132dd7ab979132c7561b99b9322cba865acb08e83a24f3f297c79315a37f`|
|03|`.local/output_03/runs/language_20261119T192059324396Z_a9baca6a/bundle`|`d2b3194a107edf31c1da92ebf372465b8a76a0e11343924abc16610da690a785`|

Registry/runtime versions are the source version plus `@sha256:<manifest hash>`:

-02:`output_02_method_01_RULES_CLASSIFIER/output02_20261120T052014625384Z_f8b957a0/lr_full@sha256:56b3132dd7ab979132c7561b99b9322cba865acb08e83a24f3f297c79315a37f`
-03:`language_20261119T192059324396Z_a9baca6a_C1@sha256:d2b3194a107edf31c1da92ebf372465b8a76a0e11343924abc16610da690a785`

Output02 is rules plus the existing standardized LR on384 E5 +13 tabular features.
It does not consume Output01 category/tags/intent predictions as features. The
Output01 prediction ID records the revision/provenance dependency (same post and
caption hash, enforced by a trigger). No embedding is stored or referenced in the
product: the vector comes, in order, from the in-memory hand-off of the same job
(`app/services/content_vectors.py`), the local research table
`research.content_item_embeddings` when present, or a re-encode with the existing
Output01 `runtime_once` encoder path; there is no second encoder loader. Gated/failed parent rows without a vector are
explicitly dependency-ineligible for this backfill, rather than receiving zeros.
The standalone rules runtime still handles #ad/affiliate/gate defaults without a
vector, exactly as in the saved model. A normal missing vector produces a typed
failure, never a guessed commercial label.

Output03 uses the saved C1 char TF-IDF/script-feature model and frozen rules,
including Devanagari disallowing English only. It needs no E5 or Output01 heads.

Pydantic DTOs preserve input ID/index and completed/gated/failed state. The frozen
runtimes still emit display names (`Brand-sponsored`, `Affiliate / marketplace`,
`Hinglish`, `Other Indian languages & dialects` …). The worker maps them once to
taxonomy ids with `app.core.taxonomy.to_id` (`brand_sponsored`,
`affiliate_marketplace`, `hinglish`, `other_indian_languages_and_dialects` …),
including the probability keys; see `docs/taxonomy_audit/id_renames.csv`.
Its score is the uncalibrated raw-top probability, which may belong to a suppressed
non-Organic class; inspect evidence.raw_top_class and decision_reason. Rule and
gate-default scores are null, and rules have no fabricated probability map.
Source fields, content_formats, original_style and creator self-categories are
never updated. Language ISO mappings remain compatibility hints, not verified
campaign eligibility.

Workers are persistent, locked CPU subprocesses using explicitly configured
interpreters: existing pinned Output02 venv for LR; existing brandbridge Python
for the saved Output03 sklearn model. Parents use stdlib/Pydantic only until
explicit initialization. Assets and source helpers are hash-checked before
trusted local joblib loading. There is no network/model-download fallback.

## Phase1 verification

-Output02:392 saved Validation decisions, bands, mappings and review flags matched;
probabilities/raw-top scores checked with absolute tolerance1e-12.
-Output03:200 saved Validation rows matched language/script/source/ISO and scores.
-50 non-Test dry-run inputs:40 existing Validation rows plus10 synthetic edge cases.
Commercial47 completed/1 gated/2 intentional failures; language46 completed/
3 gated/1 intentional invalid-input failure. Missing vectors, malformed input,
emoji, disclosure tags, marketplace text, Hindi and Hinglish were checked.
-Warm inference wall time on CPU:02=0.0711s;03=0.1613s for50 rows. Initialization
and synthetic-fixture encoding are excluded. Parent peak827,490,304 bytes; maximum
completed child248,758,272 bytes. These are separate process maxima, not a summed
concurrent peak. Actual reports are private under`.local/output02_03/integration/`.

Initial one-row commercial calls produced two floating-point threshold-boundary
mismatches. The wrapper now uses the saved classifier's batch prediction path;
all392 decisions match without changing thresholds or weights. This is numerical
parity work, not threshold fitting or a new model experiment.

## Phase2 storage (current)

Migration: `cu_0001_content_understanding` (replaces `0016_output02_03_predictions`).

- `content_item_commercial_predictions`: `commercial_intent_id` (taxonomy id), confidence
  band, score, decider/rule, `sponsored_candidate` (SPONSORED/ORGANIC/UNKNOWN),
  `dependency_prediction_id` (the Output01 row), review/error state and `evidence`. Evidence
  keeps only the four class probabilities keyed by id; rule-decided rows have `{}`.
- `content_item_language_predictions`: `language_group_id` (taxonomy id), script, `iso_codes`
  text[], rule/model source, score, review/error state and `evidence` (script shares, review
  reason, ISO warning).
- Both reference `content_model_versions` by UUID and store the input hash as 32-byte `bytea`.
  Per-row taxonomy/preprocessing/output-schema versions were dropped; they live on the registry
  row. Unique key (item, model_version_id, input_sha256); history is immutable; a trigger
  checks that the model's task matches the table and that labels are taxonomy terms; the
  commercial dependency must be the same post and hash; a completed commercial row needs it.
- Registry: both models remain candidates. Output02 `metrics.validation_status` is
  `not_human_reviewed`; a database check and the service refuse its activation while it is set.
  Activation also records `approved_by`, `approved_at` and a validation report.
- Human labels use one polymorphic reference `(prediction_table, prediction_id)` with
  `prediction_table` in output01/output02/output03, plus the reviewed hash. Heads
  `commercial_intent`, `language_group` and `script`; values are taxonomy ids (scripts keep
  their names). A trigger checks the target exists for the same post and hash. Stale labels
  never override a changed caption revision.
- The original full payloads (120,783 Output02 and 120,940 Output03 rows) were exported to
  Parquet with SHA-256 manifests before the squash:
  `.local/storage_squash/payloads/20261120T205146Z/`.
- Downgrade refuses while content data exists.

Verified on the rebuilt local database: counts, label distributions, 20 random posts and all
dependencies match the pre-squash data (`docs/storage_review/PHASE1_RESULT.md`).

## Phase3 hooks and execution

The three platform adapters call the new composite hook after their existing
commit. All flags off means zero work/SQL. An enabled job runs existing Output01
first (when its own flag is enabled), then03, then02. Each auxiliary failure is
isolated and cannot fail provider sync. If Output01 is disabled and a new input
has no current parent,02 remains pending/dependency-ineligible; the hook does not
silently enable another feature flag. Runtime loading remains lazy.

Explicit backfill is independent of the default-off automatic hook flags:

```bash
source .local/output02_03/runtime.env
# This private file supplies explicit local-only paths; it is not committed.
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python scripts/output02_03_backfill.py \
  --database-url "$OUTPUT01_DEV_DATABASE_URL" --output both \
  --model-version-02 "$BRANDBRIDGE_AUX_VERSION_02" \
  --model-version-03 "$BRANDBRIDGE_AUX_VERSION_03" \
  --batch-size 128 --resume
```

Set the two BRANDBRIDGE_AUX_VERSION variables to the exact registry versions above.
CLI accepts --limit,--platform,--dry-run,
--resume and requires --database-url; no application URL fallback. Both mode
finishes language before the commercial full pass. An initial50-post persistence
pilot per output is preserved separately; the full run resumes those exact hashes.
Only new current revisions are inferred. A source-hash recheck under row locks
prevents stale writes after concurrent caption edits. Each batch commits atomically;
initialization failures do not fabricate prediction rows. Existing failed rows
remain immutable; a corrected input/new model version is required for a new row.

Read-only verifier:

```bash
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python scripts/output02_03_verify.py \
  --database-url "$OUTPUT01_DEV_DATABASE_URL"
```

It checks scope/current coverage, model candidate status, dependencies and typed
band/mapping consistency, writes overall/platform/category distributions and
source-label agreement, and exports300 stratified private captions per output.
Unknown/unmapped source labels are excluded and counted. These are shadow counts
and source agreement, not accuracy. Review samples are balanced across observed
strata rather than representative accuracy samples. All outputs stay under
`.local/output02_03/`; none are committed or uploaded.

## Code by phase

|Path|Purpose|
|---|---|
|`backend/app/schemas/output02_03.py`|Typed input/output states and mappings|
|`backend/app/ml/inference/output02_03.py`|Optional offline persistent-worker runtime|
|`backend/app/ml/inference/output02_03_worker.py`|Frozen prediction calls and typed row isolation|
|`backend/app/ml/inference/output02_03_assets.py` + selection JSON|Pinned model/source checks|
|`backend/app/models/output02_03_storage.py`|The two prediction mappings (ids, UUID registry, bytea hash, evidence)|
|`backend/alembic/versions/cu_0001_content_understanding.py`|Schema, triggers, polymorphic human labels, RLS and guarded downgrade|
|`backend/app/models/output01_storage.py`|Registry (`ContentModelVersion`) and human labels|
|`backend/app/core/taxonomy/`|Taxonomy JSON and `to_id` mapping of runtime display names|
|`backend/app/services/content_vectors.py`|In-memory Output01 → Output02 vector hand-off|
|`backend/app/schemas/output02_03_review.py`|New-head human-review DTO|
|`backend/app/repositories/output02_03_repo.py`|SQL only, no commits|
|`backend/app/services/output02_03_storage.py`|Atomic persistence, registration and revision-aware reviews|
|`backend/app/services/output02_03_shadow.py`|Default-off ordered hook and dependency reuse|
|`backend/app/services/output02_03_audit.py`|Read-only verification, summaries and review sampling|
|`scripts/output02_03_backfill.py` / `output02_03_verify.py`|Guarded local CLIs|
|`backend/app/adapters/{instagram,youtube,bluesky}/social_data_adapter.py`|Post-commit composite-hook call|
|Existing registry DTO/service, models init, migration tests, viewer head guard|Backward-compatible task/schema support|
|`.env.example`|Off defaults and explicit optional asset/interpreter settings|

## Tests and limits

Scoped command (only the dedicated localhost:55439 disposable URL is accepted):

```bash
OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 /opt/anaconda3/envs/brandbridge/bin/python \
 scripts/test_output01_storage_local.py --database-url "$OUTPUT01_STORAGE_TEST_DATABASE_URL" --with-output01
```

327 passed in62.44 seconds. Scope includes migration/Output01 storage/shadow and
all test_output01_* unit tests plus new auxiliary runtime/storage/shadow tests.
An earlier run had325 passes and two test failures: the old downgrade test used
-1, which now targets0015 rather than removing revision support; the subprocess
lazy-import test needed explicit PYTHONPATH. Both were corrected and rerun.
No backend-wide suite claim or provider API call is made.

## Deliberately unresolved before activation

1. Creator language_mix/commercial_mix are designed, not computed. Existing
creator_content_analysis is Output01-shaped and has no dedicated mix fields.
Propose a separately approved additive JSON extension or an explicit generic
analysis structure; do not overload category_shares/top_tags. No aggregate table
or schema change is made in this task. *Resolved: per-creator mixes are in
`creator_content_snapshots` (see `docs/ml/content_understanding/phase4.md`), and
`creator_content_analysis` was dropped.*
2. How/when to map candidate sponsored values and language into existing source
columns requires explicit activation, provenance and product decisions. No
competitor exclusion or language hard filter is activated.
3. Output02 needs an adequately sized independently reviewed development reference;
its earlier392 Validation labels were mostly AI-derived, with only4 confirmed
rows under the requested labeller filter. Both runtime parity and full shadow
coverage say nothing about real-world accuracy.
4. Platform paid-partnership flags are supported as explicit typed runtime inputs.
This source-revision policy hashes caption/stored hashtags; the shadow copy does
not add unversioned provider flags as new hidden features. Future flag syncing
requires an explicit revision policy before activation.

## Additional verification commands

After the storage/runtime suite, the read-only audit and ordered-hook fixtures were
added. The audit fixture proves excluded metadata never loads captions and reports
missing reference denominators as unavailable rather than zero accuracy. The hook
fixture proves Output 01 → 03 → 02 ordering and that a language failure cannot
prevent the commercial step.

```bash
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python -m pytest -q \
  backend/tests/unit/test_output02_03_audit.py \
  backend/tests/unit/test_output02_03_runtime.py
```

Result: 7 passed. This includes the five runtime fixtures already in the earlier
327-test suite, plus two new audit/hook fixtures; it is not 334 distinct tests.
The disposable wrapper now includes both files for future executions.

Focused lint command:

```bash
/opt/anaconda3/envs/brandbridge/bin/ruff check \
 backend/app/ml/inference/output02_03.py \
 backend/app/ml/inference/output02_03_assets.py \
 backend/app/ml/inference/output02_03_worker.py \
 backend/app/schemas/output02_03.py backend/app/schemas/output02_03_review.py \
 backend/app/models/output02_03_storage.py \
 backend/app/repositories/output02_03_repo.py \
 backend/app/services/output02_03_storage.py \
 backend/app/services/output02_03_shadow.py \
 backend/app/services/output02_03_audit.py \
 backend/alembic/versions/cu_0001_content_understanding.py \
 scripts/output02_03_backfill.py scripts/output02_03_verify.py \
 backend/tests/unit/test_output02_03_runtime.py \
 backend/tests/unit/test_output02_03_audit.py \
 backend/tests/integration/test_output02_03_storage.py \
 backend/tests/integration/test_output02_03_shadow.py
```

## Measured final local results — 20 November 2026

Full scope: 120,940 posts / 1,226 creators in the previously allowlisted local
copy. No excluded captions were loaded. The dev copy already contains zero
protected/Test/external roles; the frozen exclusion policy was reapplied before
caption reads. This is not a claim that the original full v2 has zero exclusions.

|Output|Eligible current revisions|Completed|Gated|Failed|Recorded coverage|
|---|---:|---:|---:|---:|---:|
|02 commercial|120,783|120,756|0|27|100%|
|03 language|120,940|119,427|1,500|13|100%|

Coverage means a persisted typed outcome, including explicit failures, not a
successful label on every post. Output02 excludes 157 posts without a matching
current embedding. Its 27 failures are `embedding_input_mismatch`: frozen commercial
preprocessing does not match the pinned embedding input on those rows. No vector
is silently reused against a different input and no replacement label is invented.
Output03 has 13 frozen-model ValueError failures (confirmed by a read-only replay);
these stay failed and need a separately versioned fix if pursued. Both models and
all current history remain frozen; no failed revision is overwritten.

Full pass, excluding the separate successful 50-post pilot per output:

|Output|New rows|Seconds|New rows/sec|Parent peak RSS bytes|Max completed-child RSS bytes|
|---|---:|---:|---:|---:|---:|
|03|120,890|565.714|213.69|114,032,640|247,611,392|
|02|120,733|480.442|251.30|131,678,208|247,611,392|

Memory values are separate process maxima, not summed simultaneous memory.
All 120,733 new commercial rows reused stored embeddings; fallback encoding=0.
(Since the squash, stored embeddings exist only in the local research schema; new posts
use the in-memory hand-off, e.g. 4 of 4 in the 21 November end-to-end run.)

Commercial distribution (stored ids since the squash: organic, affiliate_marketplace,
self_promotion, brand_sponsored): Organic96,063; Affiliate-marketplace3,387;
Self-promotion16,724; Brand-sponsored4,582; failed27. Bands: high5,930 /
medium18,763 / low96,063 / failed27. Deciders: MODEL115,896 / RULE4,860 /
failed27. SPONSORED candidates4,860 (4.024% of120,783 outcomes), ORGANIC96,063,
UNKNOWN19,833; failed27 have no candidate.

Language distribution (stored ids: english, hinglish, hindi,
other_indian_languages_and_dialects, unclear): English72,223; Hinglish19,710; Hindi17,907;
Other Indian languages & dialects9,587; rule-Unclear1,500; failed13. Scripts:
Latin103,577; Devanagari9,090; Mixed5,073; Other Indic1,687; None1,500; failed13.

Source agreement, not accuracy: commercial99,559 /120,783 =82.43%; unresolved
candidates remain in that denominator. Language21,482 /25,163 mapped source
references =85.37%;95,777 missing/unmapped references are excluded and counted.
The JSON/CSV reports contain platform and Output01-category breakdowns.

Read-only verification passed with zero missing eligible current rows and zero
dependency or typed mapping mismatches. Resume dry run skipped all120,940 language
rows and120,783 commercial rows, reported157 missing embeddings, and inferred/wrote
zero new rows. Original post/creator whole-row fingerprints are unchanged.
Output01 predictions121,445; embeddings121,282; human labels0; creator analyses0;
review queue42,066: unchanged. (Embeddings and the review queue are now in the local
`research` schema; `creator_content_analysis` was dropped.) Registry has three candidates, none active.

Private outputs:

- Reports: `.local/output02_03/reports/20261120T070421028225Z/`
- `verification_and_summary.json`: counts, agreement, category/platform cross-checks, review checksums.
- `distribution_counts.csv`: flat count tables.
- `output02_review_300.csv` and `output03_review_300.csv`: 300 unique eligible posts each, captions and blank manual-review fields.
- Full run: `.local/output02_03/runs/20261120T064443835932Z/`.
- Resume proof: `.local/output02_03/runs/20261120T070427942748Z/`.
- Baseline/migration/final fingerprints, parity, failure diagnostics: `.local/output02_03/integration/`.

Both background flags remain false. No routes, activation, source-field updates,
creator aggregate computation, hosted/frozen/training DB writes, model training,
threshold fitting, commit or push were performed.
