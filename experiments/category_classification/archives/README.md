# Method archives

## Method 02 — archive v1.0.0

[Preservation and loading guide](method_02_v1_20261112T181414Z_72947b67/README.md),
[manifest](method_02_v1_20261112T181414Z_72947b67/archive_manifest.json),
[integrity report](method_02_v1_20261112T181414Z_72947b67/integrity_report.json)
and [comparison](method_02_v1_20261112T181414Z_72947b67/comparison.csv).

Independent private copies preserve baseline/tune runs, reports, all 132 embedding
chunks for 33,694 eligible posts, exact ID/split mapping, the pinned E5 weights and
tokenizer, original shared pool dataset/splits, source/configuration/tests and package
inventory. Relative repository layout and internal Hugging Face links are retained;
the archive does not depend on original output/model/cache directories.
Original runs and cache remain in place unchanged. No training, Test access,
database access, cleanup, commits or remote backup occurred during preservation.
The archive is local: retain its ignored payload separately from Git.

Selected C=1 balanced LR: Development macro-F1 0.917753, accuracy 0.975952.
Method 01 LR remains the provisional macro-F1 winner. Method 03 has not started;
use separate outputs and never mutate this frozen-encoder cache for fine-tuned weights.

## Method 01 — archive v1.0.0

[METHOD_01_SUMMARY.md](method_01_v1_20261112T163454Z_7ee1102a/METHOD_01_SUMMARY.md)
is the final archival handoff for `category_classification_method_01_TF_IDF`.

- [Loading, verification and reproduction instructions](method_01_v1_20261112T163454Z_7ee1102a/README.md)
- [Archive manifest](method_01_v1_20261112T163454Z_7ee1102a/archive_manifest.json)
- [Verified model comparison CSV](method_01_v1_20261112T163454Z_7ee1102a/comparison.csv)
- [Integrity report](method_01_v1_20261112T163454Z_7ee1102a/integrity_report.json)

Both selected candidates are retained: Logistic Regression as the provisional
Development macro-F1 winner, and Linear SVM as a strong alternative with better observed
public-observable accuracy and Nutrition F1. Neither is approved for production.

Small root summaries, manifests, helper scripts and checksum indexes are trackable.
Each version's `payload/` contains private copied models, captions, shared data,
reports and source snapshots and is narrowly Git-ignored. Keep the complete local
archive intact; Git alone is not a backup of its payload. There are no symlinks to
original model/data folders, so source-run cleanup would not invalidate these copies.
No source cleanup or additional remote backup was performed by this archival task.

The original 23-category taxonomy remains unchanged. Food/Nutrition sensitivity
rescoring is preserved separately and is not a trained-model leaderboard entry.
Archival checks do not establish statistical validity; final Test remains untouched.
At Method 01 archive creation, no Method 02 work had started; Method 02 has since
completed and is independently preserved above.
