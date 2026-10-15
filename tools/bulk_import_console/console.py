"""Optional desktop launcher for the BrandBridge backend importer.

This module owns no database logic and needs only Python's standard library.
All validation and writes remain in `python -m app.ingestion` inside Docker.
Delete this entire folder to remove the launcher without affecting the backend.
"""

from __future__ import annotations

import json
import queue
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

FORMAT = """INPUT FORMAT: one ZIP of per-creator Playwright research exports

Any top-level folder name is accepted. Each creator folder must contain:
  creator_data.json
  scraper_additional_data.json (recommended; includes source evidence)

creator_data.json:
  profile.value: username, name, biography, id (null if unavailable),
                 profile_picture_url, followers_count, media_count
  profile.url: public profile URL
  media: a list of objects containing a media object
  media[].media: shortcode (required), caption, media_type,
                 media_product_type, timestamp, like_count, comments_count,
                 permalink, thumbnail_url

scraper_additional_data.json:
  data_provenance: PUBLIC_OBSERVABLE / SYNTHETIC /
                   CREATOR_PROVIDED / AUTHORIZED_API
  verified_by_oauth: true only when source evidence establishes linking
  profile.field_evidence and media[shortcode]: available source evidence

Use null for unavailable values. Do not invent numeric Instagram IDs.
Timestamps, when supplied, must include a timezone.
One provenance type per ZIP. Source labels must match the selection.
AUTHORIZED_API requires verified_by_oauth=true for every creator.

CSV files, Excel sheets and arbitrary API/form JSON are not accepted.
HTML/media/other files may remain in the ZIP; the importer ignores them.
"""


