# Output 02 — commercial intent: rules + classifier

Experiment: `output_02_method_01_RULES_CLASSIFIER`. Four ordered classes:
Brand-sponsored, Affiliate / marketplace, Self-promotion, Organic.
Disclosure/affiliate rules run first, including on Unclear-gated captions.
Rules collect all evidence before precedence. Unresolved gated posts become
Organic/low with review required. Other posts use a four-class classifier.
Literal commercial signals do not establish payment or justify competitor exclusion.

## Source and annotation identities

The user supplied 3,853 manual labels on 20 November 2026: 413 Brand-sponsored,
926 Affiliate-marketplace, 910 Self-promotion and 1,604 Organic. All rows in the
private labelling sheet are filled; 3,080 are confident and 773 unsure. No duplicate
post IDs were found. Import maps exactly `Affiliate-marketplace` to
`Affiliate / marketplace`, retaining the original value and all annotation fields.
Original CSV bytes are copied unchanged and hashed; no other spelling is guessed.
These are user-provided hand labels, not asserted independent adjudication.

The full reference specification is `Output02_commercial_intent_prompt_for_ChatGPT.md`,
SHA256 `dee58fbad943eb6dd74937140ae9ba2000968cc892d2007985a7b5267864567f`.
All nine YAML regex constants match it verbatim. The later 15-section instruction
supersedes its all-post/Test export language, adds creator-support threshold
safeguards, and prohibits treating routing bands as calibrated probabilities.

Frozen post membership and creator/component assignments are reused. Uncategorised
posts inherit their existing creator/component split, never a newly drawn split.
The Phase3 exclusion policy is checked against those metadata hashes. Internal
Test, protected/quarantine identities and external unseen posts remain excluded.
No held-out captions or labels are loaded. Only safe workbook physical rows are
retained before resolving weak-label values; ID-only scanning is metadata.

The explicit local snapshot is the checksummed, allowlisted Phase3 snapshot saved
with the earlier Output04 pilot. Reading this saved source does not resume
Output04: no topics are recomputed. Matching file-cache embeddings are reused;
missing/mismatched file-cache inputs are looked up in the guarded local Phase3
DB at port55440, with READ ONLY transactions. No training/frozen/Supabase DB reads
or writes are needed. Raw captions are unchanged. For59 posts, the labelling
sheet's stored hashtags differ from the dev snapshot; the hand-label sheet wins,
and vector input hashes must match those exact reviewed inputs.

DB embedding rows store encoder identity/revision and input revision, but not
pooling/max length. Those settings are evidenced by the verified source cache
and Phase3 pipeline contract; finite 384-d L2 vectors are checked explicitly.
Do not describe settings as independently measured from DB vector values.

## Populations, routing and weights

Manual Train/Validation:3,392/461 rows. Classifier Train after routing:13,213,
comprising3,015 manual and10,198 weak examples. Train unsure labels weigh0.5,
confident labels1.0, explicitly marked weak labels0.3. Weak Organic Train is
capped at10,000 after routing, seed42. Hand labels override weak labels.

Combined Validation:392 confident hand-labelled rows, including rule decisions.
69 unsure Validation rows are excluded. Classifier-routed confident Validation:
330 rows, of which only one is Brand-sponsored. This sharply limits sponsored
classifier threshold estimation; do not mistake rule performance for evidence
that the classifier learned undisclosed sponsorship. No weak labels are scored.

Eligibility and excluded weak-row counts are recorded in the preparation audit
and each run's eligibility file. No split membership is moved. The500-row random
sample and targeted pool are reported separately; aggregate targeted-pool scores
are not unbiased real-world prevalence estimates. The random Validation subset
is smaller than500, with class/creator support warnings where appropriate.

## Models and threshold policy

Frozen e5-small vectors:384 float32 dimensions, pinned revision
`fd1525a9fd15316a2d503bf26ab031a61d056e98`, max length128, query prefix once,
attention-mask mean pooling and L2 normalization. No post re-encoding occurs.
Five log1p hashtag counts, seven specified regex flags and log1p @user-token count
supply13 scalar features. Models: LR and LightGBM, each with embedding-only384,
tabular-only13 and full397 features: exactly six candidates.

LR: C1, lbfgs, max_iter1000, standardization on eligible Train only. LightGBM:
31 leaves, learning_rate0.05, maximum1000 rounds, Validation multi_logloss early
stopping with patience50. Balanced class weights use actual eligible Train;
class and annotation weights are multiplied exactly once. Seed42, CPU only.

