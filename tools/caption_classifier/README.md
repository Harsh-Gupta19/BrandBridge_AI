# Classification workspace

This release runs mDeBERTa for Topic and Purpose and manages fixed datasets and
reference-label versions for evaluation. It does not train models, cache per-caption
inference or apply new thresholds to previous scores. Every inference run scores
all selected captions again. Both dimensions have independently adjustable thresholds.

## Console sections

- **Classification** → Open caption classification (mDeBERTa) → Run.
- **Datasets & evaluation** → Open datasets and evaluation → Run.

Both open the same workspace at the appropriate tab. Existing top-k embedding
search remains under **Search and comparison**, using previously saved embedding
configurations for BGE, E5 and Qwen. Human annotation stays in its original section.

## Select captions and freeze a dataset

The first tab offers three sources:

1. **Annotation task**: refresh tasks, choose one, and load its original frozen captions.
   Creating a classification dataset does not create or change an annotation task.
2. **Database selection**: use creator/handle, platform, format, caption text, provenance,
   creator country/city, published-date range and nonempty filters. Preview matching
   rows using the same source query as the annotation facility.
3. **Caption JSON**: load a posts list or an annotation-task/pilot JSON with posts.

Select individual rows, all displayed rows or a reproducible random sample. Preview
is explicitly limited (up to 10,000 rows); unshown database matches are never selected
silently. Refine filters if total matches exceed the limit. Give the dataset a name
and click **Freeze selected dataset**. Database selections are revalidated for source
eligibility and caption changes in the same transaction as dataset creation.

Every dataset is immutable and has a unique ID, original caption text/hash and source
provenance. Reusing it preserves the selected data; changed captions require a new
dataset. JSON sources initially have no guaranteed reference labels. Database label
lookup uses matching post IDs AND hashes; external human review JSON can also be used.

## Run the model

Go to **Datasets & reference labels**, refresh datasets, select exactly one dataset,
and click **Run model on selected dataset**. This exports its fixed caption snapshot
and opens the existing inference window prefilled with that JSON. You do not have to
manually prepare the source file. You can export the dataset JSON separately as well.

In the inference window choose Topic, Purpose or both; CPU/MPS/Colab; pair batch size;
and separate Topic/Purpose thresholds. Start with five selected captions, batch size
2 and provisional thresholds 0.5. A blank additional sample limit uses all captions
in that dataset. If you sample again here, the run is a subset linked to its parent
dataset; evaluation reports missing reference matches explicitly.

CPU/MPS run locally in a child process. Initial use downloads weights. Unsupported
MPS operations require an explicit CPU rerun; there is no silent device switch.
Stop retains partial logs/checkpoints, not a completed result. Partial runs cannot
be resumed in this release.

Colab creates a self-contained **BrandBridge_mDeBERTa.ipynb** with the selected
captions and runtime code. Upload it yourself at https://colab.research.google.com,
choose a GPU runtime, run cells in order and download classification_results.zip.
Use **Import Colab results** in the inference window, selecting the original bundle.json
and downloaded ZIP. Import validates complete coverage, source hashes, settings and
labels, then creates a new local folder and regenerates reports. No credentials are
exported. GPU availability is controlled by Colab.

Database saving is checked by default. After inference/Colab import, predictions
are saved to dedicated experiment tables. Enter an operator name. Successful saving
creates database_receipt.json. If saving fails, local results remain and can be saved
later with **Choose existing run folder → Save current results to database**. The
connection uses DATABASE_URL in the environment or .env; on Mac a Docker database
normally uses localhost rather than the internal Compose hostname postgres.

Scores use separate entailment-versus-contradiction softmax, excluding neutral.
They are uncalibrated NLI scores. Long captions use overlapping token windows and
maximum label scores, with windows recorded. This can inflate positives or lose
context. No selected label is a review flag, not automatically Unable to determine.
No subjects, commercial disclosure, language judgments or evidence excerpts are
produced. Predictions never become human decisions automatically.

## Inspect reference-label coverage

Select a dataset in **Datasets & reference labels**. The default reference source
is the current annotation decisions in PostgreSQL:

