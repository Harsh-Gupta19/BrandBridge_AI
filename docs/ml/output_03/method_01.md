# Output03 — script rules + character TF-IDF LR

Experiment: `output_03_method_01_SCRIPT_CHAR_TFIDF_LR`.

This CPU-only experiment is separate from Output01/02. It writes only under
`.local/output_03/`; no migrations, routes, persistence, campaign filtering,
creator aggregation, encoder, GPU, external API or model download is involved.
Internal Test is closed and external unseen sources are not accessed.

## Existing code inspected and reused

- `backend/app/ml/inference/output01_ac_runtime.py`: inspected to verify its
  shared preprocessing import; no runtime or encoder is instantiated.
- Output01 `portable/brandbridge_output01/preprocessing.py`: exact `prepare`
  and gate, Unicode hashtag/URL/handle patterns and emoji removal. Its source
  remains unchanged. Language text removes complete original hashtag spans.
- `tools/commercial_intent_labelling/source.py`: only the explicit training
  adapter at 127.0.0.1:5436, training_reader, repeatable-read READ ONLY.
  No Phase3 supplement is used for Output03.
- `tools/commercial_intent_labelling/workbook.py`: streaming XML/shared-string
  parsing. Output03 adds row allowlisting before label values are retained.
- Output01 `reader.digest`, `embedding_cache.atomic_json`, and
  `val_io.seal/verified/event/fingerprint`: hashes, portable bundle validation,
  atomic JSON and append-only events. Leaderboard events and views have their
  own Output03 root and method identifier; scores never mix with Output01/02.

## Commands

From the repository root, with the existing brandbridge environment:

```bash
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output03.py audit --config experiments/output_03/configs/method_01.yaml
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output03.py run --config experiments/output_03/configs/method_01.yaml
/opt/anaconda3/envs/brandbridge/bin/python scripts/run_output03.py predict --bundle .local/output_03/runs/<run_id>/bundle --input /absolute/path/inputs.jsonl --output .local/output_03/predictions/<unique_name>
```

`audit` does not train. `run` validates sources, loads only safe Train/Validation,
trains C=0.3/1/3 and selects by finalized four-class Validation macro-F1 of the
complete rule+classifier pipeline. Exact score ties prefer smaller C. Any
unconverged candidate is recorded and is not selectable. All four classifier
classes must occur in eligible Train. No Test command exists.

Configuration supplies exact workbook/holder/membership/component/preprocessing
paths and column aliases. The current workbook is the user-confirmed unpacked
`BrandBridge_taxonomy_v1-3`, sheet `Post Rows (mapped)`. Reader credentials are
read from the holder's `.env.training`, never copied to artifacts. Missing
sources fail; there is no Supabase or alternative-source fallback. Database
access and iCloud-backed workbook reads may require the workspace's network or
filesystem approval; that does not grant write access to source databases.

## Labels and provenance

IDs: 0 English, 1 Hinglish, 2 Hindi, 3 Other Indian languages & dialects,
4 Unclear. The classifier learns only 0–3. Rule outputs can be Unclear.
`language_detail` word labels take precedence. Primary training/evaluation
requires strict workbook `finalized=true`; this is deliberately **not** the
separate DB detailed-finalized flag. Counts and discrepancies are reported.
No independent human-review status is inferred from this flag. Group/detail
mismatches and unknown detail values are quarantined from supervision.

ISO weak labels are off by default. Explicit mapped ISO Train labels may be
enabled with weight 0.3; held-out ISO labels remain agreement-only. Primary
labels are not duplicated. Balanced class weights are applied inside LR and
source sample weights once. Effective weights are saved.

## Script and routing semantics

Configured Unicode letters and attached combining marks count as units;
unattached marks, punctuation, symbols and digits do not. Marks inherit their
preceding letter base until a non-mark interrupts. Unsupported letters/attached
marks stay in the denominator. No unsupported-only caption becomes script None.
Shares include every script, unrecognised, and overlapping combined other_indic;
therefore summing all output share fields can exceed 1. Dominant OTHER_INDIC ties
use lexicographically first script name and have a separate tie flag.

Routing: shared gate → Unclear; no letters → Unclear; Other Indic → Other;
Devanagari → classifier restricted to Hindi/Other; Latin/Mixed → all four.
The requested Devanagari restriction can misclassify genuinely mixed Hinglish.
Raw and constrained probabilities are separate. Numerically zero allowed mass
gets explicit uniform allowed probabilities and a review flag. RULE decisions
have empty probability objects and null confidence.

Latin-token word evidence is a feature, never a hard Hinglish decision. Numeric
features are standardized on the same eligible classifier Train rows as the
character vocabulary/IDF. The full character matrix is never densified.

## ISO and review limitations

ISO compatibility v1 maps English to en, Hindi to hi, Hinglish to hi+en as a
product convention. Regional script codes are provisional. Arabic does not
prove Urdu. Tied/unsupported combinations and dialect predictions yield und
(undetermined, not ISO-639-1), with an explicit warning. These codes are not
verified campaign eligibility. ISO provisional review is separate from
uncalibrated model confidence review (<0.60). The threshold is not tuned.

## Metrics, baseline and artifacts

