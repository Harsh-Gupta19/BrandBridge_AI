# BrandBridge CORE and RESEARCH Console

The normal console begins with two clear workspace entrances:

- **CORE — Data & Facilities** opens the preserved application tools for ingestion,
  CORE annotation, embeddings/search, classification, dataset preparation and runs.
- **RESEARCH — Datasets & Experiments** contains **Create Research Dataset**,
  **My Research Datasets**, and **Models & Results**.

Ordinary research work uses forms, tables and readable names—no JSON editing or
UUID copying. **Settings / Advanced** contains connection checks, explicit schema
setup, logs, all original development tools and technical research operations.

## Launch on your Mac

From the repository root, in the same Terminal where your connection environment
variables are configured:

```bash
source backend/.venv-embeddings/bin/activate
python -m tools.brandbridge_console
```

`python -m tools.research_workspace` opens the same interface. These commands do
not apply migrations, create databases, download weights or change application
connections. The original console is still available with
`python -m tools.brandbridge_console --advanced`; the technical research workbench
is `python -m tools.research_workspace gui --advanced`. The original annotation,
classifier, dataset and portable commands are retained.

The **CORE** entrance opens its focused console in a separate window. The equivalent
direct command is `python -m tools.brandbridge_console --core`. Those preserved
facilities keep the application's existing `DATABASE_URL` behavior and state whether
they read or write before execution. The **RESEARCH** entrance uses the explicit
named connection roles below; extraction reads CORE and writes only RESEARCH.

