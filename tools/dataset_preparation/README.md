# Dataset preparation and creator-separated splits

This desktop facility audits fixed classification data, previews reproducible
Train/Development/Test partitions, saves split versions in PostgreSQL, and exports
model inputs separately from reference answers. It reuses the existing annotation
selection, classification datasets and frozen reference versions. It does not
train models, run inference, tune thresholds, cache predictions, adjudicate
conflicts, or change the Topic/Purpose taxonomy.

## Installation and launch

From the repository root, with Docker Desktop running:

```bash
docker compose up -d --build backend
docker compose exec backend alembic upgrade head
docker compose exec backend alembic current
source backend/.venv-embeddings/bin/activate
python -m tools.brandbridge_console
```

Expected migration head is `0015_dataset_splits`. The additive migration creates
`classification_splits` and `classification_split_memberships`. Existing datasets,
references, predictions, annotations and their history are retained. No installer
or new Python dependency is required. Use the existing backend/console dependencies
and a Python installation with Tk. Database connections use existing DATABASE_URL
normalization and environment handling; no credentials enter exports.

In **Datasets & evaluation**, select **Prepare dataset and splits**, then **Run**.
Alternatively:

```bash
python -m tools.dataset_preparation
```

Database queries, splitting, report generation, saving and exports run in a worker
thread. Tk controls are updated only on the main thread. Close is blocked while a
write/export is active. No ML weights are loaded.

## Dataset vs reference vs split

- **Dataset_01** is an immutable caption collection: exact text, source/post IDs,
  hashes, creator IDs, available collaborator IDs, source/filter provenance.
- **Reference_v1** is a frozen selection of dimension-specific human judgments.
  It includes reviewer identities, decision revisions, annotation origin, source
  review snapshots, eligibility options and exclusions. Missing/unresolved labels
  are not negative labels. Later annotation edits require a new reference version.
- **Split_v1** is an immutable mapping of every dataset caption to exactly one
  partition, linked to the exact dataset and reference. Its seed, ratios,
  algorithm, source fingerprints, group IDs, validation, operator and timestamp
  are stored. Changing settings creates a new version. Identical saves with the
  same dataset/reference/settings/name return the original split safely.

Names are descriptive; UUIDs, numeric versions and hashes identify actual records.
Multiple datasets or split versions may share descriptive names.

## Prepare Dataset_01, Reference_v1 and Split_v1

1. Click **Create dataset / reference using existing selection workspace**.
2. Select an annotation task, database selection, or caption-source JSON. For a
   collection spread over multiple annotation tasks, use **Database selection**,
   or load a caption collection task and choose **Find saved reviews in → All
   matching annotation tasks**. Reference lookup matches by post ID AND hash.
   **Select captions with eligible reviewed labels** optionally selects only
   captions with usable labels of your chosen review type. Require both Topic and
   Purpose if desired; otherwise at least one dimension is sufficient.
3. Set preview limit high enough (maximum 10,000), inspect the displayed count,
   select the intended rows, name the dataset `Dataset_01`, and freeze it. Only
   displayed selected rows are included. Do not assume a particular row count.
   Database filtering defaults to nonempty captions. Annotation-task selection
   uses its frozen captions, not mutable current text. JSON sources must supply
   actual creator IDs to split; no IDs are invented from handles.
4. In **Datasets & reference labels**, select the new dataset. Leave the human
   JSON field blank to use PostgreSQL decisions directly. Inspect coverage.
5. Choose **Reference review type** while building the dataset: **Independent
   human-reviewed** or **AI-assisted, human-reviewed**. The choice is remembered
   with dataset selection and can also be chosen when freezing reference labels.
   These modes include only Saved reviews of the matching origin, exclude unknown
   origins and reject explicitly unconfirmed records. Legacy Saved reviews without
   a confirmation flag remain completed reviews. **All saved origins (exploratory)**
   retains the previous mixed/unknown option. No mode relabels review provenance.
   Conflicting reviewers are excluded; select a particular reviewer or adjudicate
   in annotation rather than silently voting. Name it `Reference_v1` and freeze.
6. Return to preparation, **Refresh datasets**, select Dataset_01 and Reference_v1.
7. Leave ratios `0.70,0.15,0.15` and seed `42`, or choose positive proportions
   summing to 1 and an integer seed. Click **Overview / preview split**.
8. Inspect coverage, missing identities, groups, deviations and label distributions.
   **Open graphs / report** opens the self-contained HTML produced in the background.