Fixed-four-class macro-F1 includes rule abstentions as errors. Confusions retain
the fifth predicted Unclear column. Reports include class/creator support,
directional confusions, script and original-caption word buckets, small-sample
flags, rule precision, review metrics and threshold coverage. Top-label ECE uses
10 equal-width bins on classifier rows only, separately for raw/constrained
probabilities and their respective argmaxes. There are no rule probabilities.

Creator bootstrap: 1,000 resamples, seed 42; fixed labels, same sampled groups
for paired differences, exact matched IDs. Missing original class coverage or
fewer than two creators yields unavailable intervals. Missing-class resamples
are retained with zero-division=0 and disclosed. Intervals are conditional on
observed references and are not human-gold certainty. ISO comparisons are
agreement only and never select C. Unclear catch audits are separate.

Baseline chooses an explicitly configured local fastText model, otherwise
installed langid, and records engine/package/model identity. Nothing downloads.
If neither exists, baseline is unavailable without blocking custom training.
Standalone and shared-rule detector results use identical eligible Validation
IDs. Unsupported/disallowed combinations abstain and count as errors in full
population metrics; coverage is explicit. Detector mapping is not independent
Hinglish detection. The discrete baseline cannot invent constrained probability
mass, so a disallowed detector result abstains.

Each unique run contains config/environment, source audit, eligibility,
fingerprints, three candidate models/metrics/predictions, selected Train and
Validation CSV+typed Parquet, ISO/routing/Unclear reports, paired intervals,
selection record and a sealed portable bundle. HTML reports are self-contained,
escaped, aggregate-only. Raw captions stay in private prediction files.
CSV nested fields and nulls are valid JSON; Parquet maps/lists remain typed.
Arrow map fields read back as key/value lists with PyArrow; `dict(value)` restores
an object without conflating empty maps and null confidence.

The bundle contains the model/vectorizer/scaler, exact shared preprocessing
asset, class/feature order, configuration, dependency pins, source code ZIP,
source hashes and Git revision/dirty state. Treat joblib as trusted local code;
a checksum is an integrity check, not authentication of an untrusted model.
Extract `code_bundle.zip` into an empty directory and add it to PYTHONPATH.
Import `experiments.output_03.brandbridge_output03.inference.load_bundle`, then
call `.predict_batch(records)`. No source DB or training package is needed.
Historical sources and Output01/02 runs remain unchanged.

## Completed local run — 19 November 2026

Run: `language_20261119T173801486605Z_fbbf4c8e`.

- 84,496 processed posts: 75,346 Train and 9,150 Validation; no processing failures.
- 9,169 internal-Test membership rows and 2,212 quarantined rows excluded before
  label/caption loading. Protected/external sources were not queried.
- Workbook finalized encoding is `yes` / blank: explicit yes=true, blank=unknown.
  50,828 safe rows have yes (45,461 Train; 5,367 Validation). This is not the DB
  detailed-finalized population. Source joins and provenance remain explicit.
- 43,512 classifier Train rows. Finalized four-class Validation: 4,456 posts
  from 189 creators. Separate Unclear Validation audit: 131 posts, 35 caught by
  rules (26.7%). ISO labels were disabled for training.
- All C candidates converged. Macro-F1: C=0.3 0.73318; C=1 0.73557; C=3 0.73155.
  C=1 selected by point score; paired candidate intervals overlap zero, so this
  does not establish a reliable superiority over the other C values.
- Selected accuracy 0.82899; macro-F1 creator-bootstrap 95% interval
  [0.69144, 0.77809], 1,000 resamples, seed 42.
- Per-language F1: English 0.92921 (n=2,633), Hinglish 0.50876 (n=551),
  Hindi 0.77268 (n=910), Other Indian languages & dialects 0.73164 (n=362).
- Hinglish is the weakest class. The requested Devanagari restriction makes
  61 true Hinglish Validation posts unreachable as Hinglish. Also, 352 Hindi
  references have Latin script: a reference-definition boundary to investigate,
  not automatically repair. No labels or rules were changed based on these results.
- 22.4% of eligible Validation posts have a review flag; accuracy is 59.6% inside
  that group and 89.6% outside. Review combines confidence/script/ISO reasons;
  it is not a guarantee or calibrated reject policy.
- No local fastText model or installed langid was available. Baseline is explicitly
  unavailable; nothing was downloaded or installed to change that.
- Portable bundle reload reproduced exact predictions/probabilities on 200
  substantive Validation captions. Separate fixtures cover rule save/load and
  isolated inference using the extracted code bundle without repository/DB access.

Open `.local/output_03/runs/<run_id>/report/report.html` for the selected report,
`selected_predictions/predictions.parquet` or `.csv` for private per-post rows,
and `bundle/` for reusable inference. Historical candidate artifacts are retained.
This is measured Validation performance on finalized-pipeline references, not
internal-Test performance or independently human-reviewed gold accuracy.

Checks:

```bash
PYTHONPATH=backend:. /opt/anaconda3/envs/brandbridge/bin/python -m pytest -q backend/tests/unit/test_output03_language.py backend/tests/unit/test_commercial_intent_labelling.py
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_03 scripts/run_output03.py backend/tests/unit/test_output03_language.py
```

Official release: **Output 03 v1** is frozen from the round-1 run for taxonomy
conformity, not demonstrated metric superiority. See [release_v1.md](release_v1.md).
