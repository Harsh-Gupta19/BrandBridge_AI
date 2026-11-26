# Matching v3.1 — test report (Phase 10, 2026-11-26)

End-to-end run on a **throwaway copy** of the LOCAL COPY (a `pg_dump` restored into a second
pgvector container; the LOCAL COPY was never written). The copy had migration 0018, the v1/v2
split, the deal models, every label and the `fd1525a9` search rebuild (Supabase does not have the
rebuild yet). Supabase was not touched. Raw evidence (JSON, screenshots) is in
`.local/evidence/matching_v3/phase10/`, which is never committed.

## Setup on the throwaway copy

| Step | Who | Result |
|---|---|---|
| Restore the LOCAL COPY | agent | 1,660 creators, 649 campaigns, 3,549 pair labels, 1,381 current creator vectors, head `0018_matching_inputs` — identical to the LOCAL COPY |
| Register and activate scoring-v2 (`scripts/match_ranker.py`) | Harshit (typed phrases) | `scoring-v2@9f2c8675de31` active; `show` → engine uses scoring-v2 |
| `scripts/discovery generate-all --apply` | Harshit (typed phrase) | 49 live campaigns (54 in Phase 8; five windows have since closed): 23,474 scores per direction, 568,740 evidence rows, 138,032 exclusion rows; every score stamped `scoring-v2` |

## The flow (flag on, scoring-v2 active): 17 / 17 checks passed

Three campaigns (parsed / ready, three brands) and three creators, through the real API.

| # | Check | Result |
|---|---|---|
| 1 | D08 confirm with deliverables generates automatically | 3/3: eligible / review / excluded = 123 / 825 / 433, 38 / 567 / 776, 4 / 564 / 813 (of 1,381 creators) |
| 2 | E01 counts; E02 contributions add up to Sb and Sc | 3/3: page total = eligible + review; Σ brand contributions = Sb and Σ creator contributions = Sc to 5 decimals; versions show `scoring-v2` |
| 3 | E03 counts by rule × outcome and the recovery suggestion | 3/3, e.g. FOLLOWERS FAIL 341 / REVIEW 60, CONTENT_TYPE 87 / 311, DEAL_MODEL REVIEW 798; a suggestion on each campaign |
| 4 | Strict mode on and off | R5 BUDGET: off FAIL 322 / REVIEW 923 → on FAIL 393 / REVIEW 852 (over-budget pairs inside the stretch become exclusions) |
| 5 | A shortlist total that fails while every creator passes | 16 creators, each within budget; total ₹6,93,200 > budget ₹6,55,000 → `ABOVE_BUDGET` (stretch limit ₹7,96,000) |
| 6 | Opportunities refresh for 3 creators; same pair, same scores both ways | 3/3: 49 live campaigns each (43 / 40 / 40 scored); max difference of Sb, Sc and Sr between the two directions **0.0** |
| 7 | Change one requirement → `stale` → regenerate → new `run_id` | stale reason `requirements`; generate gave a new `run_id`; then not stale |
| 8 | Flag off: the old behaviour | new routes 404; `GET /creators/me/opportunities` returns the old response (no sections) |
| 9 | Search with one creator's vector removed | the creator is still found, reason "Keyword relevance (no current vector for this entry)" |

## Suites and checks

| Check | Result |
|---|---|
| Backend unit | 1,355 passed / 41 skipped |
| Backend integration | 74 passed, 0 skipped (on an empty database inside the throwaway container) |
| ruff | clean |
| Frontend lint / tests / build | pass / 139 passed / pass |
| Alembic | a single head, `0018_matching_inputs`; `compare_metadata` = 0 on a database upgraded from empty |
| Mayank's former files | changed only where approved ("Mayank's files are ours", 25 Nov): `search_encoder.py`, `endpoints/search.py`, `search_repo.py`, `opportunity.py`, `search.py`; each change listed in the phase reports |
| Screenshots | D09, E01 (+ shortlist check), E02, E03, campaign detail, A05, B11, B12, B16, flag on and off |
| RUNBOOK §5 commands | each run against the throwaway copy: dry runs report the target and write nothing; every `--apply` refuses without a terminal and the typed phrase |

## Findings (no code changed in Phase 10 for them)

1. **Legacy `entertainment` category on D08.** `GET /campaigns/{id}` returns the stored legacy value;
   confirming it unchanged is refused (422, "pick one of Music & dance, Comedy, Film & TV"), as
   designed in Phase 3: the brand picks one. The check picked it the way the engine reads it.
2. **Unpublished campaigns have no campaign vector.** A confirmed but not yet published campaign
   has no search representation, so `content_fit` is the neutral prior ("no campaign vector of
   the pinned encoder") until it is published and indexed.
3. **scoring-v2 and unknown prices.** Unpriced creators get about 0.29 (AWARENESS) to 0.32 (SALES)
   from `budget_fit` under scoring-v2 (the neutral prior 0.5 × the learned weight 0.57–0.65). They
   rank above over-budget creators and below within-budget creators. "Price unknown" is never shown
   as affordable: E01 labels it "Price unknown", it has its own price filter (`PRICE_UNKNOWN`, not
   `WITHIN_BUDGET`), and a shortlist containing it reports the total as unknown. **Watch this after
   go-live** (share of unpriced creators in the top 20).
4. **Flag off, a missing vector fails search.** With the flag off, search keeps the old rule and
   answers 503 when any current vector is missing; the keyword fallback is behind the flag. After
   the Supabase rebuild (RUNBOOK §5) this does not arise.

## Not run

Nothing was run on Supabase. The remaining Supabase steps are in [RUNBOOK.md](RUNBOOK.md) §5, each
run by a person.