Non-Organic thresholds use confident classifier-routed Validation. Select the
lowest probability reaching90% high or60% medium precision, with at least10
accepted predictions and3 independent groups. Unsupported thresholds are1.01.
Below medium becomes Organic/low while preserving raw class/probability and a
review flag. Rule decisions have empty probability maps, never fabricated scores.

Full-pipeline selection: highest fixed-four-class macro-F1 among candidates with
Brand-sponsored/high precision>=0.90 and support safeguards. If none qualifies,
there is no selected winner. Threshold and model selection share Validation;
reported bootstrap intervals are conditional, not independent confirmation.
Save1,000-resample component-bootstrap intervals and aligned paired differences.
No internal or external Test scoring is part of normal training.

## Code and commands

Reusable modules live under `experiments/output_02/brandbridge_output02/`.
`label_import.py` is local preparation only; portable inference does not depend
on the labeller or database. Existing Output01 preprocessing, gate, cache
contracts, atomic manifests, creator bootstrap and code-bundle conventions are reused.

Preparation: `scripts/prepare_output02_training.py --help` lists explicit inputs.
It saves a new private prepared directory, copied original and canonical labels,
Train/Validation Parquet, derived membership, weak-label source, reused-vector
extensions and resolved config. It refuses missing vectors rather than encoding.
`--weak-metadata` can explicitly reuse an earlier metadata extraction after its
policy/workbook hashes are checked. This adapter expects an unpacked workbook.

Use the isolated `.local/output_02/runtime_v1/bin/python` environment, which reuses
Phase1 pinned packages read-only and adds LightGBM4.6.0 without changing the main
BrandBridge environment. `pip check` passed. CPU settings use OMP_NUM_THREADS2.

```bash
PYTHONPATH=backend:. .local/output_02/runtime_v1/bin/python scripts/run_output02.py audit --config <prepared-root>/config.yaml --output .local/output_02/audits
PYTHONPATH=backend:. OMP_NUM_THREADS=2 MPLCONFIGDIR=.local/output_02/mpl_cache .local/output_02/runtime_v1/bin/python scripts/run_output02.py train --config <prepared-root>/config.yaml
PYTHONPATH=backend:. .local/output_02/runtime_v1/bin/python scripts/run_output02.py report --config <prepared-root>/config.yaml --run <candidate-root> --output .local/output_02/reports
PYTHONPATH=backend:. .local/output_02/runtime_v1/bin/python scripts/run_output02.py predict --config <prepared-root>/config.yaml --bundle <selected-bundle> --inputs <explicit-non-test.jsonl> --output .local/output_02/predictions
```

Prediction inputs must retain the frozen membership identity; genuinely new inputs
need an explicit non-Test membership and verified cache extension policy. The
`extend-cache` command is separately gated by `--allow-encoding`. Do not use it
for existing matching vectors or assume future encoding was authorized here.

Separate future Test command (not run): `evaluate-test --execute-test` requires
an explicitly selected frozen run, an authorized internal Test package/cache,
confident hand Test labels and the original frozen membership metadata. The current
manual labelling sheet contains no Test examples. Do not launch this as a next step.

For optional Colab CPU use: `prepare-upload --config <config> --output <new.zip>`
builds a checksummed Train/Validation-only package, materializing just needed
vectors across original/reused cache roots. No DB, secrets, Test or whole repo.
`notebooks/model_experiments/BrandBridge_Output02_Commercial_Intent.ipynb` is a thin
wrapper with an isolated venv, explicit upload SHA256, training disabled by default,
and explicit Drive output destination. It has not been executed in Colab.

Reports contain metrics, confusions, PR curves, calibration on genuine classifier
probabilities only, rule/band audits, group breakdowns, thresholds and selection.
The leaderboard is Output02-only. CSV nested fields are JSON; Parquet is typed.
Portable bundles contain estimator, scaler where applicable, preprocessing,
feature order, exact rules, thresholds, versions and checksums. No production
routes, migrations, DB updates or competitor exclusion are implemented here.

## Measured completion — 20 November 2026

Completed local run: `output02_20261120T052014625384Z_f8b957a0`.
Prepared input version: `prepared_20261120T050837710206Z_fd712527`.
Code release: `.local/output_02/releases/local_cpu_v1/` contains the allowlisted
code ZIP, source-file hashes and complete runtime package inventory. Source
hashes were frozen before the successful execution. No encoder was loaded.

| Candidate | Validation fixed-four-class macro-F1 |
|---|---:|
| LR embedding | 0.5906 |
| LR counts/flags | 0.6810 |
| **LR full (selected)** | **0.7411** |
| LightGBM embedding | 0.5679 |
| LightGBM counts/flags | 0.6175 |
| LightGBM full | 0.7264 |

