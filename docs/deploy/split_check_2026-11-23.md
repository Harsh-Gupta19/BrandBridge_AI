# Creator split check (Supabase, read-only)

Checked 24 Nov 2026 for the content-analysis worker deployment. Counts and hashes only: no
creator id, URL or credential is recorded here.

**Decision (24 Nov 2026):** Deployment uses the Supabase ml_split as-is; the split must never be re-assigned (no re-run of the split script).

**Method.** Run from `backend/` on one connection set to `read_only = True` (psycopg). The
server confirmed `transaction_read_only = on` and refused a probe write
(`ReadOnlySqlTransaction`). Supabase's connection pooler ignores the startup option
`default_transaction_read_only`, so the read-only setting is made on the connection itself.
Nothing was written. The reference test set is the data freeze's held-out creators
(`splits.creator_role = 'test_only'`), read from the local freeze image. The model release
(`brandbridge_models_2026-11-21`) lists no creator ids: Output02 records only hashes of its
membership files, and Output01 records `protocol.test_accessed = false`.

**Hash formats** (so anyone can recompute them):

- Pairs: every creator, sorted by id, one line `<creator_id>\t<ml_split or NULL>\n`, SHA-256 of
  the UTF-8 text.
- Id sets: sorted ids, one per line with `\n`, SHA-256.

## 1. Creators by `ml_split`

| Split | Creators |
|---|---|
| train | 1,104 |
| validation | 237 |
| test | 240 |
| NULL | 79 |
| **Total** | **1,660** |

The split as assigned and documented (`docs/ml/creator-splits.md`) was 1,105 / 237 / 237, with
81 not eligible. See finding A.

## 2. Hashes

| What | Count | SHA-256 |
|---|---|---|
| All `(creator_id, ml_split)` pairs | 1,660 | `acd08be18bf8b1b7704127107319580f74060dc16c80179b407d301e758ef2d7` |
| Test ids | 240 | `0669ee38146296f3b812aa5e2f7e69c84aa50625da652abb3d5faeb2fe8980c9` |
| Test ∩ freeze held-out (clean evaluation set) | 163 | `401d8f9adaf15dfd13a6b922d37a4712e32d6f80424666ff5d447f10a50b0133` |
| Test ∩ freeze pool | 74 | `1031f6f0d6f9f69f710f9a7f8c0d6f9fc10d79bac0e26806c816e151b8e12574` |
| Freeze held-out (`test_only`), all | 173 | `9abcd97a11b2321ebc4fda1bb5b7f58887175753abbe1b3a8d5e58f9468b869e` |

## 3. Test split vs the models' held-out test set

| Check | Count |
|---|---|
| Freeze held-out creators | 173 |
| … present on Supabase | 173 |
| … in Supabase `test` | 163 |
| … with `ml_split` NULL (fewer than 10 Instagram / YouTube posts, not eligible) | 10 |
| … in Supabase `train` or `validation` (leak) | **0** |
| Supabase `test` creators that are **not** freeze held-out | **77** |
| … from the freeze `pool` (the population the models trained and validated on) | 74 |
| … not in the freeze at all | 3 |

**Mismatch: 77 of the 240 test creators** are not in the models' held-out set. None of the
held-out creators leaked into train or validation. The 74 pool creators were added to test to
reach 15 %, which was planned (`creator-splits.md`). But the models were built on the freeze
pool, so the models may have seen these creators in training. Their results are not a clean
test.

## 4. Creators with `ml_split` NULL

| Check | Count |
|---|---|
| NULL | 79 |
| Created before the split was assigned (22 Nov 08:39 UTC) | 79 |
| Created after it | 0 |
| Created between | 1 Aug 2026 and 20 Nov 2026 (most in Aug–Oct; 1 on 27 Oct, 1 on 20 Nov) |
| With 10 or more Instagram / YouTube posts | 0 (all were correctly not eligible) |
| With at least one post | 41 |
| In the freeze: pool / held-out / not in freeze | 61 / 10 / 8 |

No creator has signed up since the split was made.

## 5. Content models in `model_versions`

| Task | Model version | Status | Active |
|---|---|---|---|
| `output01_caption` | `output01_aligned_v13_a92c9d58ccea/aligned_eaca8ad3c39d40f79733/per_head_296798695764e72e7db7382c@sha256:a9776878…5ffe87` | candidate | no |
| `output02_commercial_intent` | `output_02_method_01_RULES_CLASSIFIER/output02_20261120T052014625384Z_f8b957a0/lr_full@sha256:56b3132d…315a37f` | candidate | no |
| `output03_language` | `language_20261119T192059324396Z_a9baca6a_C1@sha256:d2b3194a…690a785` | candidate | no |

All three are registered, and their manifest hashes match the release README. No other task
has rows. None is active yet, which is expected until the validation report is approved
(RUNBOOK, Prompt 3).

## 6. Test creators that can be analysed

| Check | Count |
|---|---|
| Test creators with at least one post | 238 of 240 |
| … with an Instagram / YouTube post | 238 |
| Posts in the test split | 23,655 |
| Test creators already analysed (any prediction row) | 7 |
| Clean evaluation set (test ∩ freeze held-out) | 163, all with 10 or more Instagram / YouTube posts |

## Findings

**A. The split changed after it was assigned.** 1,578 creators were assigned in one batch
(22 Nov 08:39 UTC). At 14:21–14:22 the same day, 3 more were set to `test` by hand. None of them
is in the freeze: 2 have no posts (they were NULL, not eligible), and 1 has 40 posts and a run
request. That one was probably moved from train, which matches train 1,105 → 1,104; this is
inferred from the counts, not recorded. This breaks the split's rules ("made once, then frozen",
"new creators are never added"). It looks like a manual step during the run-on-continue testing.

**B. Only 163 test creators are a clean test of the current models.** 74 test creators come
from the freeze pool that the models were built on.

**Recommendations** (no change was made):

1. Report model metrics on the clean evaluation set (163, hash above). Report the 74 pool
   creators separately as "may have been seen in training", and exclude the 3 added by hand.
2. Decide whether to restore the 3 hand-made changes: 2 back to NULL, and the 40-post creator to
   its original split. The original split can be recomputed deterministically with
   `scripts.creator_splits analyze`. Either way, record the decision in `docs/ml/creator-splits.md`.
3. The worker's `--split test` covers all 240 test creators. That is fine for operating the
   worker; evaluation should still filter to the clean 163.
