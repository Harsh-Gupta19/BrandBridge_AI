# Named research datasets: normal console

Launch from the repository root in your existing environment:

```bash
source backend/.venv-embeddings/bin/activate
python -m tools.brandbridge_console
```

The normal interface has two top-level entrances. **CORE — Data & Facilities** opens
the preserved ingestion, CORE annotation, embedding/search, classification, dataset
preparation, portable and run-history tools. **RESEARCH — Datasets & Experiments**
contains **Create Research Dataset**, **My Research Datasets**, and **Models & Results**.
Select an annotation task or preview/filter/select core records, name the dataset,
and create it. No JSON editing or UUID copying is needed. Existing research
collections appear in place through **Refresh my datasets**.

Read the [beginner dataset walkthrough](../research_workspace/README.md) and
[verification/changed-file report](../research_workspace/VERIFICATION.md).
Connections, explicit schema setup, logs, raw operations and original tools are under
**Settings / Advanced**. Neither launch command changes the application DATABASE_URL,
sets up schemas automatically or migrates/removes old datasets.

The original console remains available:

```bash
python -m tools.brandbridge_console --advanced
```

The focused CORE facility console is also available directly:

```bash
python -m tools.brandbridge_console --core
```

CORE facilities retain the original application `DATABASE_URL` behavior. Research
copying instead uses the explicit named CORE/RESEARCH connections and never writes
research changes back to CORE.

The remainder of this file documents those preserved Advanced facilities; their
older section labels describe the original tools, not the normal dataset screen.

---

# BrandBridge development console

**Datasets & evaluation → Prepare dataset and splits → Run** opens the dataset
preparation facility. It reuses frozen classification datasets/references and adds
creator/duplicate-separated split previews, versioned storage, reports and safe
model-input exports. Apply migration `0015_dataset_splits` first; see
[the preparation guide](../dataset_preparation/README.md).

Launch the existing importer, annotation, embedding and search workflows from one
local Tkinter window. This console adds no database tables, ML algorithms or web
services. The facility registry is in `registry.py`; backend logic stays in its
existing modules.

## Install and launch on your Mac

Install the package with `install_console.py` as described in the supplied
`INSTALL.md`, or copy `tools/brandbridge_console/` into your repository. Keep your
existing `tools/__init__.py`.

From the repository root, activate the same environment you already use for
embeddings:

```bash
source backend/.venv-embeddings/bin/activate
python -m tools.brandbridge_console
```

If your environment has a different name/location, activate that one instead.
The console uses **that Python interpreter** for fresh local subprocesses. It does
not select a different Python silently, install dependencies or download weights.
The launcher's only dependencies are the Python standard library and Tkinter.
Individual facilities need their existing dependencies:

```bash
python -m pip install -r backend/requirements-embeddings.txt
python -m tkinter
```

The second command should open a small Tk test window. Tkinter is part of your
Python installation, not a pip package. If `_tkinter` is missing on macOS, use a
Python installation with Tk support (such as the python.org macOS installer), then
create/activate its virtual environment and install the existing dependencies.
For Homebrew Python, install the matching `python-tk` package for your Python
version using your normal Homebrew setup.

Keep Docker Desktop and the repository's existing services running as needed. The
console never starts services, rebuilds Docker images or applies migrations.
The inspected repository migration head is `0012_annotation_facility`; Overview
reads the files at runtime rather than assuming that head remains constant.

The database check and backend commands read existing backend Settings with
`backend/` as the working directory. Thus the root `.env`, `backend/.env`, shell
overrides and the backend's existing default connection apply. The bulk importer
continues using the database configured in your Compose **backend container**.
A customized Compose database can therefore differ from the host-side worker's
connection; check your existing configuration if those tools show different data.

## What each section does

| Section | Controls and behavior |
| --- | --- |
| Overview | Git branch/commit/dirty state; interpreter/environment; read-only SQL connection and migration checks; Docker running services; dependencies and stored configurations |
| Data ingestion | Opens the existing Docker-backed importer with repository and a unique report folder prefilled |
| Embeddings | Preview coverage, generate/resume, read configuration/run audits; only existing worker flags are exposed |
| Search and comparison | Search one/several stored UUIDs, create original HTML/CSV/JSON reports, calculate existing metrics from saved human judgments |
| Annotation | Opens the unchanged task manager/editor and its original dataset/suggestion/history controls |
| Portable inference | Export source bundle, package runtime, run inference locally, validate returned results and commit validated results |
| Models and code | Read actual model registry/adapter specifications without importing ML packages; locate cache snapshots and show stored configuration metadata |
| Run history | Filter, inspect settings, read live/saved logs, open folders/reports and compare two saved runs |

