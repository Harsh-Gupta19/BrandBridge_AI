# 0018_matching_inputs: matching inputs, the freeze split in Supabase, deal models, label splits and AI labels for train / validation

| | |
|---|---|
| **Revision** | `0018_matching_inputs` (after `0017_rag_documents`) |
| **Design** | `BrandBridge_Matching_Architecture_v3.1` (revision 5), Build Manual v2.0 §5.2 |
| **New tables** | none |
| **Target database** | **Supabase**. Work and tests run on a local copy restored from a Supabase dump. The Docker freeze image is **not** used; only its split *file* `splits_v1.json` is. |
| **Status** | Done: the migration, models, freeze-split import (brands, campaigns, creators), deal models, `pair_labels.ml_split` with the script that marks the existing labels `test`, pair sampling, and tests. The card builder, the AI labelling tool and the label loader are built in Phase 1b. Not built yet: matching itself (eligibility-v4, pair engine, APIs, screens). |
| **Last updated** | 24 November 2026 |

## Why columns and no tables

The matching tables of `0007_matching_and_labels` already hold what matching writes:

- `match_scores`: scores, `components` JSONB and versions (with a `run_id`);
- `match_evidence`: the facts behind a score;
- `eligibility_exclusions`: who was filtered and why;
- `experiment_runs`: evaluation runs.

0018 adds only these columns:

