# Global search: local Docker + multilingual E5

Universal search (A04–A05c) and notifications (A06): see [universal-search-notifications.md](universal-search-notifications.md).

For schema changes, runnable SQL, access control, backfill and rollback instructions for
Supabase, see the [database handover](SUPABASE_HANDOVER.md).

Global search retrieves public brands, published campaigns and discoverable creators by
query relevance. It is not the Opportunities recommender: it does not use a creator's
rate floor to hide a campaign or calculate reciprocal fit. Actor IDs in the local test
harness validate a test scenario and scope its result types. Creator searches return only
brands and campaigns; ranking follows the query text rather than the creator profile.
The authenticated API applies this scope in creator mode. `X-Active-Role` selects a role
only if that role belongs to the authenticated user; the frontend sends its active role.
Without that header, accounts with a creator role retain creator-mode defaults.

## Local setup

Run from the repository root, using the backend virtual environment. Install the backend
requirements and optional `backend/requirements-ml.txt` dependencies first.

```bash
backend/.venv/bin/python scripts/local_search.py configure --freeze-env "/absolute/path/to/.env.freeze"
backend/.venv/bin/python scripts/local_search.py download-model
backend/.venv/bin/python scripts/local_search.py migrate --freeze-env "/absolute/path/to/.env.freeze"
backend/.venv/bin/python scripts/local_search.py index --freeze-env "/absolute/path/to/.env.freeze"
```

`configure` reads `TRAINER_PASSWORD`, verifies that the local trainer connection is
read-only, and saves a mode-600 `.env.search` file (git-ignored). It leaves the root `.env`
and Supabase alone. The launcher only accepts `trainer@127.0.0.1:5433/brandbridge` and sets
the connection before importing the application. Search requests never write to PostgreSQL. Explicit `migrate` and `index` commands use
the local `POSTGRES_PASSWORD` transiently for schema changes and representation writes.
Administrator credentials are not saved to the runtime configuration. An already running backend is unaffected by this launcher.

`download-model` saves an immutable Hugging Face snapshot path in `.env.search`.
Reproduce it with `download-model --revision <commit-hash>`. API requests never download
weights. Model weights remain on disk, but generated embeddings and source text are
stored only in PostgreSQL; there is no local vector or source-manifest cache.

## Creator/brand/campaign test scenarios

List public entity IDs:

```bash
backend/.venv/bin/python scripts/local_search.py actors --kind creator --limit 5
backend/.venv/bin/python scripts/local_search.py actors --kind brand --limit 5
backend/.venv/bin/python scripts/local_search.py actors --kind campaign --limit 5
```

Search with one scenario ID and your text:

```bash
backend/.venv/bin/python scripts/local_search.py query --creator-id <uuid> --text "sustainable skincare"
backend/.venv/bin/python scripts/local_search.py query --creator-id <uuid> --text "vegetarian protein" --kind campaign
backend/.venv/bin/python scripts/local_search.py query --brand-id <uuid> --text "fitness recipes" --kind creator
backend/.venv/bin/python scripts/local_search.py query --campaign-id <uuid> --text "Marathi travel creators" --kind creator
```

This is a local developer harness, not an HTTP identity override. It does not log in as
the actor. Frozen accounts have no usable passwords. Keep the app's login checks intact;
UI sessions need a normal valid account/token for the selected database. Use the CLI for
frozen-account scenarios.

## API and frontend

```bash
backend/.venv/bin/python scripts/local_search.py serve --port 8001
```

Authenticated endpoint:

```text
GET /api/v1/search?q=protein&kind=campaign&limit=10&offset=0
Authorization: Bearer <normal-access-token>
```

Omit `kind` for all three types. `counts` gives relevance-candidate counts per type;
`total` is the count after filtering. Pagination is stable for a fixed corpus. Private
documents, proposals, unpublished profiles and invite-only campaigns are not indexed.
Caller-supplied actor IDs cannot substitute for authentication.

The Search tab is `/dashboard/search`. Point the frontend at this API, with mocks disabled:

```bash
cd frontend
VITE_API_BASE_URL=http://localhost:8001 VITE_API_PREFIX=/api/v1 VITE_API_MOCKS=false npm run dev
```

## Text and ranking

| Type | Text used |
|---|---|
| Brand | Description, industry, vertical, active product name/description/category; brand name is display/keyword-only |
| Campaign | Title, brief (raw brief fallback), objective, confirmed categories, brand name, selected product text |
| Creator | Display name, headline, bio, categories, topics, up to ten recent nonempty captions, 400 characters each |

