# BrandBridge Annotation Facility

One desktop app for selecting fixed datasets from PostgreSQL and labeling captions
manually or confirming separately prepared AI suggestions. This tool lives next
to `tools/bulk_import_console/`. Existing embedding and importer code is unchanged.

## What the app does

1. Filter database posts and inspect previous selection history.
2. Select specific displayed rows or draw a reproducible random sample.
3. Create a named task with frozen post IDs, captions, metadata and label schema.
4. Annotate blank fields, or export the task for AI and import returned suggestions.
5. Confirm, flag, skip or save drafts; each reviewer has a separate current decision.
6. Export decisions, suggestions, exposure records and revision history.

The eight annotation dimensions remain: **topic, subject/subtopic, purpose,
language, disclosure, assessability, evidence and notes**. Topics/purposes/languages
allow multiple selections where appropriate. Subjects are free text tags separated
by semicolons. The original apps' vocabulary and evidence rules are retained in
`labels.py` and `LABEL_GUIDE.txt`; no historical labels are silently renamed.

## Install and launch on your Mac

Use the existing embedding environment. Keep Docker/PostgreSQL running. From the
repository root:

```bash
cd backend
python -m alembic upgrade head
cd ..
python -m tools.annotation_facility.tests
python -m tools.annotation_facility
```

The new revision is `0012_annotation_facility`, after `0011_text_embeddings`.
It creates six new annotation tables and indexes. It does not rewrite existing
creator/post/embedding rows. Database model registration uses a small bridge in
`backend/app/models/annotation_facility.py`; the implementation is in this folder.

Dependencies are already in `backend/requirements-embeddings.txt`. Tkinter is also
required for the desktop interface. Check with `python -m tkinter`; this should
open a test window. Tkinter is supplied by the Python installation, not this app.
The tests do not open a graphical window.

The existing backend reads `DATABASE_URL` from its environment/.env configuration.
The default connection is your local PostgreSQL instance. Do not enter or share
passwords in source code. The app does not start Docker or apply migrations on launch.

## Choose a fixed dataset

Enter your reviewer/task creator name. Use the same unique name consistently.
Open **Choose data / create task**:

- Reuse the task type `caption classification` for successive rounds of this same
  labeling exercise. Put round names in **Task name**, not **Task type**.
- Filter by creator name/handle, platform, format, caption text, provenance,
  creator country/city and publication dates. Blank filter fields mean no restriction.
- Nonempty captions only is enabled initially; disable it to annotate missing text.
- Dates use YYYY-MM-DD. A publication end date includes that whole day in UTC.
  Posts without publication dates do not match a publication date restriction.
- Preview posts, select rows with Cmd/Ctrl-click, or select all displayed posts.
- Optional sampling uses the displayed preview, not unseen matching rows. Increase
  the preview limit first if you want a larger pool. The app displays total matches
  versus displayed count and never silently claims that a capped preview is complete.
- Random sampling uses the seed, and task filters record sampling settings.
- Click **Create fixed task**. Selected post IDs are fixed; newly collected posts
  are not added to an existing task automatically.

Filters/history and caption hashes are rechecked during task creation. If another
person selected posts while you were creating a fresh-only task, refresh the preview.
A changed caption also requires a fresh preview. Frozen captions remain available
if a marketplace post is later changed or deleted.

### Previous selection filters

History is scoped to the normalized task type. Spaces/case are normalized; distinct
names remain distinct types. Choose an existing type rather than inventing synonyms.

| Filter | Meaning |
|---|---|
| Not previously selected | No earlier facility task of this type selected the post |
| Previously selected | At least one earlier task selected it |
| Selected but not completed | Previously selected, with no Saved decision in any round of this type |
| Previously completed | At least one Saved decision exists in any round of this type |
| All | Include both new and reused posts |

The preview shows earlier task counts and Saved decision counts. **Show selected
post history** shows task name, selection date, reviewer and status. Counts distinguish
selection from completion; Draft, Skipped and Needs another look are not completion.
A Saved decision is a completed reviewer judgment, not an adjudicated consensus.
Deliberately reuse posts using All or Previously selected for another independent
reviewer or a repeat-labeling exercise.

## Manual or AI-assisted annotation

In **Existing tasks / annotate**, select one task and enter a reviewer name.
Leave **Prefill unseen posts from AI suggestions** off to start with blank fields.
Turn it on to load suggestions for unreviewed posts that have them. Already saved
human decisions open as saved decisions. Posts without suggestions still open blank.

The annotation window retains caption selection, exact evidence highlights, multiple
labels, subject tags, notes, creator/status filters and explicit Save/Confirm.
The reviewer name is fixed while that editor window is open. Return to the manager
to open the task for another reviewer.

- **Confirm & next** records a Saved decision.
- **Save chosen status** supports Draft or Needs another look.
- **Skip post** records Skipped; it is not a completed annotation.
- **View AI suggestion** and **Use AI suggestion** record suggestion exposure.
- Opening/prefilling suggestions does not create or confirm a human decision.
- Any later save after known AI exposure is marked AI-assisted, including exposure
  in another facility round containing the same post and caption snapshot.
