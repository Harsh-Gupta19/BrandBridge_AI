# BrandBridge Annotation Facility — policy 2.0

Select frozen caption tasks from PostgreSQL, annotate manually or review separately
prepared AI suggestions, and save reviewer decisions with provenance and history.

## Launch

Use your existing backend environment and keep the configured PostgreSQL/Docker
service running. From the repository root:

```bash
python -m tools.annotation_facility
```

The development console can launch the same facility. This update needs no new pip
dependencies and no new database migration. The original annotation migration
0012_annotation_facility must already be installed. The app does not apply migrations
or start Docker automatically. Database credentials remain in existing environment
configuration; never put them in code or exported files.

## Tasks and policy versions

New tasks use policy 2.0, including Gadgets and Technology and Children Products.
The Existing tasks table shows each task's policy version. Policy 1.0 tasks retain
their original topic/disclosure vocabulary, guide, suggestions and saved decisions.
They can still be opened, imported into and saved without reinterpretation.

To use the same captions under the revised policy:

1. Enter your reviewer name, select the original task and click Create revised-policy copy.
2. Enter a new task name. A new task ID is created with the same frozen captions.
3. Open the new task to annotate, or export the new task for AI.

The copy starts with no human reviews or AI suggestions. It does not copy prior
labels into the new policy. Known AI exposure remains tracked across rounds for the
same source post/caption. Do not relabel an AI-exposed post as an independent judgment.
AI responses must match the new task ID and caption hashes. Source caption changes
since the original round do not change the copied frozen captions.

## Topics, subjects and purposes

Choose all caption-supported topics. Each selected topic displays its own subject
dropdown. Select a subject and click Add subject; repeat to add several. The existing
subject field allows custom tags separated by semicolons. Suggested subjects are
optional, not exhaustive restrictions, and topic selection does not assign subjects.
The add button avoids duplicate case variants. Removing a topic does not silently
delete subject tags already entered; review those tags yourself.

New tasks snapshot the suggested catalog in annotation_tasks.label_schema. Changes
to subject_catalog.json affect newly created tasks; existing policy 2.0 tasks retain
their saved suggestions. Custom post tags do not automatically become shared choices.
The JSON catalog is the maintained default list, not a list of registered brands.
For Other, enter a supported specific subject. Unable to determine has no suggestions.

Purpose remains a separate dimension: Tutorial/how-to, Review/evaluation,
Recommendation, Comparison, Personal experience/story, Information/explanation,
Entertainment and Showcase. Use Unable to determine where needed. Read the full
policy using Labelling guide. All judgments are caption-only.

## Brand mention & commercial disclosure

The UI uses the expanded title, while the internal dimension key remains Disclosure.

1. Enter the brand name/handle exactly as it appears in the caption.
2. Choose Brand praised, Brand mentioned neutrally, Brand criticized or Mixed brand evaluation.
3. Click Add / update brand. The matching summary brand label is set automatically.
4. Select the Brand evidence target, highlight the brand reference and evaluation in
   the caption, and click Attach selected caption text. You may attach several excerpts.
5. Add separate records for additional brands. Select a record to edit/remove it.
6. Select the commercial assessment: paid, gifted, affiliate, no explicit commercial
   disclosure, Unclear, combined absence, or Unable to determine as appropriate.

Brand evaluation checkboxes are read-only summaries driven by the brand records.
Use one evaluation per brand. Mixed evaluation captures praise and criticism of the
same brand; different brands can have different evaluations. A brand record is part
of this annotation, not a registered marketplace brand account.

Brand evaluations may coexist with disclosed relationships or commercial absence/
Unclear. Paid, gifted and affiliate can coexist. No explicit commercial disclosure
observed and Unclear are incompatible with each other and with positive relationship
labels. No explicit disclosure or brand mention observed and Unable to determine
must each stand alone. Brand tags/praise/purchase links do not prove payment. Brand
praise alone does not justify Unclear. Absence does not prove unpaid content.

Brand records and their exact evidence are saved with decisions, suggestions and
revision history. Positive labels require evidence. Brand record evidence must also
include the written name/handle, and confirmed brand labels require brand records.

## AI export/import