Campaigns must be `PUBLISHED`, discoverable, owned by a discoverable brand and have confirmed
requirements. Visibility is checked on each corpus read. The caption sample is a search
representation, not a claim to analyze all posts or a 30-day window.

Document inputs use `passage:` in 400-token chunks. Chunk vectors are normalized, averaged
and normalized again to 384 dimensions. Queries use `query:` and are kept only in memory.
The encoder is lazy and loaded once per API process.

## Database representation storage (migration 0014)

| Table | Vector column | Owner |
|---|---|---|
| `creator_representations` | `overall_embedding vector(384)` | `creator_id` |
| `brand_representations` (new) | `embedding vector(384)` | `brand_id` |
| `campaign_representations` (new) | `embedding vector(384)` | `campaign_id` |

Creator storage gains `source_hash`, `encoder_revision`, `recipe_version`, and
`embedding_role`. New tables also include `source_text`, `encoder_name`,
`representation_version`, `is_current` and `created_at`. Each has an HNSW cosine index.
A partial unique index permits one current representation per entity and encoding role.
Old representations remain as history. Rebuilds lock the entity and atomically replace its
current representation; an unchanged source/model/recipe is skipped.

Current Global Search builds **passage** representations for all three entity types.
The schema permits query representations for later opportunity work, but this index does
not generate those or creator content clusters yet.

`index` reads public source text, encodes only missing/changed records and commits each
entity's swap. Source hash, encoder revision, recipe and role determine a representation
version. `SearchIndexService` owns transactions; all vector SQL is in
`SearchRepresentationRepository`. Search itself loads current vectors from PostgreSQL
into working memory and does exact similarity calculation; it writes no files or rows.

Visibility is rechecked against the source tables on every request, even if a hidden
entity has a historical representation. Missing/stale representations or a different
model revision produce a 503 until `index` is rerun; requests never silently use stale
vectors or rebuild them under the read-only account. New-table SELECT grants are applied
to the local trainer role by the migration launcher, not hardcoded in portable migrations.

Lexical relevance uses Unicode-normalized token overlap and a title-phrase boost. Cosine
similarity supplies semantic relevance. Reciprocal-rank fusion, constant 60, combines
lexical and semantic lists within each entity type, then merges them. Search RRF is
different from the harmonic mean used for reciprocal collaboration matching.

`SEARCH_SEMANTIC_FLOOR` defaults to 0.75: a provisional retrieval setting, not a validated
threshold or probability. E5 scores may be high for weak matches. Review top results for
English, Hindi and code-mixed queries, tuning against validation scenarios only. A smoke
test does not establish multilingual quality.

Prebuild representations before serving. Subsequent requests read public records and
stored vectors, encoding only the typed query. The exact-search baseline suits the current
~2,000-record corpus. PostgreSQL remains the source of truth for both text records and
vectors; a query can load them into RAM without maintaining a persistent file cache.

## Code layout

- `repositories/search_repo.py`: source text, actor lookups and representation/vector SQL.
- `repositories/campaign_repo.py` and `creator_repo.py`: existing marketplace queries,
  including opportunity candidate selection and creator lookup.
- `services/search.py`: query relevance, result-type scope, representation version checks
  and explicit rebuilds shared by search and opportunities.
- `services/opportunity.py`: creator eligibility and campaign recommendations.
- `ai/embeddings/search_encoder.py`: E5 text encoding, independent of SQL.

The schema, ORM model, migration and API files stay in their existing layers.
`schemas/search.py` contains both search and opportunity contracts. One CLI,
`scripts/local_search.py`, exposes `query` and `opportunities` subcommands that reuse backend
services. Opportunities reads stored vectors without loading E5 model weights; query encoding
and explicit indexing load the same pinned model when needed.

## Verification commands

```bash
cd backend
.venv/bin/python -m pytest tests/unit/test_global_search.py tests/unit/test_opportunities.py tests/unit/test_migration_contract.py -q
```

Unit tests inject a deterministic encoder; no network/model downloads are needed.
Real E5 + Docker checks run separately via CLI/API. Layers remain route → service →
repository, with the encoder independent of SQL.

## Read-only Supabase testing

Docker remains the default for existing commands. Use `--database supabase` **before** the
subcommand to select `DATABASE_URL` and the pinned `SEARCH_MODEL_PATH` from the ignored root
`.env`. This mode enforces PostgreSQL read-only transactions; it supports only `actors`,
`query`, `opportunities`, and `serve`. Configure, migration, model download and indexing
commands are rejected in Supabase mode. An approved backfill uses the separate writer
described in the [database handover](SUPABASE_HANDOVER.md).