The names-only file `.local/research/connections.json` references
`BRANDBRIDGE_CORE_DATABASE_URL` and `BRANDBRIDGE_RESEARCH_DATABASE_URL`. They must
identify different PostgreSQL databases; local and cloud connections are supported.
URLs/passwords belong in the environment, not dataset forms or exports. The original
application `DATABASE_URL` behavior is unchanged. Existing configured connections
continue working. For first-time setup use [the connection instructions](ADVANCED.md#first-setup-on-a-mac).

## 1. Create a dataset from an annotation task

1. Open **Create Research Dataset → From annotation task**.
2. Click **Show annotation tasks**. The table shows task names, original policy,
   frozen item count, items with a Saved decision, and available creation date.
   Saved-item coverage is not a guarantee of eligible labels in every dimension.
3. Select one task and enter a readable dataset name.
4. Leave **Copy available embeddings** selected if wanted. Click **Preview selected
   source**. Review copied counts, changed/missing current source records and vector
   compatibility. No data is written by preview.
5. Click **Create Research Dataset**. The completed dataset opens automatically,
   with a verification summary in **View Data**.

Task imports use the task's **exact frozen captions/hashes**, including captions
whose current source post changed or was deleted. Current context is identified
separately. Only the selected task's items, suggestions, decisions and history are
copied; matching cross-task AI exposure context is retained separately to avoid
false independent-review claims. Original policy/schema, evidence, subjects,
brands, human-confirmation flags, revisions and guide limitations remain intact.
An invalid task caption hash blocks import. Known stale/incompatible vectors are
reported and excluded from reuse rather than silently treated as complete.

Extraction uses one read-only repeatable-read CORE transaction and a separate
RESEARCH target. It never changes CORE. Failed/cancelled copies remain invalid;
retry creates a new attempt. Do not force-close during a copy. Extraction restart
is supported; incremental multi-transaction extraction resume is not.

## 2. Create a dataset from core records

Choose **From core records**. Enter supported creator/account-handle filters,
platform, publication dates, content format and caption availability. Blank filters
mean all available records. Dates are `YYYY-MM-DD`; platform and format values must
match stored values shown in the preview table. Missing publication dates cannot
satisfy date filters.

Click **Preview selected source**. Optionally select individual rows in the results
(Cmd-click for multiple on Mac); no row selection means all matching records.
Enter a name and click **Create Research Dataset**. Selected rows receive their own
fresh preview and count confirmation before copying. Relevant creator/account/
metric context, annotation information and compatible embeddings accompany them.
Filter imports use current observed captions; task imports use historical frozen
captions. These are intentionally distinct source choices.

## 3. Open existing datasets and inspect contents

Under **My Research Datasets**, click **Refresh my datasets**, select a row and
click **Open selected dataset**. Existing compatible collections appear under their
original names/IDs without copying, renaming or migrating data. In particular,
`869bf7d0-bb97-41e8-be2a-69422549c352` is preserved; no setup, cleanup or test targets
that collection. Unsupported legacy formats explain which Advanced inspection is
needed. Failed/in-progress attempts cannot open as completed datasets.

The dataset name and friendly RESEARCH connection stay visible across seven tabs:

| Tab | Use |
| --- | --- |
| View Data | Counts, original caption/context details, copied embedding dimensions/coverage, completeness export |
| Annotations | Copied review/policy coverage, individual decisions, separate research editor |
| Synthetic Additions | Optional seeded numeric simulation and new synthetic captions |
| Versions & Splits | Select references/review versions, freeze exact membership and groups |
| Run Models | Preview and execute compatible embeddings or caption classification |
| Results & Comparisons | Inspect scores, evaluate/compare runs, threshold experiments, judged retrieval |
| Saved Models & Configurations | Save settings, mark candidates, export/import configuration manifests |

Research work remains usable with CORE disconnected after copying. All additions
stay in RESEARCH. Original values are preserved; NULL, blank, observed zero and
absent related measurements remain distinct. Selecting an enrichment version in
View Data shows alternatives alongside original values. Completeness exports are
CSV/JSON reports, not full database backups.

## 4. Optional enrichment and research review

In **Synthetic Additions**, choose the existing engagement generator. It simulates
missing likes/comments jointly, with nonnegative counts and comments no greater
than likes. Specify seed, lognormal parameters, maximum comment/like fraction,
optional simulated observation date and enrichment name. Preview assumptions and
validation, then save. Invalid observed counts are skipped/reported. Observed
values, including zero, are never overwritten. The generator uses a fixed prior,
not fitted Test data, and does not recover actual creator performance.

New synthetic captions receive new research identities for a selected known
creator. They require their own annotation. Numeric alternatives for an unchanged
caption do not invalidate its existing caption labels. No AI enrichment provider
is configured; no paid service is called.

In **Annotations**, choose the editing policy explicitly and click **Open research
annotation editor**. This reuses the existing editor, showing RESEARCH and its write
target. New reviews are separate additions; imported decisions/history remain
unchanged. The editor starts a separate research review, not an automatic rewrite
of copied labels. Original decisions can be inspected in the table. Choose a
synthetic caption to include it in the editor when needed. Save reviews, then refresh
the dataset to make their exact revisions available for version selection.

## 5. Freeze a fixed version and split

In **Versions & Splits**:

1. Choose an existing reference or create one from copied reviews and explicitly
   selected research review versions. None selected means copied reviews only.
2. Choose **AI-assisted human reviewed**, **Independent human reviewed**, or the
   explicitly exploratory mixed Saved mode. AI-assisted labels are never relabeled
   as independent human truth. Missing/unresolved/conflicting/incompatible labels
   remain unavailable, not negative.
3. Optionally select synthetic caption/enrichment versions. Select required Topic
   and/or Purpose dimensions. The checkbox controls whether missing required labels
   exclude a record; otherwise records stay in the dataset with availability masks.
4. Start with **70 / 15 / 15**, seed **42**. Click **Preview version & split**.
   Inspect counts, coverage, rare-label warnings and exclusions. Creator/shared-post/
   duplicate connected groups stay intact, so ratios are approximate. Fewer than
   three independent groups prevents three nonempty partitions.
5. Give it a readable name and **Save fixed version & split**.

A version freezes exact captions, reference/policy, selected additions and split
membership. Changed inputs/labels/enrichment create another version. Export uses a
new directory with manifest/hashes, source provenance, separate model inputs,
answer keys with dimension masks, and supervised Train data. Send only
`model_inputs/` to inference; the full manifest contains answers/provenance.

## 6. Run a baseline

In **Run Models**, select dataset version, partition, model, input fields and settings.

- **BGE**, **multilingual E5**, **Qwen3** generate embeddings. Working datasets support
  caption/bio; fixed versions currently freeze caption inputs only. Explicitly choose
  a synthetic caption for working input, or include it in a fixed version.
- **mDeBERTa MNLI/XNLI** performs **Topic/Purpose classification** directly on captions.
  It does not use the stored embedding vectors. Select a fixed version first.
- **Retrieval** is a separate action under Results; it uses a selected exact embedding
  configuration and a compatible query encoder. It does not infer relevance labels.
- Training/fine-tuning and deployment are not implemented. No fake Train button exists.

Use **Development** for configuration/threshold selection. Choose CPU/MPS/CUDA only
when supported. Weights must already be cached for normal inference. Browsing,
copying vectors, previewing and saving settings do not load/download models.
The model catalogue shows exact IDs, settings, code, dependency availability and
cached revision directories; cache presence does not prove complete usable weights.

Choose a copied embedding configuration or a saved configuration and click **Load selected saved settings** to reuse it exactly; choose **New settings** for a new experiment. Complete exact copied coverage can be reused without encoder weights.

Give the run a name such as **Baseline**, preview inputs/coverage/settings, then run.
Operations execute off the Tk thread with progress and logs in Advanced. Embedding
reruns skip complete exact-compatible sources and retain checkpoints after safe
cancellation. Classifier cancellation checks progress boundaries and retries in a
fresh directory; its old checkpoint file is not falsely presented as resumable.

Different widths coexist (including 384/768/1024/1536 in fixture tests). Each vector
must match its exact configuration. No silent padding/truncation or comparison
across incompatible configurations occurs. Encoder-specific supported dimensions
still apply. Exact source hash, resolved revision, preprocessing, chunking, width,
normalization and complete chunks govern reuse—not model name alone.

## 7. Evaluate and compare Development results

In **Results & Comparisons**, select one classification run to evaluate, or multiple
runs to compare. The table includes readable names, fixed version/split/reference,
partition, configuration changes vs baseline, metrics/coverage and notes. Detailed
reports show Topic and Purpose separately: micro precision/recall/F1, supported-label
macro F1, exact-set accuracy, per-label support/metrics and missed/extra labels.
The exact common post/hash/dimension intersection and missing coverage are explicit.
Different input scopes, versions, references/meanings or partitions are blocked.

For threshold selection, choose a Development run, enter new thresholds/name, then
**Create derived Development run from scores**. It saves a new configuration/run
without modifying the baseline or training new weights. Evaluate the derived run
against the baseline. Test inference/export/evaluation needs explicit confirmation
and records test use; this cannot prevent external leakage or viewing exported keys.

For retrieval, **Open retrieval and relevance judgments**, load configurations, enter
a query/top-k and run the compatible cached query encoder. Grade individual hits.
Save judgments/evaluation. Unjudged items stay unknown; incomplete judgments withhold
precision/recall/nDCG rather than becoming negatives. Recall requires an explicit
exhaustive relevant total; nDCG requires exhaustive grades. The retrieval window enables it only when every
candidate was retrieved and explicitly graded; the service also accepts an exhaustive
graded reference. It is never guessed from a retrieved subset. Retrieval comparison
requires the same query, inputs, k and judgment set, and shows coverage changes.

## 8. Save a configuration or candidate

In **Saved Models & Configurations**, select a completed run and enter name/notes:

- **Save Configuration** captures exact model ID/revision, input/preprocessing,
  thresholds or embedding dimensions/normalization, label descriptions/policy,
  dataset/reference/split lineage and runtime metadata.
- **Mark as Candidate** additionally requires matching evaluation evidence and
  complete recorded input scope. Legacy runs without it explain the missing data.
  Classification evidence must evaluate that exact run; embedding candidates need
  judged retrieval evidence for the exact configuration and scope.

Export a manifest for future reuse; import it as a saved configuration. Loading saved
settings populates the execution form, then requires a fresh input preview. Editing
settings requires selecting **New settings** to create an explicit experiment.

**These are pretrained inference configurations, not learned checkpoints.** Manifests
include hashes, notes/evidence, known artifact paths/checksums and local cache/dependency
information, explicitly `trained_weights: false` and `self_contained: false`. External
model/tokenizer weights and compatible code/runtime are required. Importing settings
preserves their source lineage and does not make external evaluation evidence a new
local benchmark or a newly trained model.

A future training adapter must record actual checkpoint/tokenizer/architecture/label
mapping/training-split provenance and checksums before claiming trained weights.
Deployment and production-wide application are future work.

## 9. Portable work and Advanced tools

The original portable embedding workflow remains under **Settings / Advanced →
Technical operations / portable workflows**, with bound export/dry-run/commit import.
Research-only imports validate the target dataset and never call the core importer.
The original format accepts observed UUID-backed sources with supported provenance;
research-only synthetic identities are not silently remapped into that format.

For classification, select mDeBERTa and a fixed version in Run Models, then **Export
classification notebook for Colab**. This creates a bound notebook/bundle with model
inputs only. Manual transfer to Colab sends selected captions to that chosen runtime;
no such transfer or model download occurs during implementation/tests. After running
there, **Import returned Colab classification ZIP**, selecting its original
`research_binding.json` and returned ZIP. Existing classifier validation regenerates
reports and writes predictions to the bound RESEARCH dataset only. No answer keys,
credentials or original core saver are used.

Settings also retains explicit setup, safe interrupted-attempt abandonment,
connection diagnostics, logs and original tools. No research migration is needed
for the new UI: it adds artifact kinds to existing research storage only.

## Extension and verification references

- [Architecture, extension examples and API details](ADVANCED.md).
- [Test results, changed files and limitations](VERIFICATION.md).
- Tests: `PYTHONPATH=backend:. python -m pytest tools/research_workspace/tests tools/brandbridge_console/tests -q`.
- Fixture demo: `python -m tools.research_workspace.dataset_demo /tmp/new-brandbridge-dataset-demo`.

No tested full backup/restore feature is claimed. Keep separate PostgreSQL backups
through your provider/DBA workflow and rehearse restoration into a new disposable
DB. Release/configuration exports are not full annotation-history/database restore.
