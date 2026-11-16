# Mayank's `0014_search_representations` only (no 0015, no product vectors)

This takes the repository and Supabase from **`0013_brand_vertical`** to **`0014_search_representations`**, using only Mayank's files.

## Database changes (Mayank's 0014)

| Table | Change |
|---|---|
| `brand_representations` | **New**: 12 columns, `brand_id` → `brand_profiles` (cascade delete), `embedding vector(384)`, `uq_brand_repr_current`, `ix_brand_repr_vec` (HNSW), RLS on |
| `campaign_representations` | **New**: same shape, `campaign_id` → `campaigns` (cascade delete), `uq_campaign_repr_current`, `ix_campaign_repr_vec`, RLS on |
| `creator_representations` | **Changed**: adds `source_hash`, `encoder_revision` (default 'legacy'), `recipe_version` (default 'legacy') and `embedding_role` (default 'passage') plus check `ck_creator_repr_role`. `uq_repr_current` becomes (creator_id, embedding_role). Existing rows are kept as they are. |
| `alembic_version` | `0013_brand_vertical` → `0014_search_representations` |

No data is inserted. The two new tables stay empty until Mayank's search indexer runs, which isn't part of this bundle.

## Files

**`search_0014.patch`** changes 9 files against the GitHub code at 0013. All of them are Mayank's, unchanged:

* `backend/alembic/versions/0014_search_representations.py`
* `backend/app/models/search_representation.py`, `creator_representation.py` and `__init__.py`
* `docs/search/sql/0014_upgrade.sql`, `0014_verify.sql`, `0014_rollback.sql`, `docs/search/SUPABASE_HANDOVER.md`
* `backend/tests/unit/test_migration_contract.py` (head 0014, 14 revisions)

**Local helpers, not committed:**

* `run_0014_supabase.py` runs Mayank's guarded SQL files against Supabase. It refuses to run if the host doesn't match, and needs `--confirm` before it writes.
* `.env.search.supabase.example` is the settings template.

**What I tested on a copy of the GitHub code at 0013:**

* **Patch:** applies cleanly.
* **Tests:** the migration test passes. The full backend suite gives 288 passed, the same as before; the same 34 social-integration tests fail as before.
* **Lint:** ruff is clean.
* **End to end, on a throwaway PostgreSQL 16 database with pgvector, starting at 0013 with one existing creator vector:**
  * preflight → upgrade → a second upgrade is refused → verify, with all checks passing.
  * The existing creator row was kept, marked `legacy` / `passage` and still current.
  * Rollback took it back to 0013.
  * Alembic `upgrade head` produces the same schema as Mayank's SQL; the SQL also turns on RLS.

---

## Prompt for Claude Code (VS Code, opened at the BrandBridge_AI repository root)

Unzip this folder into the repository root first, so that `BrandBridge_search_0014/` sits next to `backend/`.

```text
Goal: add ONLY Mayank's 0014_search_representations to this repo and apply it to our Supabase database
(0013_brand_vertical -> 0014_search_representations), then push the code on a new branch. No 0015, no
product vectors, no data backfill. Everything is in ./BrandBridge_search_0014/ — read its
README_CLAUDE_CODE_PROMPT.md first. Work from the repo root.

Hard rules
- Never open, cat, print or summarise .env, .env.* or .env.search.supabase, and never print a database
  URL, password, key or token. Refer to settings only by key name.
- Do not run `alembic upgrade/downgrade` against Supabase; the helper runs Mayank's guarded SQL files.
  Do not edit the SQL files or the patch.
- Ask me for an explicit "yes" in chat before each of: upgrade, rollback, git commit, git push.
  Read-only commands may run directly.
- Never commit or push to main. Never commit .env*, .local/ or the BrandBridge_search_0014/ folder.
- If any command fails or prints something unexpected, stop and show me the output. Do not improvise
  SQL, override guards, force-push or retry with different flags.

Step 1 — Branch and code.
  git status --short
  git checkout main && git pull
  ls backend/alembic/versions          (the newest must be 0013_brand_vertical.py)
  git checkout -b feature/search-0014
  git apply --check BrandBridge_search_0014/search_0014.patch
  git apply BrandBridge_search_0014/search_0014.patch
  git status --short                   (exactly the 9 files from the README)
If the working tree is not clean, or 0014 already exists, or --check fails, stop and show me.
(Trailing-whitespace warnings from Mayank's SQL files are expected and harmless.)

Step 2 — Tests and lint (ask me before creating backend/.venv if it does not exist).
  backend/.venv/bin/pip install -r backend/requirements-dev.txt
  cd backend && .venv/bin/python -m pytest tests/unit/test_migration_contract.py -q && .venv/bin/ruff check app/models alembic/versions/0014_search_representations.py tests/unit/test_migration_contract.py && cd ..
Report pass/fail; stop on any failure.

Step 3 — Settings. Tell me to create .env.search.supabase at the repo root myself from
BrandBridge_search_0014/.env.search.supabase.example (writer DATABASE_URL with sslmode=require,
EXPECTED_DATABASE_HOST, EXPECTED_DATABASE_USER if using the pooler). Wait until I say it is ready.
Do not create or read that file yourself.

Step 4 — Preflight (read-only).
  backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py preflight --env .env.search.supabase
Show me the full output. Continue only if the last line is
"READY: upgrade --confirm will apply 0014_search_representations". If it says "Already at 0014", skip
to Step 6. If it says STOP, stop. Remind me to take a Supabase backup / confirm Point-in-Time Recovery,
then ask "Apply 0014 to Supabase now?".

Step 5 — Upgrade Supabase (only after my yes).
  backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py upgrade --env .env.search.supabase --confirm

Step 6 — Verify (read-only).
  backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py verify --env .env.search.supabase
Report in a table: revision 0014_search_representations; brand_representations and
campaign_representations exist with embedding vector(384); creator_representations has source_hash,
encoder_revision, recipe_version, embedding_role; indexes uq_brand_repr_current, ix_brand_repr_vec,
uq_campaign_repr_current, ix_campaign_repr_vec and uq_repr_current (creator_id, embedding_role); FKs ON
DELETE CASCADE and the three role checks; zero duplicate-current rows; rls_enabled true on both new
tables; anon/authenticated cannot SELECT/INSERT; creator_representations row count unchanged from
Step 4. Empty brand/campaign tables are expected.

Step 7 — Commit and push the code (only after my yes).
  git status --short
  git diff --stat
Ask "Commit and push these 9 files to feature/search-0014?". After my yes:
  git add backend/alembic/versions/0014_search_representations.py backend/app/models/search_representation.py backend/app/models/creator_representation.py backend/app/models/__init__.py backend/tests/unit/test_migration_contract.py docs/search/sql/0014_upgrade.sql docs/search/sql/0014_verify.sql docs/search/sql/0014_rollback.sql docs/search/SUPABASE_HANDOVER.md
  git commit -m "Add 0014_search_representations (Mayank): brand/campaign representation tables and creator provenance"
  git push -u origin feature/search-0014
Then tell me to open a pull request into main for review.

Step 8 — Summary table: branch and commit, files, tests, Supabase revision before/after, tables created
or changed. Remind me that rollback is
  backend/.venv/bin/python BrandBridge_search_0014/run_0014_supabase.py rollback --env .env.search.supabase --confirm
(drops the two new tables and the four creator columns), and that the new tables stay empty until
Mayank's search indexer is pushed and run.
```