```bash
backend/.venv/bin/python scripts/local_search.py --database supabase actors --kind creator --limit 5
backend/.venv/bin/python scripts/local_search.py --database supabase query --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --text "fashion clothing and jewellery collaborations" --limit 10
backend/.venv/bin/python scripts/local_search.py --database supabase query --brand-id c01af3f4-5e71-51d0-9806-3392eb820fb8 --text "electronics and widgets" --kind creator --limit 10
backend/.venv/bin/python scripts/local_search.py --database supabase opportunities --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --limit 10 --json
backend/.venv/bin/python scripts/local_search.py --database supabase serve --port 8000
```

IDs must exist in the chosen database. UI login requires an existing account/password there.
Read-only serving supports login/search but rejects database writes such as registration and
profile updates. Search needs a completed, current representation backfill; schema changes alone
do not populate embeddings. Creator Opportunities is available through both the CLI and
`/dashboard/opportunities`, backed by authenticated `GET /api/v1/creators/me/opportunities`.

### Supabase verification, 18 November 2026

- Existing migration 0014, representation columns/constraints/indexes, and `vector(384)` types
  were verified read-only. No schema migration was applied.
- The approved writer populated 326 brand, 216 campaign and 1,380 creator representations.
  A SQL write guard restricted this job to representation tables; marketplace source values
  were not updated. All 1,922 vectors are finite, normalized and current. A second run wrote
  zero rows and skipped all 1,922 unchanged records.
- The API returned HTTP 200 for creator search, creator-result restrictions, brand-to-creator
  search and brand-name keyword lookup. The sample creator's Supabase Opportunities returned
  9 suggestions from 24 eligible campaigns after filtering 15 below the creator-side gate.
- Backend: 467 passed, 43 skipped; frontend: 89 passed. Ruff, frontend lint and build passed.
  Existing backend deprecation warnings remain. Geist fonts now load through Vite's asset
  pipeline. Automated tests remained isolated from Supabase; live checks used read-only
  Supabase connections.
- Browser checks verified creator Search returns only brands/campaigns, brand Search returns
  creators, and creator Opportunities displays nine campaign suggestions with reciprocal
  scores. Light/dark themes and the mobile Search layout were checked. These checks used
  temporary authenticated test sessions; the user's own password login still needs to be
  checked in the login page. Incorrect-password handling was checked through the form.
- Legacy bcrypt passwords are accepted alongside PBKDF2 without resetting or rewriting
  stored passwords. Legacy BUSY/AWAY availability values are presented as UNAVAILABLE by
  the profile API without changing their database values.
- Harshit's published test profile was verified in Chrome against Supabase. Before optimization,
  Search took 39.01 seconds and Opportunities 72.53 seconds. After optimization, the first Search
  after API restart took 10.39 seconds (including lazy model loading) and Opportunities 3.11
  seconds. A repeat browser run measured 4.76 seconds for Search and 1.92 for Opportunities.
  Full response payloads matched exactly, including all scores, ordering, counts and
  exclusion reasons; Opportunities still returned two campaigns. Timings vary with the network.
- Creator Search now scopes source SQL to brands/campaigns before fetching creator profiles or
  captions. Opportunities loads confirmed campaign requirements and competitor policies in
  batches, reads the creator's profile/rates/availability/followers once, and fetches source text
  only for that creator and eligible campaigns. Shared competitor evidence covers the widest
  required window; each campaign still applies its own lookback, follower floor and other rules.
  No schema, embedding recipe, scoring weights or database source values changed for this fix.

## Consolidation verification (15 November 2026)

- Reduced the pending change set from 37 files to 33 by merging index services, schemas,
  manual CLI entry points and opportunity instructions into their respective search files.
- All 88 relevant backend tests passed, and changed Python files passed Ruff.
- Seven read-only Docker scenarios produced exactly the same complete JSON before and after:
  creator search, pagination, brand-to-creator search, a forbidden creator-result filter,
  two creator opportunity profiles and a historical opportunity date.
- The unified opportunities CLI also matched its baseline exactly without importing
  `sentence_transformers`; it reads stored vectors and checks the same model/version metadata.
- Database schema, stored vectors, ranking formulas, eligibility and role handling were unchanged.

## Initial local verification (14 November 2026)

