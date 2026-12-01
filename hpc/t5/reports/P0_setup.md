# P0 · Branch, throwaway database, environment record

Topic 5 (owner: Manjusha) · 27–28 Nov 2026 · branch `Manjusha-Data-pipeline-workflow`

**Status:** done. Throwaway restored and checked; scoring-v2 registered and activated in
Manjusha's terminal (typed phrases); `match_ranker show` → `active scoring-v2@9f2c8675de31`.
**Baseline for P1 onward: manifest `f05b43372ea7…` (working state after activation). Superseded in P1b by `49291dadb51f…` (after Alembic 0020; see `P1b_sync_main.md`).**

## Branch plan

```mermaid
gitGraph
  commit id: "51e6148"
  branch releaseHPC
  checkout main
  commit id: "2c72438 · 399aefb · 69afdfe"
  commit id: "0143c7c (origin/main)"
  branch Manjusha-Data-pipeline-workflow
  checkout Manjusha-Data-pipeline-workflow
  commit id: "T5 P0: guard, throwaway, report"
  checkout releaseHPC
  merge Manjusha-Data-pipeline-workflow id: "PR only (no direct push)"
```

| Branch | SHA | State on 27 Nov |
|---|---|---|
| origin/main | `0143c7c` (contains `0e5adc7`) | base of this branch |
| origin/releaseHPC | `51e6148` | 4 commits behind main, 0 ahead |
| Manjusha-Data-pipeline-workflow | from `0143c7c` | merges into releaseHPC by pull request only |

Commits on main not yet on releaseHPC: `0143c7c`, `69afdfe` (Az-3 deploy tooling), `399aefb`,
`2c72438` (LangGraph F12). CI checks on releaseHPC were not read: `gh` is not installed (see the
optional note at the end).

## 1 · Environment

| Item | Value |
|---|---|
| Git SHA (base) | `0143c7c165391f7c1c449c62f2c5847bca4990a9` |
| Branch | `Manjusha-Data-pipeline-workflow` |
| Python (backend venv) | 3.13.5 |
| Python (T5 reporting venv `hpc/t5/.venv`) | 3.13.5, matplotlib 3.10.7 (`hpc/t5/requirements-t5.txt`) |
| CPU model | Intel(R) Core(TM) i5-6300U CPU @ 2.40GHz |
| Cores (physical / logical) | 2 / 4 |
| RAM (host, GiB) | 15.9 |
| Docker Engine | 29.8.1 · VM: 4 CPUs, 7.7 GiB |
| PostgreSQL (throwaway) | 17.11 (Debian 17.11-1.pgdg12+2) |
| pgvector (throwaway) | 0.8.7 |
| Image | `pgvector/pgvector:pg17` @ `sha256:7d0a41464797aeb9862dfdc0bbf1526b82cfd324cdd8036df19e3545f4a9ccb8` |
| Throwaway | container `bb-t5-throwaway`, `127.0.0.1:56450/bb_t5_throwaway` |
| encoder_revision | `fd1525a9` (unchanged) |
| Alembic heads on this branch | one: `0019_active_role` (`0019_caption_prose_groups` is not on this branch; it exists only on `origin/feature/content-understanding*`) |

## 2 · Data source

| Item | Value |
|---|---|
| Data source | **Supabase public schema, read-only dump 2026-11-28** (`pg_dump -Fc --no-owner --no-privileges --schema=public`, pg_dump 17.11, server PostgreSQL 17) |
| Dump file | `C:\bb_dumps\supabase_public_20261128.dump` · 86.2 MB · 301 objects |
| Dump SHA-256 | `d20946318f054937358b6a803d429e8dadeb0ef885c3a65a2348da7488661399` |
| Alembic | `0019_active_role` in the dump (handoff said 0018) → `alembic upgrade head` on the throwaway: no revision applied (0019 → 0019) |
| Manifest SHA-256, data as restored | `b36ecbdf582cb829a009ad86a8c0756d65fe5725270652b7a70775b1a986107c` (45 model tables: `[rows, max(id::text)]`; `model_versions` = 3) |
| Manifest SHA-256, working state (baseline for P1+) | `f05b43372ea7ae4d09b7cf0c30f1f4a0d5f43896eaa332a56af1399dd845b9f9`: after scoring-v2 registration (`model_versions` = 4). Verified: `model_versions` is the only table that differs, and leaving out its `match_ranker` row gives `b36ecbdf…` again |
| Reconciliation | `model_tables` 45 · `missing_in_db` [] · `db_only_tables` [`alembic_version`] |
| Not the LOCAL COPY | the LOCAL COPY (`127.0.0.1:55440/brandbridge`) has no container on this machine and no dump; counts differ from the handoff figures |