- Suggestions are versioned separately and never overwrite a saved human decision.
- Two reviewers do not overwrite one another. Two windows editing the same reviewer
  decision detect a revision conflict and require reloading before saving.

Names are self-reported identities, not authenticated accounts. An independent
annotation also requires that the reviewer has not seen suggestions outside this
app; the app can only record exposure it knows about.

## Export a task for separate AI labeling

Select the task and click **Export task for AI**. The JSON includes its task UUID,
post UUIDs, frozen captions/hashes, label schema and full labeling guide. Send this
file to your chosen AI workflow separately. This app does not call an LLM itself.

Ask the AI to return a JSON object with the same `task_id` and a `reviews` list.
Each entry needs:

- `post_id`: exactly the exported database post UUID.
- `caption_sha256`: exactly the exported caption hash.
- `assessability`: an exported assessability label, or empty/omitted if not assessed.
- `labels`: Topic, Subject, Purpose, Disclosure and Language, each a list.
  Unanswered dimensions may be empty lists or omitted; omitted keys become empty lists.
- `evidence`: keys such as `Topic|Beauty & personal care`, each containing exact
  excerpt/start/end entries. Offsets count Python Unicode characters from zero;
  the end is exclusive. They are not byte or UTF-16 offsets.
- `notes`: text; describe uncertain or Other cases. May be omitted when not needed.
- `status`: optional. Imports always normalize it to Needs another look, never Saved.

Positive topic, subject, purpose and explicit commercial labels require evidence;
language labels do not. Empty means not answered; Unable to determine means the
dimension was assessed but the caption was insufficient. No explicit disclosure
observed means the caption was checked, not that disclosure was left unanswered.
Missing/unusable captions need
empty label lists. The supplied `ai_response_example.json` is synthetic and illustrates
this format; its fake IDs/hashes are not an import for your actual tasks.

Use **Import AI suggestions**. Both partial batches and partially filled posts are
allowed. Omitted posts remain manual/unreviewed. Omitted labels, evidence and notes
default to empty objects/lists/text. Missing assessability remains blank. No labels
are invented to fill gaps. Unknown/duplicate posts, wrong task IDs, mismatching caption
hashes, unsupported labels and invalid evidence reject the whole batch. Identical
suggestions are skipped on repeat import; changed suggestions create a new version.
Close/reopen an annotation editor after importing a new batch to refresh its data.

Review partial suggestions in the editor and fill the remaining dimensions yourself.
Use **Draft** and **Save chosen status** to retain unfinished work. **Confirm & next**
and **Needs another look** still require assessability and an answer for all five
dimensions (or explicit Unable to determine), with evidence for positive claims.
Missing/unusable captions are the exception and must have empty labels/evidence.
Existing suggestions without a status are normalized when read; historical stored
suggestions and saved human reviews are not rewritten. No database migration is needed.

The original app's `pilot.json` uses Instagram references rather than database UUIDs.
Do not import that legacy file directly as a new task's AI response.

## Exports and existing work

**Export decisions / history** exports all reviewers, current decisions, suggestions,
exposure and historical revisions for the selected task. The annotation window's
**Export & backup** also emits a confirmed independent subset. These JSON exports
are not a full PostgreSQL backup; database backup is handled separately.

Your original SQLite annotation/review databases are not moved, changed or deleted.
Old pilot selections/reviews are not automatically registered in this facility's
history. Preserve their original Export & backup files. A later legacy import needs
post-ID mapping and caption checks; that is not guessed by this version.

Save private JSON exports under ignored `annotation_outputs/` in this folder. Git
tracks code and the synthetic response example, not collected captions or decisions.

## Team use

Each machine uses its configured database. For everyone to see the same tasks and
history, configure access to the same approved PostgreSQL database. Independent
local database copies do not synchronize automatically. This internal desktop
utility is not an authenticated web portal and does not provision remote DB access.

## Code map and tests

| File | Responsibility |
|---|---|
| `manager.py` | Database filters, preview, task selection, JSON import/export |
| `editor.py` | Shared manual/AI-assisted caption labeling interface |
| `service.py` | Transactions, snapshots, history, suggestions and decision revisions |
| `models.py` | Additive SQLAlchemy task/annotation tables |
| `labels.py` | Original vocabulary and strict label/evidence validation |
| `adapter.py` | Connects the editor to a task and reviewer |
| `tests.py` | Synthetic workflow and storage contract tests |

Run `python -m tools.annotation_facility.tests` from the repository root. These
checks use temporary SQLite databases; they never touch your source DB. PostgreSQL
migration/lock checks are in the existing integration test file and require a
separate disposable `TEST_DATABASE_URL`. Never point that at your working dataset.
Graphical layout and your real PostgreSQL connection need a trial on your Mac.
