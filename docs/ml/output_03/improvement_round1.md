# Output03 — one approved improvement round

Scope: the existing frozen Train/Validation split only; no Test/external unseen,
DB writes, model downloads, hyperparameter-search expansion or second improvement
round. Original run: `language_20261119T173801486605Z_fbbf4c8e`.

Configuration: `experiments/output_03/configs/method_01_round1.yaml`.

```bash
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output03.py run --config experiments/output_03/configs/method_01_round1.yaml
```

The one run fits C=0.3/1/3 once with unchanged solver/seed/class weighting and
Train-only TF-IDF/scaling. Selection uses **original-label finalized Validation
macro-F1**, predeclared before execution. Approved-overlay metrics are a separate
reference view, not an opportunity to change the selection objective after seeing
results. Compare the original and new models on the same reference within each
view. Original masks/creator membership are held constant.

## Changes

1. Versioned Devanagari routing permits IDs 1/2/3 and disallows English (ID 0).
   Old bundles lacking this new routing version retain historical behaviour.
2. Numeric feature order becomes the original five followed by:
   - `devanagari_english_token_share`: matched Latin English-token occurrences
     divided by **all letter-word-token occurrences in lang_text**, including
     Hindi words. Non-Devanagari-majority rows receive zero.
   - `devanagari_latin_sentence`: 0/1 for a Latin span of >=4 word tokens,
     not crossing non-Latin letters or sentence terminators. It is a sentence
     **proxy**, not a syntactic parser or proof of English; romanised Hindi can
     also produce such a span. It is zero outside Devanagari-majority rows.
3. English matching uses a frozen, configuration-listed lexicon: sklearn English
   function words plus declared common content words, minus ambiguous entries
   already in the Hinglish word list. No new corpus, LLM or download is used.
   The share is a conservative lexical feature, not exhaustive token-level LID.
4. `approved` must be `true` or `false`; false rows never alter targets. Validate
   approved rows against source IDs, creator/split, original label and existing
   supervision eligibility. Train approvals may affect Train targets; Validation
   approvals affect only the separately reported reference view. No Test IDs are
   accepted. Snapshots are under the new run, never in source DB/workbook tables.

Every candidate preserves its original-reference Validation predictions and
metrics. The selected run adds `comparison/original/` and
`comparison/original_plus_approved_overlay/`, including full metrics/confusions,
directional Hinglish↔Hindi and Hinglish↔English tables, class-F1 changes,
paired creator-bootstrap differences and previous-model metrics rescored against
the identical reference. `comparison/comparison.json` records hashes and caveats.

If no rows have been marked approved=true at the time the run snapshots the
file, the two reference reports will be identical. Approval is never inferred
from a conversational approval of the experiment itself. Editing approvals later
must not silently alter a completed run's metrics or frozen selection.

The source/split/workbook fingerprints must match the historical run before
training, and Validation ID/creator/component/label-mask alignment is checked
before comparison. The original bundle, metrics and source data remain intact.
The viewer stays on its explicitly configured original bundle; this task does
not activate a replacement model.

Draft annotation wording: `language_guideline_v1_1_draft.md` (taxonomy v1.0).

## Measured local result — 20 November 2026

Run: `language_20261119T192059324396Z_a9baca6a`. Exactly one real improvement
run was executed (three prescribed C candidates); all converged. C=1 selected.
C=0.3/1/3 macro-F1: 0.732919 / 0.741634 / 0.737511.

On the same 4,456 original-label Validation posts, selected macro-F1 changes
0.735571 → 0.741634; accuracy 0.828995 → 0.831463. Hinglish F1 changes
0.508756 → 0.526978; Hindi 0.772679 → 0.776636; English is unchanged
at 0.929212; Other changes 0.731638 → 0.733711.

Directional counts (original → new): Hinglish→Hindi 158→143; Hindi→Hinglish
127→134; Hinglish→English 108→107; English→Hinglish 129→132. This is a
trade-off rather than an improvement in every error direction. The paired
creator-bootstrap macro-F1 difference interval is [-0.001459, 0.018241], so the
small point-score gain is not conclusive evidence of improvement.

The approval snapshot had 24 candidates, **0 approved**. Therefore both requested
reference views are identical for this run. No correction was inferred from
conversational approval of the experiment. Source labels and historical scores
remain unchanged. The new bundle is separate; the viewer retains its existing
explicit bundle setting. Test and external unseen were not accessed.

Open `.local/output_03/runs/<run_id>/comparison/summary.html` for the compact
comparison and the two detailed reference reports. The snapshot of approvals is
`overlay_used.csv`; applied counts and SHA-256 are in `overlay_audit.json`.

Focused verification:

```bash
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python -m pytest -q backend/tests/unit/test_output03_language.py
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_03 scripts/run_output03.py backend/tests/unit/test_output03_language.py
```

31 focused tests passed. Ruff passed. Historical bundle parity was verified on
200 substantive Validation captions and all 61 reviewed Devanagari Hinglish
captions. New bundle integrity, dimensions, English suppression and reload parity
are recorded in the new run's `final_verification.json`. No real training
remains pending and no second improvement round was launched.

Official release: **Output 03 v1** is frozen from the round-1 run for taxonomy
conformity, not demonstrated metric superiority. See [release_v1.md](release_v1.md).
