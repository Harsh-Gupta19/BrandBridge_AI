# Base moved to origin/main 9ec2b6d (PR #64) before the baseline

Machine: **i5-6300U, 2 cores / 4 threads, Windows 10** (this laptop). Throwaway Alembic **0021**
(unchanged), data manifest `49291dad…` (unchanged), schema fingerprint `e0d47096…1b858c`
(recomputed in the baseline pre-flight: unchanged).

## 1. What happened

| When (IST, 28 Nov) | Event | By |
|---|---|---|
| 19:33:40 | uncommitted T5 work stashed (`stash@{0}`: 2 tracked + 48 untracked files) | outside the T5 session |
| 19:33:40–42 | branch rebased onto `origin/main` **9ec2b6d** (PR #64); the 8 T5 commits replayed cleanly (`2b51cd9` → `7720212`) | outside the T5 session |
| 19:33–19:52 | `deploy-worker` fast-forwarded, then back to this branch | outside the T5 session |
| 20:00 | decision: **accept 9ec2b6d as the frozen base**; stash applied (kept as a backup), harness committed (`3fdcdaf`) | user decision |

```mermaid
gitGraph
  commit id: "e59f042 (PR #63, old frozen base)"
  commit id: "b8a2c93 RAG run 3 + Ask data routing"
  commit id: "bef3bd1 RAG run 3 results (F6)"
  commit id: "9ec2b6d PR #64 merge (new frozen base)"
  branch t5
  commit id: "8 T5 commits (rebased, 7720212)"
  commit id: "3fdcdaf flow harness"
```

**Why the base moved (recorded at the user's request):** the freeze after PR #63 (e59f042) was
the agreed plan, and the Topic 5 session did not ask for or run this rebase: no `git stash`,
`git rebase` or checkout was issued from it (its last git action before was the resync commit at
17:48 IST). The reflog shows the stash, the rebase onto origin/main and the switch to
`deploy-worker` within 8 seconds at 19:33 IST, which fits a worker-deployment task run in the
same checkout. It was found at 20:00 IST when the harness files were missing from the working
tree.

**Decision (user, 28 Nov):** keep 9ec2b6d because all four checks pass against the references
(section 3). **From now on: no further rebases or resyncs until the final run unless the user
asks.** Before every timing run, the base is checked with `git merge-base HEAD origin/main`.

## 2. What PR #64 changes (read-only)

| Area | Files | Effect on Topic 5 |
|---|---|---|
| RAG answer path (run 3): prompt v2, router rules, extractive fallback, total deadline, prompt trim | `app/ai/rag/*`, `app/ai/prompts/knowledge_answer_v2.py`, `app/services/knowledge_answer.py`, `knowledge_api.py`, `chunk_search_repo.py` | none on matching; flows A/B/C do not call Ask (RAG is off in the harness) |
| Settings: 6 new `rag_*` fields with defaults | `app/core/config.py` | none (no new env read; the harness settings check still passes) |
| `/health/ready` and a `RAG_STATE` flag set in the lifespan | `app/main.py` | none (TestClient runs without lifespan) |
| RAG scripts and tests | `scripts/rag_*`, `eval_guidelines.py`, 11 test files | none |
| Migrations | – | **none** (still 0021) |

## 3. Tests and checks on 9ec2b6d (Rule A: dead local `DATABASE_URL`)

| Suite | Result | Note |
|---|---|---|
| backend `tests/unit` | 1,685 passed, 38 skipped, **5 failed** (204 s) | the 2 known failures (Output02 PRICE pattern, Output03 roundtrip) + **3 new, all PR #64 RAG tests** (`test_knowledge_answer::…rag_timeout…`, `test_rag_warm_up` ×2); the T5 commits touch no RAG file (`profiling.py`, `pair_engine.py`, `pair_scoring.py`, one test), so these come with PR #64 on this machine (one is a Windows `charmap` decode error). Log: `data/sync_pr64_backend_pytest.txt` |
| T5 tests | 65 passed, 1 skipped | unchanged |

| Check (vs references) | Result | Time (s) |
|---|---|---|
| same_scores | **PASS** | 39 |
| same_exclusions | **PASS** | 54 |
| same_opportunities | **PASS** | 10 |
| same_stored | **PASS** | 51 |

Reports: `data/sync_pr64_<check>_vs_ref.json`. The references stay the baseline references.

From here the base is frozen at **9ec2b6d**; later main changes are out of scope until the final
run.