- Index: 326 brands, 216 campaigns and 1,381 creators, built with
  `intfloat/multilingual-e5-small` @ `fd1525a9fd15316a2d503bf26ab031a61d056e98`
  (`app.core.content_policy.ENCODER_REVISION`, the one encoder for search, RAG and content
  intelligence; the encoder refuses any other snapshot).
- History: the index was first built (14 November 2026, 1,378 creators) from the Hugging Face
  cache folder `614241f622f53c4eeff9890bdc4f31cfecc418b3`, whose weights are byte-identical.
- Exact brand/campaign names ranked first in smoke tests. English skincare queries
  returned plausible beauty brands/campaigns. One Hindi food query returned weak matches:
  multilingual relevance still needs validation and tuning.
- Real API: 401 without authentication, 200 with a short-lived local test session.
- Search UI rendered actual API results in light and dark themes without page errors.
- Seven new backend search tests passed; frontend lint, 83 tests and build passed.
- Full backend suite: 302 passed, 34 failed, 13 skipped. The unchanged commit reproduced
  the same 34 failure IDs (295 passed), so search introduced no additional failures.
  Failures concern existing integration fixtures/environment. Full Ruff also reports 15
  pre-existing issues outside the changed files. Changed Python files pass Ruff.
- Frontend build retains existing unresolved Geist font-asset warnings.

## Database transition verification

Migration 0014 was tested upgrade → downgrade → upgrade on local Docker before indexing;
Alembic autogenerate showed zero model/schema differences. Supabase was not contacted.
The verified freeze is now an experimental database: its schema revision and derived
rows intentionally differ from the original freeze manifest. The original image and
marketplace source rows remain unchanged. Reloading an image does not reset a named volume.

## Manually test creator opportunities

Run from the repository root. Input: an existing **creator profile ID**, not a user ID.
Output: eligible published campaigns ranked for that creator, review flags and exclusions.

```bash
# Find creator IDs
backend/.venv/bin/python scripts/local_search.py actors --kind creator --limit 20

# Replace the ID to test another creator
backend/.venv/bin/python scripts/local_search.py opportunities --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --limit 10

# Show campaigns excluded by eligibility rules as well
backend/.venv/bin/python scripts/local_search.py opportunities --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --show-excluded

# Optional: hide weak similarities, or emit structured results
backend/.venv/bin/python scripts/local_search.py opportunities --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --min-similarity 0.75 --json
```