- Annotation-task datasets look up decisions from that specific task.
- Database/JSON datasets look up decisions across tasks by source post ID/hash.
- You may instead choose a human annotation export JSON with a reviews list.

Choose a reviewer, or leave blank to use agreement across eligible reviewers. Default
**Independent human labels only** excludes AI-assisted and unknown-origin records.
Uncheck it for an explicitly AI-assisted/mixed-origin exploratory evaluation; origin
counts and this setting remain visible and stored.

Click **Inspect current label coverage**. Topic and Purpose are counted separately.
Only Saved reviews with answered, supported dimension labels are eligible. Draft,
Needs another look, Skipped, unanswered/unresolved dimensions, stale hashes, incompatible
label catalogues and conflicting reviewer label sets are excluded with reason counts.
Task catalogue checks compare names; they do not certify identical historical guide
semantics. Review policy compatibility yourself when mixing old annotation rounds.

An unresolved dimension is excluded rather than counted as a negative label.
Unknown-origin saved external reviews can enter mixed-origin mode, but never count
as independent. Imported model scores/results are not human-review documents.

## Freeze reference versions

Enter a reference name and click **Freeze NEW reference version**. Each freeze creates
v1, v2, etc. for that dataset. It stores exact selected labels, decisions/revisions,
reviewer/origin, caption hashes, coverage exclusions and source-review snapshots.
Later human edits cannot change an earlier reference version. No annotation decisions
are edited. Saved human judgments are reference labels, not independently verified truth.
To resolve conflicts, adjudicate in the annotation workflow or explicitly select a
reviewer; there is no silent majority vote.

## Evaluate saved runs

Select a dataset, then open **Evaluate / compare runs** and click **Load references /
saved runs**. Choose a frozen reference version and one or more completed runs.
Choose Topic/Purpose and click **Evaluate selected runs / save comparison**.

Every selected run uses the SAME intersection of eligible reference labels and
predictions matched by post ID + caption hash + dimension. Thus overlapping or old
unlinked runs can be evaluated when text matches, but missing captions are reported.
No common matches rejects the comparison. Selected dimensions and policy/label
catalogues must be compatible. Raw scores across models are not compared numerically.

Outputs include per-dimension micro precision/recall/F1, supported-label macro F1,
exact-set accuracy, per-label support/metrics, missed/extra-label examples, configurations
and evaluated keys. Comparison audits are saved in PostgreSQL and local comparison.json.
The current adapter is mDeBERTa; other model adapters must be implemented before they
can run/import predictions. The storage/evaluator can accommodate compatible adapters.

Use a development set for descriptions/threshold tuning and a separate independent
test set for final reporting. Overlapping datasets are allowed for exploration but
are not independent train/test sets; avoid creator and duplicate leakage.

## Database tables

Migration 0013 retains classification_experiment_configs, runs, items and scores.
Migration 0014 adds:

- classification_datasets
- classification_dataset_items
- classification_reference_sets
- classification_reference_labels
- classification_comparisons

It adds a nullable dataset_id link to classification_experiment_runs. Existing runs
remain intact and unlinked; comparisons still validate their exact caption identity.
The prediction tables retain all label scores, not only selected labels. Reimporting
an identical inference run is idempotent; conflicting contents cannot overwrite it.
Every new execution gets a new ID, including repeats with identical configuration.

## CLI

```bash
python -m tools.caption_classifier gui
python -m tools.caption_classifier gui --tab datasets
python -m tools.caption_classifier run-gui --source /path/dataset.json
python -m tools.caption_classifier prepare --source /path/dataset.json --output /path/new_export --dimensions Topic Purpose --limit 5
python -m tools.caption_classifier run --bundle /path/new_export/bundle.json --output /path/new_run --device mps --batch-size 2
python -m tools.caption_classifier db-save --folder /path/new_run --operator "Mohit"
```

Default files live under backend/classification_outputs, or within console-created
run folders. Keep datasets/reviews/results out of Git. No database changes are made
by the installer itself; migrations are applied separately.
