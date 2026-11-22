# Content intelligence — test report

Branch `Harshit21-11-2026` on `main` at `2ac7739`, 21 Nov 2026. Commands are in
[TESTING.md](../../TESTING.md#content-intelligence). No captions or creator data appear here; the
freeze creators are called A, B and C.

## Final checks (Phase 5)

| Suite | Command (from `backend/` or `frontend/`) | Result |
|---|---|---|
| Backend unit (×3) | `pytest tests/unit -q` | 625 passed, 41 skipped, each run |
| Backend unit with the staged bundles | `set -a; source ../.local/runtime.env; set +a; pytest tests/unit -q` | 630 passed, 36 skipped |
| Backend integration | `TEST_DATABASE_URL=<empty pgvector database> pytest tests/integration -q` | 33 passed |
| Lint | `ruff check .` | all checks passed |
| Frontend lint | `npm run lint` | 0 warnings |
| Frontend tests | `npm test` | 95 passed (18 files) |
| Frontend build | `npm run build` | built, no warnings |
| Alembic | `alembic heads` | single head `0015_content_intelligence` |
| Models vs migrations | `alembic.autogenerate.compare_metadata` on a database at head | 0 differences |

The skips without bundles are the real-bundle checks (`test_output_runtime_pins.py`,
`test_content_encoder_and_registration.py`) and the existing environment-dependent tests. The
three ML-fixture test files are collected only when torch and pyarrow are installed
(`tests/unit/conftest.py` says so in the pytest header); with them blocked, as in CI's
`requirements-dev.txt`, the unit suite gave 490 passed, 33 skipped (Phase 2).

**Flaky test:** `tests/unit/test_global_search.py::test_creator_identity_does_not_change_global_relevance_or_write`
failed once, in the first unit run after the bundle patch was applied (Phase 1). It then passed in
every later run (about 30 more full unit runs in Phase 1, including runs with a cold bytecode
cache, every run since, and the 4 runs above) and in 29 runs on clean `main`. Not reproduced; kept
as an open item.

## Fix after the local end-to-end test: summaries only for analysed creators

A local run on freeze v2 showed that `refresh-summaries` without `--creator` wrote an empty
`output01` summary to every creator with posts (1,612 of them), which the API then reported as
`stale` instead of `pending`. Fixed: `refresh-summaries` and `build-clusters` need `--creator` or
`--all`; `--all` selects only creators with a current prediction from the selected models;
`--dry-run` writes nothing; `refresh_creator` returns `no_predictions` instead of writing; a
creator with no summary, or a summary with no current prediction behind it, is `pending`.

| Check | Result |
|---|---|
| Backend unit | 629 passed, 41 skipped (4 new tests) |
| Backend integration | 34 passed (1 new: `--all` never touches an unprocessed creator) |
| Lint / frontend | ruff clean; 95 frontend tests passed |
| On freeze v2 | no target refused; `refresh-summaries --all --dry-run`: 19 selected, 1 to write; `--all` kept 19 summaries; a never-processed creator reads `pending` |

## Mayank's files

SHA-256 of the working copy equals `origin/main`, and `git diff origin/main` on them is empty:

| File | SHA-256 (first 16) |
|---|---|
| `backend/app/services/search.py` | `bd7900cccf4b12e6` |
| `backend/app/services/opportunity.py` | `682b46c083b1ad95` |
| `backend/app/repositories/search_repo.py` | `963f51ad01e3b65a` |
| `backend/app/ai/embeddings/search_encoder.py` | `dccddc11c1013af1` |
| `backend/alembic/versions/0013_brand_vertical.py` | `d8c522299d879f7d` |
| `backend/alembic/versions/0014_search_representations.py` | `a52d8ee33d521d46` |
| `backend/tests/unit/test_global_search.py` | `7c9d8e133382ec1c` |
| `backend/tests/unit/test_opportunities.py` | `97dc71d33b8cfec3` |

## Bundle patch (Phase 1)

- `git apply --check` failed only for `backend/tests/integration/test_migrations.py` and
  `backend/tests/unit/test_migration_contract.py`: `main` had already made both tests find the head
  dynamically. The other 24 files applied cleanly; those two were adapted on top of `main`
  (dynamic head kept; 0015 assertions and an explicit `0015_content_intelligence` head check added).
- **Gap fixed on `main`:** `main`'s `EXPECTED_TABLES` in `test_migrations.py` lacked
  `brand_representations` and `campaign_representations` (from 0014). On a database at 0014,
  `main`'s own `test_migrations.py` gave **1 failed, 12 passed** for that reason; they were added here.
- The FK `creator_content_clusters_representation_id_fkey` (dropped by name in 0015) exists after
  upgrading to 0014.
- After the patch: `test_migrations.py` 13 passed, `test_content_intelligence_v2.py` 13 passed,
  `test_migration_contract.py` 1 passed.
- Bundle files vs `changed_files/`: 20 of 26 byte-identical. `creator.py` differs only by `main`'s
  later lines; the two adapted tests; `content_signals.py` (matching guard and stale reasons),
  `output01_crosswalk.json` (filled) and `docs/content_intelligence/README.md` changed by later work.

## Worker smoke test (Phase 2, synthetic data)

Real runtimes (Output01 in the worker environment, Output02/03 in their interpreters) on 3
synthetic captions (English, Hindi, Hinglish) in a throwaway database: 3 × 3 rows COMPLETED; all 3
Output02 rows link to their Output01 row; 3 query vectors; summary refreshed. Labels: food_and_cooking,
health_and_wellness (yoga), health_and_wellness (fitness); Output02 organic for all three (band
`low`, Mohit's rule for Organic); Output03 english, hindi (Devanagari) and **hindi** for the Hinglish
caption (score 0.62; see open items). The synthetic creator was then deleted and 0 rows remained.

## Environment parity (Phase 2)

5 fixed captions encoded with the real Output01 runtime in both environments (worker:
Python 3.12.16, torch 2.6.0, transformers 4.48.3, tokenizers 0.21.0; backend: Python 3.13,
torch 2.15, transformers 4.57): cosine 1.0000000 for all 5 and identical labels for every head.
The comparison with Mohit's CUDA outputs (stored predictions) is still to do.

## End to end on freeze v2 (Phase 4)

Throwaway container from `brandbridge-freeze:v2` (share checksums OK) at
`0014_search_representations`, upgraded to `0015_content_intelligence`, removed afterwards. Before
upgrading: **0 rows** in `creator_representations`, `brand_representations` and
`campaign_representations`. Real models: worker on `.local/venvs/output01`, clusters on
`backend/.venv`. Three real `pool` creators: A (food, Instagram, 30 posts), B (fitness, Instagram,
30), C (Hindi captions, YouTube, 63). `register-models` used the upper-bound training date for
Output01 (open item).

| Step | Result |
|---|---|
| `register-models` | 3 candidates |
| `worker` (3 creators) | 123 posts × 3 outputs, all COMPLETED (0 gated, 0 failed); 123 query vectors; Output02 vector from the same run for all 123; 3 summaries refreshed; 12 s |
| Output02 → Output01 link | 123 / 123 point at the Output01 row of the same post and caption revision |
| Output02 bands | 102 organic/low (MODEL), 15 medium/UNKNOWN (MODEL), 1 high/UNKNOWN (MODEL), 5 high/SPONSORED (RULE) |
| `refresh-summaries --model-ids …` | 3 unchanged |
| `build-clusters --role passage --model-ids …` | 3 creators rebuilt, 4 clusters, encoder `fd1525a9…` |
| `GET /creators/{id}/content-analysis` (creator A) | owner 200, `ready`, no stale reasons, `usable_for_matching` false, 3 candidate models; other user 403; signed out 401 |
| Delete creator B | its 90 predictions, 30 embeddings, 1 cluster and 30 posts removed; A's and C's rows and the 3 models kept |

Summaries (taxonomy ids; category shares of completed posts, language and commercial shares of
all posts with a result):

| Creator | category_shares | content_areas | language_shares | commercial_shares | sponsored_share | sufficient_support |
|---|---|---|---|---|---|---|
| A | food_and_cooking 0.90, travel 0.067, tech_and_gadgets 0.033 | food_and_cooking | english 0.933, hinglish 0.067 | organic 0.667, self_promotion 0.233, brand_sponsored 0.10 | 0.10 | true |
| B | health_and_wellness 0.933, lifestyle_and_daily_life 0.033, spirituality_and_motivation 0.033 | health_and_wellness | english 1.0 | organic 0.867, self_promotion 0.133 | 0.0 | true |
| C | tech_and_gadgets 0.397, education_and_finance 0.365, lifestyle_and_daily_life 0.095, travel 0.048, comedy 0.048, 3 others 0.016 each | tech_and_gadgets, education_and_finance | hinglish 0.746, hindi 0.238, english 0.016 | organic 0.889, affiliate_marketplace 0.063, self_promotion 0.048 | 0.032 | true |

Clusters (current, all `embedding_role = passage`, `label_source = OUTPUT01`, 3 exemplars each):
A food_and_cooking 0.90 (27 posts); B health_and_wellness 0.933 (28); C tech_and_gadgets 0.397
(25), education_and_finance 0.365 (23).

Observations: Output01 truncated the input at 128 tokens for 63 of C's 63 YouTube posts (long
descriptions) and 26 and 15 of the Instagram creators' 30 posts; mean category score 0.97 (A),
0.83 (B), 0.71 (C). Deleting B needed the freeze-only `splits.creator_role` row removed first
(its FK has no ON DELETE).

## Not tested

- Supabase (Prompt 2): the guarded SQL was tested by the bundle author on a Supabase-like database,
  not here.
- Model activation and the approval flow on real data (Prompt 3).
- The parity check against Mohit's stored CUDA predictions (export not yet received).
- `scripts/fetch_models.py` against real Azure Blob Storage (unit-tested with an in-memory store).
- `prune --apply` refused while a worker in another process holds the lock, on PostgreSQL (covered by
  the bundle's integration test of `ContentRetentionService`; the CLI path is unit-tested with a stub).
- The creator card was checked on screen with mocked data only (ready, stale, too few posts, candidate
  preview; light and dark), not against a running backend.

## Open items

Collected with owners in [ARCHITECTURE.md](ARCHITECTURE.md#open-items). Those found by testing:

- **No search vectors in freeze v2:** run the same `encoder_revision` count on Supabase in Prompt 2;
  if also empty, proposal for Mayank: point `SEARCH_MODEL_PATH` at the pinned
  `intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98` encoder folder before the
  first search index build.
- **Output01 training date:** the bundle records none (`manifest.json`, `bundle.json` incl.
  `source_identity`, `preprocessing.json`, `taxonomy.json`, the encoder's `encoder_reference.json` /
  `manifest.json`, `output01_ac_selection.json`). Phase 4 used the upper bound from commit
  `23a50f4d1b13354bbb50be53a287574c94344ac5` (2026-11-19 17:45:29 +05:30), recorded as
  `metrics.trained_at_source = "git_first_commit_upper_bound:23a50f4d1b13354bbb50be53a287574c94344ac5"`.
  **Prompt 3 must use Mohit's exact training date if he provides it**, otherwise this upper bound
  with the same source.
- **CPU vs CUDA parity:** compare Mohit's export of 200 stored Output01 predictions with vectors
  against this branch, per post in the freeze (cosine, label agreement per head), before Prompt 3;
  it does not block the PR.
- **Output01 input length:** 128-token truncation of all YouTube and most Instagram posts. Freeze v2
  stores no YouTube title, so those inputs are the description only; posts the app syncs start with
  the title (model item for Mohit; no change now).
- **Creator deletion on `main`:** `proposals` and `collaborations` reference `creator_profiles`
  without ON DELETE (team decision; not part of 0015).
- **Freeze image:** `splits.creator_role` needs a cascade or a documented removal step in a future
  freeze.
- **Flaky `test_global_search` test** (above).