**Data handling:** the dump holds real user data. It and the full manifest (with max ids,
`C:\bb_dumps\P0_manifest_full.json`) stay in `C:\bb_dumps`, outside the repo. Delete the dump,
`P0_manifest_full.json` and the container (`docker rm -f -v bb-t5-throwaway`) after **6 Dec 2026**.
The repo keeps row counts only (`reports/data/P0_manifest.json`); no rows, emails or names are
printed or stored.

### How the throwaway was built

```mermaid
flowchart LR
  S[("Supabase<br/>public schema")] -->|"pg_dump 17, READ ONLY snapshot<br/>(SET TRANSACTION READ ONLY checked)"| D["C:\bb_dumps\<br/>supabase_public_20261128.dump<br/>sha256 d2094631…"]
  D -->|"sha256 pinned · docker cp"| C["bb-t5-throwaway<br/>pgvector pg17 · 127.0.0.1:56450"]
  P["00_prepare.sql<br/>stub roles + vector in public"] --> C
  C -->|"pg_restore --no-owner --no-privileges<br/>skip: SCHEMA public entry"| R[("bb_t5_throwaway<br/>alembic 0019_active_role")]
  R -->|"alembic upgrade head (no-op)<br/>ANALYZE"| M["manifest.py<br/>SHA b36ecbdf… (as restored)"]
  R -->|"match_ranker register + activate<br/>(Manjusha types the phrases)"| V["active scoring-v2@9f2c8675de31"]
  V --> M2["manifest.py<br/>SHA f05b4337… (baseline P1+)"]
  G{{"guard.py: 127.0.0.1/localhost only,<br/>never the LOCAL COPY"}} -.-> C
```

Skipped or stubbed when restoring (from `pg_restore -l` and the schema definitions):

| Object | Action | Why |
|---|---|---|
| `SCHEMA - public` entry | skipped | `public` already exists in a new database |
| roles `anon`, `authenticated`, `service_role` | stubbed (NOLOGIN) | as in the freeze notes; the dump itself has 0 references to them |
| extension `vector` | created in `public` first | the dump has no EXTENSION entry; columns are typed `public.vector(384)` (6), 0 references to an `extensions` schema |
| 5 × `ENABLE ROW LEVEL SECURITY` | restored as is | no policies in the dump (0 `CREATE POLICY`) |
| `auth.`, `storage.`, `extensions.`, realtime, vault, graphql | nothing to do | 0 references |

## 3 · Row counts per table

Counts only (no row contents), working state after activation (manifest `f05b4337…`). The
manifest SHA also covers `max(id::text)` per table, which is kept outside the repo.

![Rows per table](../figures/P0_rows_per_table.png)

| Table | Rows |
|---|---:|
| creator_content_items | 158,093 |
| creator_availability | 48,911 |
| social_metric_snapshots | 12,752 |
| rate_card_items | 6,831 |
| document_chunks | 4,927 |
| pair_labels | 3,549 |
| social_accounts | 3,283 |
| rate_card_bundles | 2,659 |
| user_roles | 2,001 |
| users | 1,957 |
| creator_profiles | 1,662 |
| creator_preferences | 1,653 |
| creator_representations | 1,381 |
| brand_products | 1,333 |
| documents | 1,088 |
| content_item_predictions | 1,038 |
| campaigns | 650 |
| campaign_requirements | 599 |
| integration_sync_logs | 366 |
| content_item_embeddings | 340 |
| brand_profiles | 339 |
| brand_representations | 326 |
| campaign_representations | 216 |
| social_connections | 90 |
| ai_execution_logs | 7 |
| creator_content_clusters | 7 |
| model_versions | 4 (3 restored + scoring-v2) |
| campaign_discovery_policy | 2 |
| wall_posts | 1 |
| agreements, campaign_competitor_policies, collaboration_outcomes, collaborations, competitor_registry, content_item_human_labels, eligibility_exclusions, experiment_runs, match_evidence, match_scores, messages, proposal_versions, proposals, wall_comments, wall_follows, wall_reactions (16 tables) | 0 each |
| **Total (45 model tables)** | **256,065** (256,064 as restored) |