Unavailable dependencies disable the facility and explain what is missing. Database
operations additionally require a successful Overview check. Refresh Overview after
installing packages or fixing a connection. A connection check does not guarantee
all required tables exist; the existing backend remains responsible for detailed
migration errors. Classification is an explicit disabled extension point because
no integrated classification CLI was found in the supplied repository.

## Walkthrough

### 1. Open the importer

Select **Data ingestion → Open bulk importer → Run**. In its existing window, enter
your uploader name, choose a creator ZIP and provenance, then **Validate ZIP**.
Review its counts/warnings before using its enabled database-import button.
Close the importer window after its work finishes.

The console mirrors importer logs and report locations. Its history row is a
**desktop window session**, not an individual validation or database transaction.
A completed session means the window closed normally; inspect internal reports for
validation/import outcomes. The importer retains its own per-operation report
folders and backend audit. The existing window prevents closing during an operation;
the parent console deliberately disables cancellation for this facility because
killing a Docker client is not a reliable rollback of its container command.

### 2. Launch annotation

Refresh Overview and resolve the database/dependency check. Select **Annotation →
Run**. Use the original task manager to filter/select posts, create a fixed task,
annotate, import AI suggestions or export decisions. Its database identity and
review history are unchanged. This console records the launched window session;
reviewer/task choices and decisions remain in the annotation facility's database.
Save decisions before closing or cancelling the annotation window.

Conventional exports in `tools/annotation_facility/annotation_outputs/` are visible
through Browse reports. Exports saved elsewhere stay at the location you chose.

### 3. Preview and generate embeddings

First choose **Embeddings → Preview source coverage**. Choose caption/bio, optionally
set a positive sample limit and Run. Preview reads the database without downloading
weights. Results appear in the log.

Then choose **Generate / resume embeddings**, select a model and operator, and start
with a small limit such as 20. Batch size 1 can be useful for Qwen on a MacBook Air.
CPU is the initial setting; MPS/CUDA must be supported by your installed hardware
and packages. Offline mode requires the requested weights/revision already cached.
Preview command shows the exact argument array rendered for reading.

The backend skips complete identical jobs. There is **no force-regeneration CLI
flag**, so that entry is disabled. Editing code does not invalidate stored vectors.
A meaningful processing change needs a versioned backend configuration/processing
change before regeneration can be relied on. Do not delete database jobs to force
it from this console. Pin recorded weight revisions and preserve package/settings
compatibility when reproducing or resuming an experiment. A model setting change
can create a new configuration, with the backend's normal fingerprinting rules.

### 4. Search and human review

Refresh Overview after generation to load configuration UUIDs. Select **Search /
compare configurations**, Cmd/Ctrl-click stored configurations (or paste UUIDs),
enter the same campaign query, choose top-k/unit and Run.

Open `review.html` from its history row or Browse reports. The existing report lets
you label relevance and download judgments JSON. Select **Evaluate human judgments**
with that run's `results.json` and your downloaded judgments to calculate metrics.
Do not compare raw cosine scores between different encoders; compare evidence,
coverage and human relevance for identical queries and retrieval units.

### 5. Find model code and weights

Select **Models and code**, then a model row. View its identifier, adapter path,
native width, token limit, package availability and stored configurations/revisions.
Use Open adapter, Open in VS Code, Open documentation or Open weights folder.
Install VS Code's `code` command from its Command Palette if that action is unavailable.

Cache discovery follows inherited `HF_HUB_CACHE`, `HUGGINGFACE_HUB_CACHE`, `HF_HOME`
and `XDG_CACHE_HOME` settings, then the usual Hugging Face home cache. Snapshot
presence is **not proof of complete weights/tokenizers**; the underlying loader
will validate/load them. A cache location cannot confirm device availability.
No weights are loaded/downloaded merely to inspect this page.

### 6. Compare after code changes

Save changed files in VS Code, then run the operation again. Each run launches a
fresh Python process and gets a unique directory. Select **Run history**, Cmd/Ctrl-
click two rows and **Compare two selected runs**. The comparison shows both settings,
Git details and saved search evidence when available; original reports are linked.
For non-search runs it compares metadata and links available HTML reports.

A new host process picks up saved host code. Changed Docker backend code needs the
normal image rebuild, because Compose does not mount backend source in the supplied
configuration. Cached embeddings still follow backend reuse rules. Console Git
commit/dirty-state metadata does **not** preserve exact uncommitted code. Commit
reviewed changes in your normal team workflow for better reproducibility; the console
never commits or pushes.