9. Click **Freeze preview**, then explicitly confirm. An infeasible grouping or
   stale/modified preview cannot be saved. New settings require a fresh preview.
10. Select a saved split to inspect it or **Re-export saved split**. Choose a parent
    folder; a new uniquely named export directory is created. Membership is loaded
    and validated from PostgreSQL, not regenerated for export.

During implementation, read-only queries on the local database found 4,986 content
rows, 4,624 nonblank captions and 362 blank/null captions, with 137 creators. No
classification dataset was frozen yet. The 4,624 Saved annotation decisions were
AI-assisted. These are observations, not hardcoded expectations or guarantees of
usable Topic/Purpose coverage. All counts are recomputed from the selected data.

## Identity, grouping and duplicate rules

Each caption belongs to a connected component built by union-find. Records connect
when they share any explicit creator ID, canonical platform/external post ID, or
nonblank normalized caption. Collaborative creator associations connect creators
transitively, including creators without their own selected caption. Internal IDs
are kept as strings, never inferred from social handles.

Supported snapshot fields are `creator_id`, `creator_ids` and
`collaborative_creator_ids` (the latter two are lists of real IDs). Newly created
annotation-task/database classification datasets also retain known database
creator associations for identical platform/external content IDs. Existing frozen
datasets are never enriched retroactively: create a new dataset if identity
metadata needs correction. Unavailable collaborations cannot be reconstructed.

Exact duplicates are counted separately from conservative normalized duplicates.
Normalization applies **Unicode NFC**, strips leading/trailing whitespace and
collapses Unicode whitespace runs to a single space. It retains case, punctuation,
accents, hashtags and emoji. Original text/hashes are unchanged. Blank captions
never connect through a duplicate-text key. They can still connect through a real
shared creator or platform post identity. Repeated generic nonblank captions may
connect large groups deliberately to avoid text leakage.

Missing creator identities are reported by post ID and block freezing; supply
actual source identities in a new dataset. With fewer than three components,
three nonempty partitions are impossible. Overview/report still work.

## Allocation algorithm and reproducibility

Algorithm `connected-greedy-multilabel-v1` sorts components by decreasing caption
count, then feature rarity, with seeded tie-breaking over stable group IDs.
Features are caption count, every positive Topic/Purpose, per-dimension coverage,
and label combinations. For each indivisible component it selects the partition
with the smallest change in weighted squared target-count error, divided by the
feature's total support. Caption count weight is 4; coverage/label weights are 1;
combination weight is 0.25. The final available groups are reserved for empty
partitions when necessary. Fixed input/settings/seed give fixed membership.

This is approximate allocation, not exact stratification or global optimization.
Large groups can force substantial deviations; no group is split to improve a
ratio. Rare labels supported by fewer than three groups cannot occur in every
partition. Zero-support labels remain explicit. Per-split reports show actual vs
target caption proportions, coverage counts and positive-label counts, including
absolute deviations. Inspect missing labels before interpreting model metrics.

## Reports, counts and graphs

`report.html` embeds SVG graphs and styles with no CDN, network or external assets.
It shows captions per creator (top 40 in the graph; all in summary), per-label
positive-caption graphs, distribution tables, common combinations, origins,
blank/unusable counts, reference exclusions, largest groups, warnings, validation
and settings. `summary.json` preserves machine-readable statistics and per-post
reference exclusions. Caption membership is never silently reduced for incomplete
labels. Coverage exclusions apply to answer keys, not split assignment.

- **Caption percentage** = positive captions / all captions in the displayed
  dataset or partition. Multi-label percentages may sum above 100%.
- **Assignment percentage** = this label's assignments / all assignments in its
  dimension; within a nonempty dimension these sum to 100%.
- Per-dimension origin counts describe eligible reference captions. Raw source
  review origin counts count review records (possibly multiple reviewers per
  caption), with captions lacking source reviews reported separately.
- Known unusability comes from frozen review assessability, not a guess from text.
  Missing, unfinished, unresolved, stale-hash, policy-incompatible and conflicting
  labels remain explicit exclusions. No review is also distinct from a negative.

## Export contract and answer-key separation

```text
model_inputs/train.json
model_inputs/development.json
model_inputs/test.json
references/train.json
references/development.json
references/test.json
training/train_supervised.json
manifest.json
summary.json
report.html
README.txt
```