All six satisfy the point-estimate sponsored/high selection criterion. Their
sponsored/high results are identical because the classifier sponsored threshold
is unsupported:58 correct and3 incorrect rule predictions,61 accepted posts,
29 creators and28 identity components. Precision95.08%, recall98.31% against59
true sponsored Validation posts. Conditional1,000-resample component bootstrap:
precision85.18%–100%. This does not establish a90% lower confidence bound.

The selected combined pipeline has accuracy74.74%, macro-F10.7411 (conditional
95% interval0.6037–0.8144), and review rate32.40%. Its per-class F1/support:
Brand-sponsored0.9667/59; Affiliate0.6000/16; Self-promotion0.6441/113;
Organic0.7538/204. The paired macro-F1 difference versus LightGBM-full has interval
−0.0237 to0.0526: selection follows the declared point-score rule, with no claim
of a decisive statistical advantage.

Sponsored classifier high/medium thresholds are disabled at1.01. Affiliate high
is also disabled; its medium threshold is0.5291 (9 correct of14 accepted,8
independent groups). Self-promotion high/medium thresholds are0.9955/0.4317.
These are validation-fitted routing thresholds, not calibrated probabilities.

The random Validation subset has46 rows:44 Organic,1 Sponsored,1 Self-promotion,
zero Affiliate. Selected-model accuracy is84.78%, fixed-four-class macro-F10.4789.
It falsely calls6 Organic posts commercial and misses the1 Self-promotion post.
Its single correct sponsored decision is not evidence of general100% precision.
An all-Organic classifier would have95.65% accuracy on this very imbalanced tiny
subset; this is why neither accuracy alone nor the targeted-pool aggregate
establishes deployment performance. The500-row sampling frame excludes the
original targeted pool and mixes allowed corpus provenance, so it should not be
called an unbiased sample of every possible real-world deployment caption.

Original file-cache vectors cover12,372 needed records. Another1,171 exact-input
vectors were read from the Phase3 dev DB, with no new encodings. Before/after DB
counts match: content items120,940; predictions121,445; embeddings121,282;
human labels0; review queue42,066. No database was modified.

Reports: each candidate has `report.html`, metrics, confusions, per-class tables,
PR curves, rule/band/group audits, threshold search and portable bundle. The
run-level `comparison.html` and `selection.json` are the entry points. A separate
verification directory preserves reload parity checks without modifying sealed
run outputs. The first partial execution is retained separately after a missing
Matplotlib dependency stopped report generation; it is not a selected run.

Focused verification commands:

```bash
PYTHONPATH=backend:. OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 /opt/anaconda3/envs/brandbridge/bin/python -m pytest -q backend/tests/unit/test_output02_commercial.py backend/tests/unit/test_output02_label_import.py
/opt/anaconda3/envs/brandbridge/bin/ruff check experiments/output_02 scripts/prepare_output02_training.py backend/tests/unit/test_output02_commercial.py backend/tests/unit/test_output02_label_import.py
```

Actual results:42 focused tests passed; Ruff passed; isolated `pip check` passed;
notebook code cells passed syntax checks. The complete application suite and
Colab execution were not run. No convergence warnings were recorded for the six
fits. LightGBM emits a feature-name warning on NumPy prediction inputs; explicit
feature order/dimensions and saved/reloaded probability parity are checked.
Internal Test and external unseen data remain untouched. Output01/03 assets and
Output04 results are preserved; Output04 remains paused. Production integration
and large-scale prediction persistence remain outside this completed task.

### Reference-provenance correction

Subsequent inspection of the actual `labeller` column found that the392-row
Validation reference comprises370 `claude_rules_v1`,18 `claude_read` and4
`claude_confirmed_by_mohit_gupta` rows, with zero `mohit_gupta` rows. The earlier
"hand-label file" descriptions identify the input interface, not independently
verified human authorship. Those historical full-reference metrics must therefore
be interpreted primarily as agreement with AI-derived references. Models,
thresholds, predictions and historical selection remain unchanged.

A separate read-only audit under
`.local/output_02/analysis/reviewed_validation_20261120T054003Z/` restricts saved
Validation predictions to the two user-approved labeller names. It contains4
rows/four components:3 Self-promotion and1 Organic, no Sponsored/Affiliate. The
selected LR-full fixed-four-class macro-F1 is0.3667 with a descriptive conditional
component-bootstrap interval0.10–0.50 (1,000 resamples, seed42). This tiny partial
class coverage cannot establish general performance. Agreement with the original
pre-confirmation `claude_rules_v1` values remains unavailable until that earlier
export is supplied; workbook weak labels are not substituted.