| Table | Column | Used by |
|---|---|---|
| `brand_profiles` | `ml_split`, `ml_split_assigned_at` | evaluation: the pair split is the brand's split (the freeze split) |
| `brand_profiles` | `ck_brand_vertical` widened | taxonomy ids for brand vertical (legacy values stay valid) |
| `campaign_requirements` | `collaboration_model` | rule R10 deal model: exactly PAID / AFFILIATE / BARTER / GIFTING |
| `campaign_requirements` | `deliverables` | R5 package price (count × rate), R3 partial coverage |
| `campaign_requirements` | `strict_budget` | R5 without the stretch |
| `eligibility_exclusions` | `outcome` | E03 and Opportunities counts per rule × FAIL / REVIEW |
| `match_evidence` | `source_table`, `source_id` | every explained number traces to a row |
| `creator_content_clusters` | `engagement` | engagement of each content area |
| `pair_labels` | `ml_split` | the split a label belongs to: train / validation / test (= its campaign's brand split) |

## 1. The freeze split, carried into Supabase (`scripts/brand_splits.py`)

The Docker freeze images v1 and v2 made one train / validation / test split, `splits/splits_v1.json` (SHA-256 `6a159db8…44e8`). Only that **file** is needed. One `assign` carries all of it:

| Entity | Where it goes | Freeze numbers |
|---|---|---|
| Brands | `brand_profiles.ml_split` | 231 train / 51 validation / 44 test |
| Campaigns | follow their brand; every campaign's brand is checked against the file | 397 / 87 / 164 |
| Creators (`creators.pool` + `creators.test_only`) | `creator_profiles.ml_split` (0016 column), **revised**: the 1,648 v2 creators split 70 / 15 / 15 (train / validation / test), every one of the 173 held-out creators in test, the pool stratified by size band (deterministic) | 1,648 |
| Creators added after v2 | `creator_profiles.ml_split = NULL` | — |

**Leakage guards** (any one blocks the whole write):
- a file with the wrong SHA-256, or an id listed in two splits;
- a campaign whose brand in Supabase disagrees with the file;
- a creator plan that does not put every held-out creator in test.

The creator revision overwrites the earlier 0016 values (for example a held-out creator that 0016 put in train moves to test). `assign` writes a creator manifest (before / after per changed creator) and `restore-creators` undoes it. Pair split = the brand split; held-out creators appear only in test pairs.

Brands created after the freeze stay NULL. The brand split is frozen once written, and a downgrade is refused while it exists.

```
python -m scripts.brand_splits analyze --splits-file <path>/splits_v1.json      # read-only
python -m scripts.brand_splits assign  --splits-file <path>/splits_v1.json --apply
python -m scripts.brand_splits show
python -m scripts.brand_splits restore-creators --manifest .local/freeze_split/<file>.json            # undo creators
```

## 2. Deal models (`scripts/deal_models.py`, rule set `deal-model-remap-v1`)

Supported deal models are exactly `CollaborationType`: **PAID, AFFILIATE, BARTER, GIFTING**. `BARTER_PLUS_FEE` is not supported. The synthetic commercial-data generator added it at random by creator size.

**Creators** whose `preferred_models` contain `BARTER_PLUS_FEE` keep `PAID`, which covers the fee. `BARTER_PLUS_FEE` is replaced from their own posts; the first match wins:

| Model | Evidence |
|---|---|
| AFFILIATE | ≥ 3 posts **and** ≥ 2 % of posts with a discount / promo code or an affiliate link |
| GIFTING | ≥ 2 gifted / PR-package posts, **or** reach < 10,000 with no sponsored post |
| BARTER | everyone else (product for agreed content) |

**Campaigns:** `campaign_requirements.collaboration_model` is filled where it is NULL. A brand's own D08 choice is never overwritten.

| Source | Result |
|---|---|
| a supported type in the campaign pipeline sources (`campaign_deal_sources.json`, 450 seeded campaigns) | kept |
| `BARTER_PLUS_FEE` in the sources | AFFILIATE (commission, promo code, or a code / per-sale / tracked-link brief), else GIFTING (gifting brief), else BARTER |
| no source (deal type unknown) | synthetic, from the brief and budget: AFFILIATE (commission / per-sale / tracked links), else GIFTING (gifting words), else BARTER (barter / no-fee words); with no budget and no rate a **seeded synthetic** GIFTING (35 %) or BARTER (65 %); else PAID (a budget or rate is stated; `--no-paid-for-unknown` turns this into BARTER) |

On the 371 seeded campaigns with a known supported type, the brief-only inference agrees 85 % of the time; `analyze` reports this on the live data. `apply` writes a manifest (ids, before / after, evidence counts; never captions), and `revert` restores it exactly.

```
python -m scripts.deal_models analyze --sources <bundle>/reference/campaign_deal_sources.json --output .local/deal_models/plan.json
python -m scripts.deal_models apply   --sources <bundle>/reference/campaign_deal_sources.json
python -m scripts.deal_models show
python -m scripts.deal_models revert  --manifest .local/deal_models/<file>.json --apply
```

**Supabase parity (opt-in, `deal-model-remap-v1-supabase-parity`).** The Supabase bulk remap assigned AFFILIATE vs BARTER by md5(creator_id) fraction >= 0.495 (inferred; any cut-off between 0.49481 and 0.49596 fits) and never assigned GIFTING. Do not re-run the remap against production. The committed v1 evidence rule agrees with those live values for only 368 of 820 creators; `assign_creator(..., supabase_parity=True)` reproduces all 820 and is off by default.

## 3. Labels per split: `pair_labels.ml_split`, human test labels, AI train / validation labels

**The column.** `pair_labels.ml_split VARCHAR(16)` (`ck_pair_label_ml_split`: train / validation / test; partial index `ix_pair_label_ml_split (ml_split, label_source)`). It is the split of the label's campaign, i.e. its brand's split, stored on the label so every query can filter labels by split directly.

**Marking the existing labels** (`scripts/pair_label_splits.py`, after `brand_splits assign`): every label gets its campaign's brand split. The labels made earlier in Data Studio (`pairs-v1-human`, `pairs-v2-human-adj`) and the 507 `pairs-v2-rubric` labels are all on test campaigns, so they become `test`. An existing label outside test, a label whose brand has no split, or a label already marked differently blocks the whole write. Only NULL values are written.

```
python -m scripts.pair_label_splits analyze
python -m scripts.pair_label_splits apply --apply
python -m scripts.pair_label_splits show
```

| Split | Labels | Who rated |
|---|---|---|
| test | `pairs-v1-human` (1,192), `pairs-v2-human-adj` (82), `pairs-v2-rubric` (507) | people in Data Studio (and the rubric v2 engine for the 507); unchanged, `ml_split = 'test'` |
| train | `pairs-v4-ai-train` | **AI labels**: Claude Code rates each pair card with the same 0–3 rubric the people used (`pair-rubric-v1`) |
| validation | `pairs-v4-ai-val` | AI labels, the same way |

**The pairs.** `scripts/label_pairs_rubric.py plan` samples 4 creators per train / validation campaign (`--quota fit=2,near_rate=1,far=1`, half plausible like the test set; about 1,770 pairs on the freeze numbers). Held-out creators are excluded and test is refused. The rubric v2 ratings in the plan are used only to choose the pairs; they are never shown to the AI rater and never stored as labels.

**The AI labels (Phase 1b).** The plan becomes pair cards with the same fields as the Data Studio cards. Claude Code rates them in batches of 25, blind (no rubric v2 suggestion, no other rating), with a short reason per pair and an `unsure` flag. About 10 % are rated a second time, blind, to report self-agreement. The loader `scripts/pair_labels_file.py` writes them as:
- `label_source` = `pairs-v4-ai-train` / `pairs-v4-ai-val`; `rater_id` = `claude-code:<model id>`; `rubric_version` = `pair-rubric-v1`;
- `ml_split` = the campaign's brand split; a label outside its split, a held-out creator, an unknown pair or a score outside 0–3 is refused;
- AI ratings are never stored under a human label set, and human ratings never under an AI set.

AI labels train and tune the weights. Validation therefore measures agreement with the AI rater; only the human test labels measure agreement with people.

## Supabase order (after the PR is merged; a person runs every write)

1. Backup / PITR.
2. `docs/matching/sql/0018_upgrade.sql` (refused unless the head is `0017_rag_documents`), then `0018_verify.sql` (12 × true).
3. `brand_splits analyze`, then `assign --apply`.
4. `deal_models analyze`, then `apply` (keep the manifest).
5. `pair_label_splits apply --apply`: the existing labels become `test`.
6. The AI train / validation labels: `pair_labels_file load --label-set pairs-v4-ai-train --apply` and `pairs-v4-ai-val`.
7. Rollback, only if needed, in reverse: `pair_labels_file remove` for the AI sets, `pair_label_splits reset`, `deal_models revert`, `brand_splits restore-creators` and `reset`, then `0018_rollback.sql`. The rollback is refused while any 0018 column holds data.

`--apply` and `apply` need an interactive terminal and a typed confirmation; an agent's shell is refused.

## Tests

| File | What it checks |
|---|---|
| `tests/unit/test_migration_contract.py` | head `0018_matching_inputs`, offline SQL, no BARTER_PLUS_FEE |
| `tests/unit/test_matching_inputs_contract.py` | value lists = taxonomy and `CollaborationType` |
| `tests/unit/test_brand_split.py` | freeze file checks, nested creator roles, creator 70 / 15 / 15 with held-out in test, determinism |
| `tests/unit/test_deal_models.py` | post and brief signals, thresholds, rule order, PAID kept |
| `tests/unit/test_rubric_v2.py`, `test_pair_sampler.py` | port = original engine; sampling recipe |
| `tests/integration/test_matching_inputs_pg.py` | constraints, defaults, guarded downgrade, up → down → up |
| `tests/integration/test_brand_splits_pg.py` | freeze import incl. the creator revision and restore; a moved campaign blocks it |
| `tests/integration/test_deal_models_pg.py` | remap, fill only NULL, re-run writes nothing, revert exact |
| `tests/integration/test_rubric_labelling_pg.py`, `tests/unit/test_pair_sampler.py` | pair sampling (incl. the 4-per-campaign quota), held-out creators from the splits file, test refused |
| `tests/unit/test_label_splits.py`, `tests/integration/test_pair_label_splits_pg.py` | existing labels → test, blocking cases, check constraint, re-run writes nothing, reset, downgrade guard |