### 7. Portable inference

Use **Export source bundle**, then **Package inference runtime**. Source export goes
into the selected run's folder. The existing packaging script also writes its
standard fixed-location runtime ZIP; the adapter copies it into the console run
folder. The notebook/remote transfer remains the existing workflow described in
`docs/portable-embeddings.md`. The console does not connect to Colab or upload data.

Local portable inference requires a **recorded immutable 40-character weight
revision**. Each console run uses a fresh output directory. To resume an existing
portable checkpoint directory, use the existing CLI documented in the portable
README; this first console version does not expose a resume-output-directory option.

After receiving/extracting results, choose **Validate returned results (rollback)**,
select the matching bundle/results folder/operator, and Run. Review its log. Only
then choose **Import validated results — writes database** with the same inputs.
The gate checks the successful validation record and SHA-256 over the current bundle
and all result-folder files. Changed files/operator/paths require a new validation.
The supervisor rechecks this gate before execution. The backend still performs its
own current-source checks and atomic transaction. Validation is not an approval of
results from an untrusted source. The console never changes result metadata to
force configuration compatibility.

## History, cancellation and outputs

Default storage is ignored `backend/embedding_outputs/console/`:

```text
console/
  preferences.json
  <UTC timestamp>-<unique suffix>/
    run.json
    console.log
    bootstrap.log
    outputs/                 # when the original workflow accepts an output folder
  comparisons/
```

Each record includes parameters, model/configuration IDs, interpreter, command,
working directory, Git branch/commit/dirty flag, timestamps, status, exit code and
output locations. Backend model configuration metadata stays authoritative for
resolved weight/package versions. Preferences store your last non-secret selections.
No passwords, tokens or full environment dumps are intentionally recorded. Logs
scrub database URLs, secret assignments and known environment/.env secret values;
original backend-generated reports retain their existing formats and may contain
collected text. Keep output folders private and ignored by Git.

Only one console-managed operation is allowed at a time per normal console session.
Backend configuration locks remain authoritative if another CLI/console instance
runs concurrently. Generation commits individual sources; cancelling it does not
undo already committed sources. The backend owns its retry/interruption semantics.

For CLI operations, Cancel requests SIGINT for the child process group, then SIGTERM
and SIGKILL if necessary. No percentage progress is invented: activity and logs are
shown. Annotation cancellation closes the launched window after a save reminder.
Importer cancellation is disabled as described above.

An independent supervisor keeps writing metadata/logs if you close the console.
Reopen it to inspect/cancel an active run. Dead/stale supervision is recorded as
**interrupted**, never as a successful completion; inspect the backend audit before
retrying. Sudden supervisor/machine failure can require manual backend recovery.
The console does not attach itself to jobs launched independently in other terminals.

## Adding a facility

See [EXTENDING.md](EXTENDING.md). Add one explicit declaration rather than new GUI
logic. Local CLI/business logic remains in the implementation you register.

## Code map

| File | Responsibility |
| --- | --- |
| `registry.py` | Typed fields, facility declarations, validation, prerequisites and argument construction |
| `ui.py` | Tk widgets/forms, background checks, report browsing, log polling and history actions |
| `history.py` | Atomic records, Git metadata, file-signature gate, output discovery and redaction |
| `supervisor.py` | Independent fresh-process execution, live logs, heartbeat, cancellation and final state |
| `bridge.py` | Launch existing importer with defaults/log mirroring; copy packaged runtime output |
| `probe.py` | Read-only backend Settings/connection/migration/configuration subprocess |
| `inspection.py` | Read actual model specs/registry, cache snapshots and migration graph without model imports |
| `comparison.py` | Escaped side-by-side saved-run report |
| `tests/` | Synthetic standard-library tests; no model downloads or working database access |

## Verification and local checks

```bash
python -m tools.brandbridge_console --check
python -m unittest discover -s tools/brandbridge_console/tests -v
python -m tools.brandbridge_console
```

See [VERIFICATION.md](VERIFICATION.md) for what was checked in the build environment
and what needs a trial on your Mac. `--check` lists file/package prerequisites; it
does not open a GUI or connect to the database. Launching Overview adds asynchronous
read-only service/configuration checks.

### Run and evaluate a saved classification split

Use **Classification → Run model on saved split → Run** to choose the implemented
model, dataset, saved split and partition without manual exports. After the
existing model runner finishes and saves predictions, refresh completed runs,
select them and evaluate against that split's frozen reference. See the
[classifier guide](../caption_classifier/README.md#run-a-model-directly-on-a-saved-split)
for the workflow and metric interpretation.