The launcher uses the existing ignored `.env.search`, enforces the Docker trainer account
at `127.0.0.1:5433/brandbridge`, and leaves Supabase alone. Configure/index using the
[local setup](#local-setup) first. It never writes embeddings, scores or eligibility
decisions to the database or local files. Refresh stale embeddings explicitly with the
existing search `index` command after changing source text; the recommender reports stale
representations instead of silently mixing versions.

### What happens

1. Read the creator's profile, preferences, active rates, availability and competitor evidence.
2. Select published, discoverable campaigns with confirmed requirements and a discoverable
   brand. Campaigns whose `ends_on` is before the evaluation date are omitted. Future campaigns
   remain candidates. Missing end dates do not exclude a campaign.
3. Apply the existing eligibility rules for each creator/campaign pair. FAIL excludes the
   campaign; REVIEW_REQUIRED keeps it visible with a warning.
4. Read compatible, current E5 passage embeddings from `creator_representations` and
   `campaign_representations`. Creator text includes headline, bio, categories, topics and a
   sample of captions; campaign text includes its brief, categories, objective and product.
5. Compute independent brand-side and creator-side fit scores, then their harmonic mean.
6. Hide campaigns with creator-side fit below 0.5 (the architecture's default gate).
7. Rank by harmonic mean, descending. Ties use the campaign ID for stable ordering.

### Reciprocal scoring baseline

Implemented in `backend/app/services/opportunity.py`, using existing fields and embeddings.
No schema changes, embedding refresh or score-table writes are required. Global search retains
its existing semantic/keyword RRF ranking. The weights below are explicit hypotheses to validate,
not learned weights, calibrated probabilities, or acceptance predictions.

| Signal | Brand-side weight | Creator-side weight | Meaning |
|---|---:|---:|---|
| Semantic | 0.60 | 0.30 | Stored creator/campaign cosine, clamped to [0, 1] for scoring; raw cosine is retained. |
| Category fit | 0.25 | — | Share of requested campaign categories covered by `creator_profiles.categories`. |
| Category preference | — | 0.50 | 1 if an accepted business/product category matches the campaign's brand/product context, otherwise 0. |
| Budget feasibility | 0.15 | 0.20 | Shared `budget_fit(effective_ask, max_rate_inr)` under `budget_stretch_v2`; 1 under the cap, falling to 0.5 at the budget-dependent stretch limit. |

Campaign categories use `campaign_requirements.preferred_categories`, falling back to `category`.
Creator preference context uses `brand_profiles.industry`, `vertical`, and the linked
`brand_products.category`, falling back to the campaign's primary category/content categories
only when business context is absent. This avoids comparing creator niches like `comedy`
against business preferences like `Fashion & Accessories`. Labels are compared case-insensitively
with spaces/hyphens/underscores and `&`/`and` normalized. A complete accepted label may occur
inside a longer business label ("Fashion & Accessories" matches "Fashion & accessories retail");
partial words and inferred synonyms are not matched. Empty inputs mean unknown, not a mismatch.
The matching quote is the lowest active rate for the requested platforms/deliverables,
using the same `matching_rates()` helper as eligibility. The effective ask is the higher of
that quote and the creator's minimum, following main's shared budget-stretch policy. The
stretch limit varies with the cap; it is not a fixed 25% tolerance. A cap is **not** an offered payment;
total campaign budgets are never substituted. The budget signal is omitted when a comparable
rate/cap is missing or currencies are not INR. Existing eligibility still runs first.

For each side: `score = sum(available_weight * component) / sum(available_weights)`.
Missing components remain `null`, and JSON shows their effective weights and `observed_weight`
(the fraction of configured signal weight available). With only semantic evidence, both
utilities reduce to cosine; the response does not pretend to have measured creator preferences.
Free-text values/restrictions, collaboration model, workload, audience/performance and objective-
specific weights are not currently scored because this baseline does not infer unavailable facts.

Final score: `2 * brand_side_score * creator_side_score / (brand_side_score + creator_side_score)`.
It is zero if either side is zero. Candidates below the semantic floor are counted separately
from those below the creator-side gate. JSON contains `brand_side_score`, `creator_side_score`,
`reciprocal_score`, both component breakdowns, `min_creator_score`, and `creator_gate_excluded`.
Review flags remain visible and are not treated as verified facts; budget reviews affect
the budget signal through the shared formula. Other review flags have no additional numeric penalty.

The default semantic floor is 0; `0.75` in the example is a test setting, not a calibrated quality
threshold. The baseline reuses E5 passage vectors; directional campaign-query retrieval, a learned
brand utility model, fairness re-ranking, score persistence and campaign application/detail flows
remain pending. The creator Opportunities API/page is implemented and derives identity from login.

For manual inspection, lower the creator gate explicitly (0 disables filtering by that gate):

```bash
backend/.venv/bin/python scripts/local_search.py opportunities --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --min-creator-score 0 --show-excluded --json
```

### Frozen data and dates

Reciprocal verification on 17 November 2026: all 109 relevant backend tests and changed-file
Ruff checks passed. A read-only Docker test for creator
`00dbbed3-9a8b-5d58-8b37-6c8af63e81cf` found 26 eligible campaigns; the default creator gate
retained 8 and filtered 18. With `--min-creator-score 0`, all 26 were inspectable. Every returned
harmonic score, sort order and count was checked. The leading pair had brand fit 0.9325,
creator fit 0.9662 and harmonic fit 0.9490. These are test results, not validated probabilities.

The default evaluation date is today in UTC. Frozen campaigns can be expired, so an empty or
short list can be correct. For a historical fixture test, specify an explicit date:

```bash
backend/.venv/bin/python scripts/local_search.py opportunities --creator-id 00dbbed3-9a8b-5d58-8b37-6c8af63e81cf --as-of 2026-06-01 --limit 10
```

This adjusts campaign end-date selection and competitor lookback; it is **not** a historical
database snapshot. Profile/rate/availability data and confirmed campaign status remain the
current stored values.

### Suggested manual cases

- Try a fashion creator and a food creator; compare their campaigns and both fit scores.
- Inspect `--show-excluded` for geography, missing platform/rate, language or budget failures.
- A paused creator should receive no suggestions. A blocked brand should never appear.
- A missing creator ID returns a clear error. An unpublished profile must first be published.
- Repeat the same command: results should be stable when data and evaluation date are unchanged.
- Compare the same creator with two similarity floors; only the weaker results should disappear.
- Compare `--min-creator-score 0.5` with `--min-creator-score 0`; inspect why campaigns were gated.
- Confirm reciprocal scores equal the harmonic mean of the returned side scores; a balanced pair
  should beat a strongly one-sided pair even when the latter has higher brand-side fit.