Export task for AI contains frozen captions/hashes, the task's own policy, subject
suggestions, its guide and response_template with exact output keys. Ask the AI to
fill that template. The internal label keys are Topic, Subject, Purpose, Disclosure
and Language, with lists of strings. Evidence uses Dimension|Label keys and lists of
{start, end, excerpt}; offsets count Python Unicode characters, end exclusive.
Policy 2.0 adds brand_mentions: [{brand, evaluation, evidence: [...]}].

Partial batches and partially filled posts are allowed. Missing dimensions remain
empty; missing assessability stays blank. No guessed labels or automatic absence
judgments are inserted. Supplied positive labels and brand records still need valid
caption evidence. Unknown IDs, hashes, vocabulary or mismatching evidence reject the
whole batch. Identical normalized responses are skipped; changed ones are versioned.

The importer also supports known plural/case dimension aliases and the nested exact-
quote evidence format used by your other AI platform. Matching quotes are converted
to character offsets (the first exact occurrence if repeated). Combined semicolon
subject strings are split into tags. This changes structure, not semantic judgments.
Unknown label meanings are rejected rather than guessed or mapped to the new policy.

Status is normalized to Needs another look. Opening/viewing/prefilling suggestions
does not confirm them. Close/reopen the editor after importing to refresh its data.
The example JSON is synthetic and cannot be imported directly into your actual tasks.

## Human workflow and exports

### Bulk review of AI suggestions

In Existing tasks / annotate, enter your reviewer name, select a task and click
**Bulk review AI suggestions**. The window lists only posts with suggestions and
no existing decision by that reviewer. Select a row to inspect its full frozen
caption, labels, brand records and exact evidence. Viewing records AI exposure;
it does not save a decision. Use Cmd/Ctrl-click to select inspected rows and click
**Confirm selected inspected rows**, then explicitly approve the confirmation.

Each selected row is validated and saved independently through the normal service,
with AI-assisted origin, human confirmation and revision history. Rows that were
not inspected, have incomplete labels, changed suggestions or concurrent reviews
are rejected and reported; successful rows remain saved. Existing decisions,
including drafts, must be revised in the individual editor. Use that editor for
corrections or Needs another look. Reopen the bulk window after imports or edits
to refresh its pending list. No migration or new dependency is required.

Read caption, choose assessability, topics, subjects, purposes, brand/disclosure and
language, attach evidence, and Confirm & next. Confirm saves a completed judgment;
it is not independently verified truth. Draft allows unfinished work. Needs another
look requires complete fields but flags reconsideration. Skipped is not completion.
Missing/unusable requires empty labels, brands and evidence.

Empty means unanswered; Unable to determine means assessed but insufficient evidence;
absence means checked. Viewing/using suggestions records AI assistance for subsequent
saves by that reviewer. Saved human decisions remain until explicitly revised.
Names are self-reported identities, not authenticated accounts. Two reviewers have
separate decisions; concurrent revisions of the same decision are checked.

Export decisions / history preserves task policy, every reviewer's decisions, AI
suggestions, exposure and revisions. Export & backup additionally emits a confirmed
independent subset. These are annotation exports, not full PostgreSQL backups.

## Database storage

See DATABASE_POLICY_STORAGE.md. No table/column migration is needed: the existing
JSONB fields hold versioned contracts, per-brand evidence and subject tags. Saved
payloads carry schema_version and human_confirmed. Existing records are not backfilled,
renamed or silently upgraded. All writes go through the existing transactional service.

## Verification

From your repository root and existing environment:

```bash
python -m tools.annotation_facility.tests
```

Tests use temporary SQLite contract databases, never your working database. They
cover policy combinations, exact evidence, multi-brand records, subject dropdown
selection, partial imports, concurrency/revisions, exports and legacy preservation.
The native Mac UI and live PostgreSQL connection need a local trial.

## Code map

- manager.py: selection, new rounds, task copies, import/export and policy display.
- editor.py: topic dropdowns, custom subjects, brand records and review controls.
- labels.py: versioned vocabulary, normalization and strict confirmation validation.
- subjects.py / subject_catalog.json: reusable dropdown suggestions and tag handling.
- service.py / adapter.py: transactional persistence, editor integration and exports.
- models.py: existing additive annotation tables, unchanged by this update.
- tests.py / policy_tests.py: isolated workflow and policy tests.
- LABEL_GUIDE.txt / LABEL_GUIDE_v1.txt: new and original caption-only policies.
