# ruff: noqa: E501
# UI explanatory strings retain natural line widths.
"""Select fixed labeling datasets from the database and open the unified editor."""

import json
import random
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .adapter import EditorStore
from .editor import App
from .service import HISTORY


class Manager:
    def __init__(self, root, service):
        self.root, self.service = root, service
        self.preview_rows, self.preview_filters = [], None
        self.editors = []
        root.title("BrandBridge — Annotation Facility")
        root.geometry("1250x830")
        root.protocol("WM_DELETE_WINDOW", self.close)
        top = ttk.Frame(root, padding=12)
        top.pack(fill="x")
        ttk.Label(top, text="Reviewer / task creator:").pack(side="left")
        self.reviewer = tk.StringVar()
        ttk.Entry(top, textvariable=self.reviewer, width=28).pack(side="left", padx=8)
        ttk.Label(
            top, text="Use a consistent unique name; decisions are separate per reviewer."
        ).pack(side="left")
        tabs = ttk.Notebook(root)
        tabs.pack(fill="both", expand=True, padx=12, pady=8)
        choose = ttk.Frame(tabs, padding=10)
        tasks = ttk.Frame(tabs, padding=10)
        tabs.add(choose, text="Choose data / create task")
        tabs.add(tasks, text="Existing tasks / annotate")
        controls = ttk.Frame(choose)
        controls.pack(fill="x")
        self.fields = {}
        definitions = [
            ("task_type", "Task type", "caption classification", None),
            ("creator", "Creator / handle", "", None),
            ("platform", "Platform", "", ["", "INSTAGRAM", "YOUTUBE", "BLUESKY", "MANUAL"]),
            (
                "media_type",
                "Format",
                "",
                ["", "POST", "REEL", "CAROUSEL", "STORY", "SHORT", "VIDEO", "OTHER"],
            ),
            ("caption_contains", "Caption contains", "", None),
            (
                "provenance",
                "Provenance",
                "",
                [
                    "",
                    "PUBLIC_OBSERVABLE",
                    "AUTHORIZED_API",
                    "SYNTHETIC",
                    "CREATOR_PROVIDED",
                    "AI_DERIVED",
                ],
            ),
            ("country", "Creator country", "", None),
            ("city", "Creator city", "", None),
            ("date_from", "Published from YYYY-MM-DD", "", None),
            ("date_to", "Published through YYYY-MM-DD", "", None),
            (
                "history",
                "Previous selection (same task type)",
                "Not previously selected",
                list(HISTORY),
            ),
            ("limit", "Preview limit (max 10000)", "500", None),
        ]
        for index, (key, label, default, values) in enumerate(definitions):
            row, col = divmod(index, 3)
            frame = ttk.Frame(controls, padding=5)
            frame.grid(row=row, column=col, sticky="ew")
            ttk.Label(frame, text=label).pack(anchor="w")
            var = tk.StringVar(value=default)
            self.fields[key] = var
            if key == "task_type":
                self.task_type_box = ttk.Combobox(
                    frame, textvariable=var, values=["caption classification"], width=33
                )
                self.task_type_box.pack(fill="x")
            elif values is not None:
                ttk.Combobox(
                    frame, textvariable=var, values=values, state="readonly", width=33
                ).pack(fill="x")
            else:
                ttk.Entry(frame, textvariable=var, width=35).pack(fill="x")
        for col in range(3):
            controls.columnconfigure(col, weight=1)
        self.nonempty = tk.BooleanVar(value=True)
        actions = ttk.Frame(choose, padding=(0, 8))
        actions.pack(fill="x")
        ttk.Checkbutton(actions, text="Nonempty captions only", variable=self.nonempty).pack(
            side="left"
        )
        ttk.Button(actions, text="Preview matching posts", command=self.preview).pack(
            side="left", padx=8
        )
        ttk.Button(
            actions,
            text="Select all displayed",
            command=lambda: self.tree.selection_set(self.tree.get_children()),
        ).pack(side="left")
        ttk.Button(actions, text="Show selected post history", command=self.show_history).pack(
            side="left", padx=8
        )
        self.tree = self.make_tree(
            choose,
            ("creator", "format", "used", "completed", "caption"),
            ("Creator", "Format", "Earlier tasks", "Saved decisions", "Caption preview"),
        )
        self.tree.bind("<<TreeviewSelect>>", lambda event: self.selection_count())
        self.counts = ttk.Label(
            choose, text="Preview data, then select rows. Use Cmd/Ctrl-click for multiple posts."
        )
        self.counts.pack(fill="x", pady=7)
        bottom = ttk.Frame(choose)
        bottom.pack(fill="x")
        ttk.Label(bottom, text="Task name:").pack(side="left")
        self.task_name = tk.StringVar()
        ttk.Entry(bottom, textvariable=self.task_name, width=32).pack(side="left", padx=6)
        ttk.Label(bottom, text="Optional sample size:").pack(side="left")
        self.sample = tk.StringVar()
        ttk.Entry(bottom, textvariable=self.sample, width=6).pack(side="left", padx=5)
        self.seed = tk.StringVar(value="42")
        ttk.Label(bottom, text="Seed:").pack(side="left")
        ttk.Entry(bottom, textvariable=self.seed, width=6).pack(side="left")
        ttk.Button(bottom, text="Sample displayed posts", command=self.sample_rows).pack(
            side="left", padx=6
        )
        ttk.Button(bottom, text="Create fixed task", command=self.create).pack(side="right")
        self.task_tree = self.make_tree(
            tasks,
            ("name", "type", "creator", "count", "policy"),
            ("Task name", "Task type", "Created by", "Posts", "Policy version"),
        )
        row = ttk.Frame(tasks, padding=(0, 10))
        row.pack(fill="x")
        ttk.Button(row, text="Refresh tasks", command=self.refresh_tasks).pack(side="left")
        ttk.Button(row, text="Export task for AI", command=self.export_task).pack(
            side="left", padx=5
        )
        ttk.Button(row, text="Import AI suggestions", command=self.import_ai).pack(side="left")
        ttk.Button(row, text="Export decisions / history", command=self.export_reviews).pack(
            side="left", padx=5
        )
        self.assisted = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row, text="Prefill unseen posts from AI suggestions", variable=self.assisted
        ).pack(side="left")
        ttk.Button(tasks, text="Open selected task for annotation", command=self.open_task).pack(
            anchor="e"
        )
        ttk.Button(tasks, text="Bulk review AI suggestions", command=self.open_bulk_review).pack(
            anchor="e", pady=4
        )
        ttk.Button(tasks, text="Create revised-policy copy", command=self.copy_policy_task).pack(
            anchor="e", pady=4
        )
        ttk.Label(
            tasks,
            text="New tasks use policy 2.0. Older tasks keep policy 1.0. "
            "Create a revised-policy copy to label the same captions under the new policy.",
            wraplength=1000,
        ).pack(anchor="w", pady=4)
        ttk.Label(
            tasks,
            text="Manual mode opens blank fields. Viewing or using a suggestion records AI assistance.\nOpening posts does not confirm them. Confirm & next explicitly saves a completed decision.",
        ).pack(anchor="w", pady=8)
        self.refresh_tasks()

    def make_tree(self, parent, columns, headings):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        for col, title in zip(columns, headings, strict=True):
            tree.heading(col, text=title)
            tree.column(col, width=180 if col != "caption" else 360)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        return tree

    def error(self, action):
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        try:
            return action()
        except Exception as exc:
            messagebox.showerror("Cannot complete action", str(exc))
            return None
        finally:
            self.root.configure(cursor="")

    def current_filters(self):
        return {
            key: value.get().strip() for key, value in self.fields.items() if key != "limit"
        } | {"nonempty": self.nonempty.get()}

    def preview(self):
        def run():
            filters = self.current_filters()
            report = self.service.preview(filters, int(self.fields["limit"].get()))
            self.preview_rows, self.preview_filters = report["posts"], filters
            self.total_matches = report["total"]
            self.tree.delete(*self.tree.get_children())
            for post in self.preview_rows:
                completed = sum(
                    r["status"] == "Saved" for h in post["history"] for r in h["reviews"]
                )
                self.tree.insert(
                    "",
                    "end",
                    iid=post["post_id"],
                    values=(
                        post["handle"],
                        post["format"],
                        len(post["history"]),
                        completed,
                        post["caption"][:150].replace("\n", " "),
                    ),
                )
            self.selection_count()

        self.error(run)

    def selection_count(self):
        selected = set(self.tree.selection())
        reused = sum(bool(p["history"]) for p in self.preview_rows if p["post_id"] in selected)
        self.counts.configure(
            text=f"Matching: {getattr(self, 'total_matches', 0)} • Displayed: {len(self.preview_rows)} • Selected: {len(selected)} ({len(selected) - reused} new, {reused} previously selected)"
        )

    def show_history(self):
        ids = set(self.tree.selection())
        if not ids:
            return
        rows = [p for p in self.preview_rows if p["post_id"] in ids]
        window = tk.Toplevel(self.root)
        window.title("Previous selections and review status")
        text = tk.Text(window, wrap="word", width=100, height=30)
        text.pack(fill="both", expand=True)
        text.insert(
            "1.0",
            json.dumps(
                [{"post_id": p["post_id"], "history": p["history"]} for p in rows],
                indent=2,
                ensure_ascii=False,
            ),
        )
        text.configure(state="disabled")

    def sample_rows(self):
        def run():
            count = int(self.sample.get())
            if not 1 <= count <= len(self.preview_rows):
                raise ValueError("Sample size must fit the displayed preview")
            chosen = random.Random(int(self.seed.get())).sample(
                [p["post_id"] for p in self.preview_rows], count
            )
            self.tree.selection_set(chosen)

        self.error(run)

    def create(self):
        def run():
            if self.preview_filters is None or self.current_filters() != self.preview_filters:
                raise ValueError("Filters changed; preview again before creating the task")
            chosen = set(self.tree.selection())
            selected = [p for p in self.preview_rows if p["post_id"] in chosen]
            filters = dict(
                self.preview_filters, selection_seed=self.seed.get(), sample_size=self.sample.get()
            )
            identifier = self.service.create_task(
                self.task_name.get(), self.reviewer.get(), filters, selected
            )
            self.refresh_tasks()
            messagebox.showinfo(
                "Task created", f"Fixed {len(selected)} post snapshots. Task ID: {identifier}"
            )
            self.preview()

        self.error(run)

    def refresh_tasks(self):
        self.task_tree.delete(*self.task_tree.get_children())
        tasks = self.service.tasks()
        self.task_type_box.configure(
            values=sorted({"caption classification", *[t["task_type"] for t in tasks]})
        )
        for task in tasks:
            self.task_tree.insert(
                "",
                "end",
                iid=task["id"],
                values=(
                    task["name"],
                    task["task_type"],
                    task["created_by"],
                    task["selected"],
                    task["policy_version"],
                ),
            )

    def selected_task(self):
        selected = self.task_tree.selection()
        if len(selected) != 1:
            raise ValueError("Select exactly one existing task")
        return selected[0]

    def write_export(self, document, filename):
        destination = filedialog.asksaveasfilename(
            defaultextension=".json", initialfile=filename, filetypes=[("JSON", "*.json")]
        )
        if destination:
            Path(destination).write_text(
                json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            messagebox.showinfo("Export complete", destination)

    def export_task(self):
        self.error(
            lambda: self.write_export(
                self.service.task_export(self.selected_task()), "annotation_task.json"
            )
        )

    def export_reviews(self):
        self.error(
            lambda: self.write_export(
                self.service.export_reviews(self.selected_task()), "task_decisions.json"
            )
        )

    def import_ai(self):
        def run():
            task_id = self.selected_task()
            path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
            if path:
                report = self.service.import_suggestions(
                    task_id, json.loads(Path(path).read_text(encoding="utf-8")), self.reviewer.get()
                )
                messagebox.showinfo(
                    "Suggestions imported",
                    str(report)
                    + "\nSuggestions are not confirmed decisions. Close/reopen an editor to load the latest suggestions.",
                )

        self.error(run)

    def open_task(self):
        def run():
            from .service import person

            reviewer, _ = person(self.reviewer.get())
            store = EditorStore(self.service, self.selected_task(), reviewer)
            window = tk.Toplevel(self.root)
            try:
                editor = App(window, store, auto_suggestions=self.assisted.get())
            except Exception:
                window.destroy()
                raise
            self.editors.append(editor)

        self.error(run)

    def open_bulk_review(self):
        def run():
            from .bulk_review import BulkReview
            from .service import person

            reviewer, _ = person(self.reviewer.get())
            store = EditorStore(self.service, self.selected_task(), reviewer)
            window = tk.Toplevel(self.root)
            try:
                editor = BulkReview(window, store)
            except Exception:
                window.destroy()
                raise
            self.editors.append(editor)

        self.error(run)

    def copy_policy_task(self):
        def run():
            task_id = self.selected_task()
            name = simpledialog.askstring(
                "Revised policy round", "Name for the new policy 2.0 task:", parent=self.root
            )
            if name is None:
                return
            new_id = self.service.revised_policy_copy(task_id, name, self.reviewer.get())
            self.refresh_tasks()
            self.task_tree.selection_set(new_id)
            self.task_tree.see(new_id)
            messagebox.showinfo(
                "New policy task created",
                "Same frozen captions, new policy 2.0. "
                "Previous reviews remain in the original task. "
                "Export this new task for AI; its task ID is different.",
            )

        self.error(run)

    def close(self):
        for editor in self.editors:
            if editor.root.winfo_exists() and not editor.guard():
                return
        self.root.destroy()
