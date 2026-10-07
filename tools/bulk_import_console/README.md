# Optional BrandBridge desktop bulk-import console

This is a small Python/Tkinter desktop application that launches the existing
backend importer inside local Docker. It contains no database code. It can live
outside the repository, or under tools/bulk_import_console/ in your branch.
Delete that folder later to remove the entire desktop interface. The backend
command/service/migration continue to work unchanged.

## Prerequisites

1. Apply the latest BrandBridge_Bulk_Importer patch.
2. Rebuild the backend: docker compose up --build -d backend
3. Apply migration: docker compose exec backend alembic upgrade head
4. Docker Desktop must remain running.
5. Python 3 with Tkinter on the teammate's machine. No pip packages are needed.
   Check Tkinter with: python3 -m tkinter

## Run on a Mac

Open this console folder in VS Code. In its terminal:

```bash
python3 console.py
```

Enter your uploader name. Choose the local BrandBridge_AI repository folder, the creator ZIP, and the folder
where reports should be saved. Leave provenance as PUBLIC_OBSERVABLE for the
Playwright-collected export you shared.

Click **Validate ZIP**. This runs the backend's offline dry run. Review the counts,
warnings and missing-field reports. The import button is enabled only after a
successful validation. Changing inputs requires validation again.

Click **Import into local database** to commit. Duplicate/conflict checks and
transaction rollback remain the backend's responsibility. Identical batches are
no-ops. The console copies the JSON/CSV/text reports to your computer and retains
remote reports for recovery if copying fails. Successful database writes are not
undone by a subsequent report-copy error; repeating the same batch retrieves the
audit without duplicate writes.

## Input format

The console's **Required input format** tab describes the accepted structure.

```text
any_folder/
  creator_handle/
    creator_data.json
    scraper_additional_data.json
  another_creator/
    creator_data.json
    scraper_additional_data.json
```

Compress that folder to ZIP. The creator_data.json schema matches the export you
shared: profile.value holds account information and media[].media holds posts.
Posts require shortcode. Unknown values stay null. Additional data records source
provenance and field evidence. See FORMAT_EXAMPLE.json for a small example.

This version does not accept arbitrary CSV/Excel, generic form JSON or direct API
responses. Adapters can be added to the backend later without changing the console.
Source origin must be accurate. One provenance per ZIP. Linking a creator later
does not relabel previously collected posts as authorized API data.

## Team use and boundaries

Every teammate selects their own checked-out repository and writes to its running
Docker Compose backend. In the repository's supplied Compose configuration this
means that teammate's LOCAL PostgreSQL, not one shared team database. Team members'
local databases do not synchronize automatically through GitHub. Git shares code,
not PostgreSQL records. A shared staging import endpoint can be added later.

The console does not change Docker configuration or select a remote database.
Do not point it at a modified Compose project unless you intend to target that
project's backend. No frontend upload page, permissions system or cloud uploader
is included. It does not apply migrations automatically or run embedding models.

## Code structure

- selection/start: snapshot UI choices and require a successful dry run.
- work: Docker service check, temporary ZIP copy, backend command, report copy.
- command: shell-free subprocess arguments and streamed output.
- poll: queue-driven main-thread UI updates.
- close: prevent closing while a run is active; no misleading cancellation.

Backend errors remain visible in the run log. Reports use a new folder for every
run. Closing the console does not stop Docker services. All ingestion rules remain
in the backend rather than being duplicated here.

## Uploader name

The uploader name is required. Install the matching updated backend importer
package, which accepts --uploaded-by and saves it in the committed batch audit.
The name is self-reported. On replay the original uploader is retained.
No additional database migration is required for this field.
