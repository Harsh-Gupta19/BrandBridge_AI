# Matching v3.1 — runbook

Every command runs from `backend/` with `DATABASE_URL` set for the target database (never printed).
**A person runs every write**: `--apply` / `apply` commands need an interactive terminal and a typed
phrase; an agent's shell is refused. Without `--apply` a command is a dry run or read-only.
No secrets in this file.

## 1. Migration 0018 and its inputs

The 0018 columns, the freeze split, the deal models, the label splits and the AI labels are in
Supabase since Phase 1c. Details: [0018_matching_inputs.md](0018_matching_inputs.md).

| Step | Command |
|---|---|
| Upgrade (head must be `0017_rag_documents`) | `docs/matching/sql/0018_upgrade.sql`, then `0018_verify.sql` (12 × true) |
| v1/v2 split: brands, campaigns, creators | `python -m scripts.brand_splits analyze --splits-file <…>/splits_v1.json`, then `assign … --apply` |
| Creators only (rare) | `python -m scripts.creator_splits analyze --force-test-file <ids.txt>`, then `assign … --apply` |
| Deal models | `python -m scripts.deal_models analyze --sources <bundle>/reference/campaign_deal_sources.json`, then `apply` (keep the manifest) |
| Label splits | `python -m scripts.pair_label_splits analyze`, then `apply --apply`; `show` |
| Rollback (reverse order) | `pair_labels_file remove`, `pair_label_splits reset --apply`, `deal_models revert --manifest …`, `brand_splits restore-creators` and `reset`, then `0018_rollback.sql` (refused while 0018 columns hold data) |

## 2. AI labelling and loading (train / validation)

1. Cards: `python -m scripts.pair_cards build --plan <plan.json> --set v4-train --splits-file <…>/splits_v1.json`.
2. The rater rates blind in batches: `pair_cards next-batch --set v4-train --size 25`, then
   `pair_cards record --set v4-train --file <batch.json>`; about 10 % repeats for self-agreement
   (`pair_cards agreement`), then `pair_cards freeze --set v4-train --rater-id claude-code:<model>`.
3. Load: `python -m scripts.pair_labels_file verify --file <labels.json> --label-set pairs-v4-ai-train --splits-file <…>`,
   then `load … --apply`. Undo one set: `pair_labels_file remove --label-set <set> --apply`.

AI ratings are never stored under a human label set. Validation measures agreement with the AI
rater; only the human test labels measure agreement with people.

## 3. Generating and refreshing matches

| What | How |
|---|---|
| One campaign | automatic on D08 confirm (timeout `MATCHING_GENERATE_TIMEOUT_SECONDS`, default 10; on timeout the set is cleared and reads say `not_generated`), or `POST /campaigns/{id}/recommendations/generate` |
| One creator | `POST /creators/me/opportunities/refresh` (B11 Refresh, shown when the set is stale) |
| Every live campaign | `python -m scripts.discovery generate-all` (dry run: counts), then `generate-all --apply` (phrase `write matches`); `--campaign <id>` for some. Refuses the LOCAL COPY (127.0.0.1:55440/brandbridge): use a throwaway copy locally, where `--apply --yes-local` replaces the typed phrase (refused for any host but 127.0.0.1 / localhost) |

**What is stored (0020_match_storage_slim).** Per campaign its top `MATCHING_STORE_PER_CAMPAIGN`
(200) ELIGIBLE creators with their full-ranking ranks (E01), plus its top
`MATCHING_STORE_REVIEW_PER_CAMPAIGN` REVIEW creators (0 by default; 50 on Azure, set on both the
App Service and the nightly job) listed with their flags, per creator her top
`MATCHING_STORE_PER_CREATOR` (3) campaigns (B11), one compact evidence JSONB per stored row, the
versions once per run (`match_runs`) and one summary row per campaign
(`match_campaign_summaries`: the full run's counts by status and rule, the best scores and the
compact exclusion list, each left-out creator once with her FAIL / REVIEW rule codes). No
`match_evidence` or `eligibility_exclusions` rows are written. E03 reads the summary's list; the
detail text of the rows on a page, E04's "why not eligible" and E02 / E04 for a pair outside the
stored top come live from the same code (within `MATCHING_GENERATE_TIMEOUT_SECONDS`), cached for
`MATCHING_LIVE_CACHE_SECONDS`. E01 numbers the listed creators 1, 2, 3... (`position`) and keeps
the full-run `rank`. D08 generate, `POST …/generate` and B11 Refresh follow the same caps. On the
LOCAL COPY (46 live campaigns on 2026-11-28): 8,314 rows and 46 summaries, about 36.6 MB, instead
of about 285 MB.

Reads never recompute; they report `stale` (inputs changed since the run) and the `run_id`.

## 4. Evaluation, weights, activation and rollback

| What | Command |
|---|---|
| Validation harness (JSON only) | `python -m scripts.evaluate_matching --split validation [--learned <file>]` |
| Train weights (JSON + candidate file) | `python -m scripts.train_matching_weights` |
| Final test (once, after "final test") | as written in [final_test_plan.md](final_test_plan.md) |
| Weights in use | `python -m scripts.match_ranker show` |
| Register a scoring file | `python -m scripts.match_ranker register --file app/core/matching/config/scoring-v2.yaml --note "<why>" --apply` (phrase `register weights`) |
| Activate | `python -m scripts.match_ranker activate --model-version scoring-v2@<sha12> --approved-by <email> --apply` (phrase `activate weights`); the file must be in `app/core/matching/config/` with the registered SHA-256; the previous active row is retired |
| **Rollback** | `python -m scripts.match_ranker retire --model-version <active> --apply` (phrase `retire weights`): with no active row the engine uses scoring-v1. Regenerate (`generate-all --apply`) so stored sets use the weights in force |