Only give **model_inputs/<partition>.json** to the existing mDeBERTa runner. Its
`posts` are whitelisted to `post_id`, `caption`, `caption_sha256`; top-level metadata
contains dataset/split identity and partition, without reference answers. No
labels, evidence, reviewer notes, biography or raw snapshot is included. The
existing `prepare` reader preserves split identity in `bundle.source_split` and
database run metadata; dataset identity remains linked normally. For example:

```bash
python -m tools.caption_classifier run-gui --source /path/export/model_inputs/development.json
```

`references/` contains dimension labels, availability and reviewer/revision/origin
provenance, separate from inputs. An unavailable dimension is `null` and has
`dimension_available[dimension] = false`. The intentionally supervised Train file
also includes captions; future training code MUST ignore dimensions with a false
mask. Never interpret null/unanswered labels as an empty negative label vector.

Use Development for model/threshold selection. Keep Test answer keys reserved for
final evaluation. AI-assisted Test references must be described as such; they are
not an independent human benchmark. The manifest preserves source selection,
reference review snapshots, memberships, group IDs, hashes and version identities.
Never give the full export folder/manifest/reference files to an inference model.

Outputs default to ignored `backend/classification_outputs/preparation/`. Exports
chosen elsewhere should stay outside Git. No passwords or environment files are
read into reports. Existing export directories are refused to prevent mixing
versions; if an export is interrupted, retry into a new directory.

## Integrity and transactions

Save locks the dataset/reference rows, verifies caption/reference hashes and the
complete preview source fingerprint, recomputes the deterministic proposal and
rejects changed data/settings/membership. Version allocation and inserts run in one
transaction with a PostgreSQL advisory lock per dataset. Failure rolls back both
split and membership writes. SQLite tests exercise application contracts; they do
not substitute for PostgreSQL row/advisory locks. Loading saved membership checks
exactly-once coverage, nonempty partitions, canonical grouping, no creator/text
leakage, source fingerprints and membership hash. Exports do not regenerate splits.

Frozen datasets/reference versions are the source of truth for this workflow.
Later edits to live marketplace captions or annotation decisions do not mutate
those snapshots or invalidate them. Direct edits to frozen records are unsupported
and cause integrity/stale-preview failures.

## Tests and troubleshooting

```bash
python -m tools.dataset_preparation.tests
python -m unittest tools.caption_classifier.tests tools.caption_classifier.storage_tests tools.caption_classifier.workspace_tests
python -m tools.annotation_facility.tests
python -m unittest discover -s tools/brandbridge_console/tests
```

Use an environment with existing backend test dependencies (including Alembic for
migration checks) and recent SQLite. Model inference is never required by these
checks. Existing backend PostgreSQL integration tests require an explicitly
configured TEST_DATABASE_URL; they must never target application data.

- Missing tables: rebuild backend and run Alembic upgrade; the console doesn't migrate.
- No datasets: create/freeze one in the existing selection workspace, then refresh.
- Empty reference: inspect eligibility/origins, reviewer filter and exclusions.
- Missing creators: fix source metadata and freeze a new dataset; don't invent IDs.
- Huge component: inspect shared posts/duplicate captions; accept deviations or
  curate a new dataset with explicit selection provenance. Don't break leakage rules.
- Stale preview: reload and preview again. Earlier frozen versions remain available.
- Failed export: select a fresh destination; database split membership remains saved.
- Tk missing: use a Python installation with Tk, then your existing environment.

## Modules and extension points

- `logic.py`: source validation, identity grouping, overview, statistics, allocation.
- `service.py`: frozen-source loading, transactions, versioning, saved validation, exports.
- `models.py`: additive split/membership mappings; registered in Alembic env.py.
- `report.py`: escaped self-contained HTML/SVG and JSON summary.
- `gui.py`: worker-thread orchestration and Tk controls; no allocation logic.
- `tests.py`: synthetic datasets, references, leakage and persistence contracts.

New grouping/normalization/loss behavior requires a new algorithm version. Add
source adapters through the existing classification selection workflow; maintain
explicit creator identity and exact hashes. Extend the inference whitelist only
when the classifier actually needs a field, never by copying arbitrary snapshots.

After freezing a split, **Classification → Run model on saved split → Run** lets
you choose its model and partition without manual exports, then evaluate completed
predictions against its frozen reference. See the
[classifier workflow and evaluation guide](../caption_classifier/README.md#run-a-model-directly-on-a-saved-split).