## 4 · Measurements (also in `hpc/t5/results.csv`)

| item | setting | repeat | wall (s) | run_id | ts_utc |
|---|---|---:|---:|---|---|
| P0_throwaway_restore | pg_restore 86.2 MB + alembic upgrade head (no-op) + ANALYZE | 1 | 51 | P0-restore-20261127T193631Z | 2026-11-27T19:36:31Z |
| P0_ranker_activate | register + activate scoring-v2 (typed phrases) + show + manifest | 1 | 40 | P0-ranker-20261127T195052Z | 2026-11-27T19:50:52Z |

Wall times are from 1 s step timestamps. Restore: create database 01:06:31, copy 01:06:32,
roles + vector 01:06:46, pg_restore 01:06:47, alembic 01:07:16, ANALYZE 01:07:22 (IST). Ranker:
"approver found" 01:20:52 IST (19:50:52Z) to `approved_at` 19:51:32Z. That includes the time a
person took to type both phrases, so it is not a machine timing. Two unrelated stages, so no figure.

## 5 · match_ranker show

| Field | Before (after restore) | After (`--stage ranker`) |
|---|---|---|
| target | `127.0.0.1:56450/bb_t5_throwaway` | `127.0.0.1:56450/bb_t5_throwaway` |
| match_ranker rows | none (the 3 `model_versions` rows are Output01/02/03 candidates) | 1: `scoring-v2@9f2c8675de31`, status `active`, `is_active` true |
| row manifest_sha256 | – | `9f2c8675de31f8798da8127140c7d90c8cf5da9be4cc782c20e06017cb4b6bbd` (= the repo's `scoring-v2.yaml`) |
| approved | – | 2026-11-27 19:51:32 UTC, by an account Manjusha chose (CREATOR role; no ADMIN role exists in the data) |
| note | – | "T5 throwaway bb_t5_throwaway, source Supabase public schema, read-only dump 2026-11-28" |
| **engine_uses** | `default scoring-v1` | **`active scoring-v2@9f2c8675de31`** |
| data manifest | `b36ecbdf…` | `f05b4337…` (only `model_versions` changed: 3 → 4) |

`match_ranker.py` accepts the phrases only from a real terminal (`sys.stdin.isatty()`), so
Manjusha ran this stage herself; the gate was not edited or bypassed.

## 6 · Problems and fixes

| # | Problem | Effect | Fix |
|---|---|---|---|
| 1 | LOCAL COPY not available: no container on port 55440, no dump on disk | could not copy the agreed source | built the throwaway from a read-only Supabase dump instead (Manjusha's decision, 28 Nov); a freeze_v2 plan was dropped |
| 2 | Supabase alembic is `0019_active_role` on 2026-11-28; the handoff said 0018 | `alembic upgrade head` applies nothing | recorded; the script expects 0019 and stops on anything else |
| 3 | The Supabase session pooler ignores the `PGOPTIONS=-c default_transaction_read_only=on` startup option (session showed `transaction_read_only = off`) | first dump attempt stopped by its own check before dumping | approved fallback `--fallback-no-pgoptions`: PGOPTIONS dropped only; the pre-check runs `SET TRANSACTION READ ONLY` and requires `on`; the pg_dump 17.11 binary checked for its `REPEATABLE READ, READ ONLY` snapshot |
| 4 | Port 55450 is inside the Windows reserved TCP range 55428–55527 (Hyper-V/WinNAT; 55440 is too) | `docker run` failed: "bind: access forbidden" | throwaway on **56450**; script refuses a container bound to another port |
| 5 | In the mintty (Git Bash) terminal, feeding `00_prepare.sql` to `docker exec -i` by stdin redirect ended the script silently after `CREATE DATABASE` | empty database, no message | SQL file copied with `docker cp` and run with `psql -f`; `set -E` + ERR trap print `FAILED (exit N) at line L: <command>`; timestamped step lines |
| 6 | Docker Desktop stopped between runs | restore failed at the first `docker ps` (trap printed the line) | Docker restarted; same command rerun with `--reset` |
| 7 | Git Bash rewrites `/tmp/...` arguments for `docker.exe` | container paths would point at a Windows temp folder | `dk()` wrapper with `MSYS_NO_PATHCONV=1`; host paths passed through `cygpath -w` |
| 8 | Table count reported as 47 in chat; the models define 45 | none in files (manifest.py uses `Base.metadata`) | reconciled (grep 45 = metadata 45 = dump 45 + alembic_version); manifest now records `model_tables`, `missing_in_db`, `db_only_tables` |
| 9 | matplotlib not in the backend venv | no figures | separate `hpc/t5/.venv` from `hpc/t5/requirements-t5.txt`; backend venv untouched |
| 10 | Manifest SHA expected to stay `b36ecbdf…` after activation; it became `f05b4337…` | two SHAs for one restore | expected by design (the manifest hashes `model_versions`, and registration adds a row). Verified that it is the only difference; both SHAs recorded; `f05b4337…` is the baseline for P1+ |
| 11 | `TESTING.md` still says the single Alembic head is `0015_content_intelligence` | outdated doc | noted only; not changed in this branch |
| 12 | (P1b, 28 Nov) Branch base `0143c7c` and the throwaway (0019) were 4 commits behind `origin/main` `a9f14a0` (PR #61 AI routing, PR #62 storage slim + Alembic 0020) | baselines would measure the old match-writing path | the 3 local T5 commits were **rebased onto origin/main a9f14a0** (never pushed, no conflicts) and the throwaway was upgraded 0019 → 0020. Manifest `f05b4337…` → `49291dad…` (only the two new empty tables differ). See `P1b_sync_main.md` |
| 13 | (P1b) "Live campaigns" depends on the date the run happens (46 on 28 Nov, 49 on 26 Nov, 17 on 5 Dec) | repeated baselines would measure a shrinking workload | workload pinned in `hpc/t5/flows/workload_pin.json` (as_of 2026-11-28, 46 campaign IDs, pool 1,382); every later run uses the pin |

## 7 · Files added in P0

| File | Purpose |
|---|---|
| `hpc/t5/db/guard.py` | `assert_safe_db(url)`: exits unless 127.0.0.1/localhost and not the LOCAL COPY |
| `hpc/t5/tests/conftest.py`, `test_guard.py` | 18 tests, dead `DATABASE_URL` (Rule A) |
| `hpc/t5/db/dump_supabase_readonly.sh`, `_supabase_env.py` | read-only Supabase dump; connection via env file, errors redacted |
| `hpc/t5/db/make_throwaway.sh` | `--stage restore` / `--stage ranker` |
| `hpc/t5/db/manifest.py` | row counts + max ids → manifest SHA; counts-only copy for the repo |
| `hpc/t5/db/approver_candidates.py` | masked approver candidates, read-only transaction |
| `hpc/t5/figures/make_p0_figure.py`, `P0_rows_per_table.png` | figure above |
| `hpc/t5/reports/data/P0_manifest.json` | counts-only manifest |
| `hpc/t5/results.csv` | C1 header + P0 row |
| `hpc/t5/requirements-t5.txt` | matplotlib for reporting |

## Optional: GitHub CLI on Windows

To read CI checks on releaseHPC and open the pull request from the terminal:

```powershell
winget install --id GitHub.cli
gh auth login
gh run list --branch releaseHPC --limit 5
```
