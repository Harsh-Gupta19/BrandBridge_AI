# Creator train / validation / test split

One frozen, creator-level split for model work (training, threshold tuning, evaluation). It lives
in `creator_profiles.ml_split` (`train` | `validation` | `test`, NULL = not in the split) with
`ml_split_assigned_at`, added by migration `0016_creator_ml_split`. The API never reads or returns
these columns.

## Rules

| Rule | Why |
|---|---|
| **Made once, then frozen.** `assign` is refused while any creator has a split. | Results stay comparable over time. |
| **New creators are never added.** They keep `ml_split = NULL`. | Tomorrow's sign-ups must not change who is in train or test. |
| **By creator, never by post.** All of a creator's posts are in one split. | A model cannot see a creator in training and be "tested" on the same creator. |
| **Eligible:** at least 10 Instagram / YouTube posts when the split is made. | Too few posts give no usable training or test signal. |
| **70 / 15 / 15**, exact totals. | |
| **Held-out creators go to test.** `--force-test-file` lists ids that must be in test (the data freeze's held-out creators, `splits.creator_role = 'test_only'`). They count towards the 15 %. | They may already have been kept out of training (ARCHITECTURE open item 17); putting them in train would leak. |
| **Balanced.** Strata: main platform → first declared category → follower band → caption language; strata smaller than 7 creators fall back to a coarser key. Test and validation places are apportioned level by level (platform first), so every level stays within one creator of its share. | Rounding stratum by stratum favoured strata with larger remainders (e.g. the bigger Instagram strata). |
| **Deterministic.** Inside a stratum creators are ordered by `sha256("brandbridge-creator-split-v1:" + creator_id)`; ties between strata are broken by the same hash. | The same inputs always give the same split. |

Code: `backend/app/ml/dataset_split.py` (planner, pure), `app/repositories/creator_split_repo.py`,
`app/services/creator_split.py`, `backend/scripts/creator_splits.py` (CLI).

## Commands (from `backend/`)

```bash
python -m scripts.creator_splits analyze --force-test-file <held_out_ids.txt>   # read-only report
python -m scripts.creator_splits assign  --force-test-file <held_out_ids.txt>   # dry run
python -m scripts.creator_splits assign  --force-test-file <held_out_ids.txt> --apply
python -m scripts.creator_splits show                                           # counts + balance
python -m scripts.creator_splits export --split train --output <train_ids.txt>
python -m scripts.creator_splits reset --apply                                  # rarely
```

`--apply` needs an interactive terminal and the typed confirmation (`assign N creators`,
`reset N creators`). The database is the app's `DATABASE_URL`; the URL is never printed. The
held-out id file is not committed; it can be exported from the freeze image
(`SELECT creator_id FROM splits.creator_role WHERE role = 'test_only'`).

## Analysis behind the settings (Supabase, 22 Nov 2026, read-only)

1,660 creators; **1,579 eligible** (81 have fewer than 10 Instagram / YouTube posts: 46 public,
25 synthetic, 10 real sign-ups). The freeze's 173 held-out creators all exist on Supabase; 163 are
eligible and go to test. Split: **1,105 train / 237 validation / 237 test**.

Largest gap between a split's share and the overall share, per attribute (percentage points):

| Main platform | First category | Follower band | Language | Provenance | Post count | Profile status |
|---|---|---|---|---|---|---|
| 0.6 | 1.9 | 3.3 | 2.0 | 0.6 | 0.8 | 1.4 |

Train and validation stay within 2 pp everywhere. The 3.3 pp gap is in test: the held-out creators
fill 69 % of it and bring their own mix (1M+ followers 19.0 % in test vs 15.6 % overall). Variants
tried: platform × category only (worst gap 3.9 pp), + follower band (3.9), + language first (3.3).

## Supabase

After review and merge: `docs/ml/sql/0016_upgrade.sql`, then `0016_verify.sql` (4 checks). Then
`analyze`, check the report, `assign --apply`, `show`. Rollback: `0016_rollback.sql` (refused while
any creator has a split; `export` each split first).