The engine never reads a file whose SHA-256 differs from the active row's; it then falls back to
scoring-v1 and logs why. Rule thresholds and R5 are never changed by training.

## 5. Supabase steps after the final merge (person runs each)

Nothing here has been run on Supabase. Every command runs from `backend/` with `DATABASE_URL` set to
Supabase (never printed). Each script prints its target first; every write needs `--apply`, an
interactive terminal and the phrase, typed by a person. Run each without `--apply` first.

0. **Backup:** a `pg_dump` of Supabase (free plan: no PITR).

**Steps 1–3 happen in one sitting.** Between the deploy and the rebuild, search and Opportunities
answer 503 ("Search representations need an index refresh"): the search text and the pinned
revision both changed.

1. **Merge** PR 2 and **deploy** the backend and frontend, with `SEARCH_MODEL_PATH` on every
   deployed backend set to the `fd1525a9fd15316a2d503bf26ab031a61d056e98` snapshot folder of
   `intfloat/multilingual-e5-small`. `MATCHING_V2_ENABLED` and `VITE_MATCHING_V2_ENABLED` stay **off**.
2. **Rebuild search vectors:** `python -m scripts.search_index rebuild` (dry run: documents and how many
   to encode; 1,923 documents on the LOCAL COPY), then `rebuild --apply` (phrase `rebuild search index`).
3. **Verify:** `python -m scripts.search_index status` shows `current_rows_not_on_pinned_revision` = 0
   for creator, brand and campaign; search and Opportunities answer again.
4. **Delete the old rows** (after step 3 and the backup): `python -m scripts.search_index prune`
   (dry run: the non-current `614241f6…` rows), then `prune --apply` (phrase `delete old vectors`).
   It refuses while any current row is on another revision.
5. **Register the weights:**
   `python -m scripts.match_ranker register --file app/core/matching/config/scoring-v2.yaml --note "adopted after the final test (E5b-brand)" --report docs/matching/final_test_results.md --apply`
   (phrase `register weights`), and, for the record, the full learned file (kept in `.local/`, not in git):
   `python -m scripts.match_ranker register --file ../.local/evidence/matching_v3/phase9/scoring-v2-full.yaml --note "not adopted (final test)" --apply`.
   It can never be activated: the config folder's `scoring-v2.yaml` is a different file.
6. **Activate scoring-v2:** `python -m scripts.match_ranker activate --model-version scoring-v2@9f2c8675de31 --approved-by <approver email> --apply`
   (phrase `activate weights`); `python -m scripts.match_ranker show` → `engine_uses: active scoring-v2@9f2c8675de31`.
7. **Log the Phase 9 runs** (optional): `python -m scripts.log_phase9_runs validation --apply` (phrase
   `log validation runs`; 10 evaluation + 2 training rows) and `log_phase9_runs test --apply` (phrase
   `log test runs`; 6 human + 6 rubric rows). The result JSON files are **not in git**: they stay in
   `.local/evidence/matching_v3/phase9/` and the script checks each file's SHA-256 first.
8. **Generate, flag still off:** `python -m scripts.discovery generate-all` (dry run; compare the counts
   with the LOCAL COPY run in [TEST_REPORT.md](TEST_REPORT.md)), then `generate-all --apply` (phrase
   `write matches`). The batch does not need the flag.
9. **Flag on only after step 8 has finished:** `MATCHING_V2_ENABLED=true` on the backend (staging
   first) and `VITE_MATCHING_V2_ENABLED=true` on the frontend; `MATCHING_GENERATE_TIMEOUT_SECONDS` if
   10 s is not right.
10. **Rollback** at any point: `python -m scripts.match_ranker retire --model-version scoring-v2@9f2c8675de31 --apply`
    (weights → scoring-v1; then `generate-all --apply`), flags off (screens and APIs), restore the
    backup (data).
11. **After everything is verified:** delete the three local dumps in `.local/supabase/`
    (`supabase_20261124.dump`, `supabase_pre0018_20261125.dump`, `supabase_20261125_post0018.dump`);
    they hold real user data.

## 6. Production data changes that affect live matching numbers

Compare live matching numbers (live campaigns, eligible pairs, B11 / E01 counts, AVAILABILITY
exclusions) only between runs on the same side of these changes. Offline evaluation snapshots
(`docs/matching/final_test_plan.md`, the frozen label files and their results) are not affected.

| Date | Change | Script / undo |
|---|---|---|
| 29 Nov 2026 (19:45 IST) | **Task D:** seeded PUBLISHED campaigns' dates moved into 20 Nov – 31 Dec 2026 (215 of 216; the one with a proposal kept), their brief / raw brief dates shifted to match. Creator availability unchanged. Live campaigns 37 → 216. Live matching numbers are not comparable with runs before that date. | `python -m scripts.ops.redistribute_campaign_dates` (dry run; plan fingerprint `01e315db8513c0a6` on 29 Nov 2026); undo with `--undo <csv>` (file in `.local/backups/campaign_dates/` of whoever applied it) |