class Console:
    """Select local files, run backend commands asynchronously and display reports."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.events = queue.Queue()
        self.validated = None
        self.busy = False
        self.uploader = tk.StringVar()
        self.repo = tk.StringVar()
        self.archive = tk.StringVar()
        self.reports = tk.StringVar(value=str(Path.home() / "BrandBridge_Import_Reports"))
        self.provenance = tk.StringVar(value="PUBLIC_OBSERVABLE")
        self.status = tk.StringVar(value="Select your repository and ZIP, then validate.")
        self.last_report = None
        root.title("BrandBridge — Bulk Data Import")
        root.geometry("950x780")
        root.minsize(780, 650)
        outer = ttk.Frame(root, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="BrandBridge bulk creator import", font=("", 18, "bold")).pack(
            anchor="w"
        )
        ttk.Label(
            outer,
            text="Optional desktop console. Database writes run through your local Docker backend.",
            wraplength=880,
        ).pack(anchor="w", pady=(5, 12))
        self.controls = []
        name_row = ttk.Frame(outer)
        name_row.pack(fill="x", pady=5)
        ttk.Label(name_row, text="Uploader name", width=20).pack(side="left")
        name_entry = ttk.Entry(name_row, textvariable=self.uploader)
        name_entry.pack(side="left", fill="x", expand=True)
        self.controls.append(name_entry)
        self.path_row(outer, "Repository folder", self.repo, self.pick_repo)
        self.path_row(outer, "Creator export ZIP", self.archive, self.pick_zip)
        self.path_row(outer, "Save reports to", self.reports, self.pick_reports)
        row = ttk.Frame(outer)
        row.pack(fill="x", pady=5)
        ttk.Label(row, text="Source provenance", width=20).pack(side="left")
        combo = ttk.Combobox(
            row,
            textvariable=self.provenance,
            state="readonly",
            width=30,
            values=["PUBLIC_OBSERVABLE", "SYNTHETIC", "CREATOR_PROVIDED", "AUTHORIZED_API"],
        )
        combo.pack(side="left")
        self.controls.append(combo)
        ttk.Label(
            outer,
            text="Collected ZIP: use PUBLIC_OBSERVABLE. "
            "Import creates unclaimed profiles, not login accounts.",
            wraplength=880,
        ).pack(anchor="w", pady=(2, 8))
        buttons = ttk.Frame(outer)
        buttons.pack(fill="x", pady=6)
        self.validate_button = ttk.Button(
            buttons, text="1. Validate ZIP — no database writes", command=lambda: self.start(False)
        )
        self.validate_button.pack(side="left")
        self.import_button = ttk.Button(
            buttons,
            text="2. Import into local database",
            command=lambda: self.start(True),
            state="disabled",
        )
        self.import_button.pack(side="left", padx=8)
        ttk.Button(buttons, text="Open latest report", command=self.open_report).pack(side="left")
        self.progress = ttk.Progressbar(outer, mode="indeterminate")
        self.progress.pack(fill="x", pady=6)
        ttk.Label(outer, textvariable=self.status, wraplength=880).pack(anchor="w", pady=5)
        notebook = ttk.Notebook(outer)
        notebook.pack(fill="both", expand=True)
        self.log = self.text_tab(notebook, "Run log and summary")
        instructions = self.text_tab(notebook, "Required input format")
        instructions.configure(state="normal")
        instructions.insert("end", FORMAT)
        instructions.configure(state="disabled")
        ttk.Label(
            outer,
            text="Install the backend importer first and apply migration 0010_bulk_ingestion. "
            "This console does not apply migrations or change database settings.",
            wraplength=880,
        ).pack(anchor="w", pady=(10, 0))
        for variable in [self.repo, self.archive, self.reports, self.provenance, self.uploader]:
            variable.trace_add("write", self.invalidate)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def path_row(self, parent, label, variable, picker):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=5)
        ttk.Label(row, text=label, width=20).pack(side="left")
        entry = ttk.Entry(row, textvariable=variable)
        entry.pack(side="left", fill="x", expand=True)
        button = ttk.Button(row, text="Browse", command=picker)
        button.pack(side="left", padx=(8, 0))
        self.controls.extend([entry, button])

    @staticmethod
    def text_tab(notebook, label):
        frame = ttk.Frame(notebook)
        notebook.add(frame, text=label)
        text = tk.Text(frame, wrap="word", state="disabled", padx=10, pady=10)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        return text

    def pick_repo(self):
        value = filedialog.askdirectory(title="Choose BrandBridge_AI (contains docker-compose.yml)")
        if value:
            self.repo.set(value)

    def pick_zip(self):
        value = filedialog.askopenfilename(
            title="Choose creator export ZIP", filetypes=[("ZIP archive", "*.zip")]
        )
        if value:
            self.archive.set(value)

    def pick_reports(self):
        value = filedialog.askdirectory(title="Choose report output folder")
        if value:
            self.reports.set(value)

    def invalidate(self, *args):
        self.validated = None
        self.import_button.configure(state="disabled")

    def selection(self):
        """Snapshot inputs; changing any selection requires fresh validation."""
        repo = Path(self.repo.get()).expanduser().resolve()
        archive = Path(self.archive.get()).expanduser().resolve()
        reports = Path(self.reports.get()).expanduser().resolve()
        if not (repo / "docker-compose.yml").is_file():
            raise ValueError("Select the repository folder containing docker-compose.yml.")
        if not archive.is_file() or archive.suffix.lower() != ".zip":
            raise ValueError("Select an existing creator ZIP file.")
        uploader = self.uploader.get().strip()
        if not uploader or len(uploader) > 120:
            raise ValueError("Enter your uploader name (1–120 characters).")
        stamp = archive.stat()
        return (
            str(repo),
            str(archive),
            str(reports),
            self.provenance.get(),
            stamp.st_size,
            stamp.st_mtime_ns,
            uploader,
        )

    def start(self, commit):
        """Start one worker; imports require a successful unchanged dry run."""
        if self.busy:
            return
        try:
            selection = self.selection()
            if commit and self.validated != selection:
                raise ValueError("Validate this ZIP and review its report before importing.")
        except (ValueError, OSError) as exc:
            messagebox.showerror("Check inputs", str(exc))
            return
        self.busy = True
        for widget in self.controls:
            widget.configure(state="disabled")
        self.validate_button.configure(state="disabled")
        self.import_button.configure(state="disabled")
        self.progress.start(10)
        self.status.set(
            "Importing into the local database…"
            if commit
            else "Validating ZIP… no database writes."
        )
        threading.Thread(target=self.work, args=(selection, commit), daemon=True).start()

    def command(self, repo, arguments):
        """Use argument arrays, never shell interpolation, and stream command output."""
        self.events.put(("log", "> docker compose " + " ".join(arguments)))
        process = subprocess.Popen(
            ["docker", "compose", *arguments],
            cwd=repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        output = []
        for line in process.stdout:
            output.append(line)
            self.events.put(("log", line.rstrip()))
        code = process.wait()
        if code:
            raise RuntimeError("Docker/backend command failed. See run log above.")
        return "".join(output)

    def work(self, selection, commit):
        """Delegate parsing/writes to the backend and copy its reports to the Mac."""
        repo, archive, output, provenance, *_ = selection
        uploader = selection[-1]
        run = "bb_ingestion_" + uuid4().hex
        remote_zip = "/tmp/" + run + ".zip"
        remote_reports = "/tmp/" + run + "_reports"
        local_reports = Path(output) / run
        copied = False
        try:
            if shutil.which("docker") is None:
                raise RuntimeError(
                    "Docker command not found. Install Docker Desktop and reopen the terminal."
                )
            running = self.command(repo, ["ps", "--status", "running", "--services"])
            if not {"backend", "postgres"}.issubset(set(running.splitlines())):
                raise RuntimeError(
                    "Start Docker Desktop and run docker compose up -d in the repository first."
                )
            if commit:
                # Check applied migration ancestry, allowing later revisions.
                migration_check = (
                    "from alembic.config import Config; "
                    "from alembic.script import ScriptDirectory; "
                    "from alembic.runtime.migration import MigrationContext; "
                    "from app.database.session import engine; "
                    "scripts = ScriptDirectory.from_config(Config('alembic.ini'))\n"
                    "with engine.connect() as connection:\n"
                    "    heads = MigrationContext.configure(connection).get_current_heads()\n"
                    "applied = any("
                    "revision.revision == '0010_bulk_ingestion' "
                    "for head in heads "
                    "for revision in scripts.iterate_revisions(head, 'base'))\n"
                    "print('IMPORTER_MIGRATION_APPLIED' if applied else 'MIGRATION_REQUIRED')"
                )
                current = self.command(
                    repo, ["exec", "-T", "backend", "python", "-c", migration_check]
                )
                if "IMPORTER_MIGRATION_APPLIED" not in current:
                    raise RuntimeError(
                        "Apply the importer migration first: "
                        "docker compose exec backend alembic upgrade head"
                    )
            self.command(repo, ["cp", archive, "backend:" + remote_zip])
            copied = True
            args = [
                "exec",
                "-T",
                "backend",
                "python",
                "-m",
                "app.ingestion",
                remote_zip,
                "--report-dir",
                remote_reports,
                "--provenance",
                provenance,
                "--uploaded-by",
                uploader,
            ]
            if commit:
                args.append("--commit")
            command_error = None
            try:
                self.command(repo, args)
            except RuntimeError as exc:
                command_error = exc
            Path(output).mkdir(parents=True, exist_ok=True)
            self.command(repo, ["cp", "backend:" + remote_reports, str(local_reports)])
            report = json.loads((local_reports / "report.json").read_text(encoding="utf-8"))
            self.events.put(("report", str(local_reports)))
            self.events.put(("log", (local_reports / "summary.txt").read_text(encoding="utf-8")))
            if command_error or report.get("errors"):
                raise RuntimeError(
                    "Backend run failed. Review the copied report and log."
                )
            if commit:
                status = (
                    "This ZIP was already imported. No new writes."
                    if report.get("already_imported")
                    else "Import completed. Records are saved in the local database."
                )
            else:
                self.events.put(("validated", selection))
                status = "Validation passed. Review the report, then click Import to save records."
            self.events.put(("done", status))
        except Exception as exc:
            self.events.put(("error", str(exc)))
        finally:
            if copied:
                try:
                    # Remove this run's temporary ZIP only. Retain remote reports for
                    # recovery if the host-copy step failed after a successful commit.
                    self.command(
                        repo,
                        [
                            "exec",
                            "-T",
                            "backend",
                            "python",
                            "-c",
                            "from pathlib import Path; Path("
                            + repr(remote_zip)
                            + ").unlink(missing_ok=True)",
                        ],
                    )
                except Exception:
                    pass

    def poll(self):
        """Keep all Tk widget changes on the main thread."""
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.log.configure(state="normal")
                    self.log.insert("end", value + "\n")
                    self.log.see("end")
                    self.log.configure(state="disabled")
                elif kind == "report":
                    self.last_report = value
                elif kind == "validated":
                    self.validated = value
                elif kind in ("done", "error"):
                    self.busy = False
                    self.progress.stop()
                    for widget in self.controls:
                        widget.configure(
                            state="readonly" if isinstance(widget, ttk.Combobox) else "normal"
                        )
                    self.validate_button.configure(state="normal")
                    self.import_button.configure(state="normal" if self.validated else "disabled")
                    self.status.set(value)
                    if kind == "error":
                        messagebox.showerror("Run did not complete", value)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def open_report(self):
        if not self.last_report:
            messagebox.showinfo(
                "Reports", "Run validation first. Reports are saved to the selected folder."
            )
            return
        report = Path(self.last_report) / "summary.txt"
        try:
            summary = report.read_text(encoding="utf-8")
            window = tk.Toplevel(self.root)
            window.title("Latest report — " + str(report.parent))
            window.geometry("780x620")
            text = tk.Text(window, wrap="word", padx=12, pady=12)
            text.pack(fill="both", expand=True)
            text.insert("end", summary + "\nReport folder:\n" + str(report.parent))
            text.configure(state="disabled")
        except OSError as exc:
            messagebox.showerror("Report unavailable", str(exc))

    def close(self):
        if self.busy:
            messagebox.showinfo(
                "Run in progress",
                "Wait for the current operation to finish before closing. "
                "Closing the console is not a database rollback.",
            )
            return
        self.root.destroy()


if __name__ == "__main__":
    Console(tk.Tk()).root.mainloop()
