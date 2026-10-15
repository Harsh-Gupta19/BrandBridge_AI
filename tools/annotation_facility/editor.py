# ruff: noqa: E501
# UI explanatory strings retain natural line widths.
"""Run: python3 app.py. No pip packages required."""

import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .labels import (
    ASSESS,
    BRAND_EVALUATIONS,
    DIMENSIONS,
    LANGUAGES,
    NO_BRAND_OR_DISCLOSURE,
    NO_COMMERCIAL,
    PURPOSES,
    RELATIONSHIPS,
    UNKNOWN,
)
from .subjects import SUBJECT_CATALOG, add_subject

ROOT = Path(__file__).resolve().parent


class App:
    """Shared editor: blank manual entries or optional AI prefill; saving is explicit."""

    def __init__(self, root, store, auto_suggestions=False):
        """Build the shared editor and display its adapter-selected workspace/write target."""
        self.root = root
        self.loading = True
        self.dirty = False
        self.current = None
        self.store = store
        self.schema = store.schema
        self.subject_catalog = self.schema.get("subject_suggestions", SUBJECT_CATALOG)
        self.policy_v2 = self.schema["version"] == "2.0"
        self.brand_mentions = []
        self.auto_suggestions = auto_suggestions
        self.editor_origin = "human independent"
        self.editor_suggestion_id = None
        self.rows = self.store.posts()
        self.filtered = []
        self.evidence = {}
        self.vars = {}
        root.title("BrandBridge • Caption Annotation Task")
        root.geometry("1320x900")
        root.minsize(1050, 700)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", padding=5)
        style.configure("Heading.TLabel", font=("Helvetica", 13, "bold"))
        top = ttk.Frame(root, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="BrandBridge — Review & Confirm", style="Heading.TLabel").pack(
            side="left"
        )
        ttk.Label(top, text="Reviewer:").pack(side="left", padx=(20, 5))
        self.reviewer = tk.StringVar(value=self.store.setting("reviewer", "Mohit"))
        ttk.Entry(top, textvariable=self.reviewer, width=18, state="readonly").pack(side="left")
        ttk.Button(top, text="Export & backup", command=self.export).pack(side="right")
        ttk.Button(top, text="Labelling guide", command=self.guide).pack(side="right", padx=5)
        ttk.Label(top, text="Policy " + self.schema["version"]).pack(side="right", padx=8)
        ttk.Label(root, text=getattr(store, "workspace_label", "Existing annotation facility · configured storage target"),
                  foreground="#8a3200").pack(fill="x", padx=10)
        filters = ttk.Frame(root, padding=(10, 0, 10, 8))
        filters.pack(fill="x")
        self.creator = tk.StringVar(value="All creators")
        self.statusfilter = tk.StringVar(value="All statuses")
        ttk.Label(filters, text="Creator:").pack(side="left")
        cb = ttk.Combobox(
            filters,
            textvariable=self.creator,
            values=["All creators"] + sorted({p["handle"] for p in self.rows}),
            state="readonly",
            width=24,
        )
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", self.filter_event)
        cb = ttk.Combobox(
            filters,
            textvariable=self.statusfilter,
            values=[
                "All statuses",
                "Not reviewed",
                "Awaiting confirmation",
                "Unresolved suggestions",
                "Saved",
                "Differs from AI",
                "Needs another look",
                "Skipped",
                "Draft",
            ],
            state="readonly",
            width=23,
        )
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", self.filter_event)
        self.progress = ttk.Label(filters)
        self.progress.pack(side="right")
        pane = ttk.Panedwindow(root, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=10)
        left = ttk.Frame(pane)
        right = ttk.Frame(pane)
        pane.add(left, weight=1)
        pane.add(right, weight=1)
        self.title = ttk.Label(left, text="", style="Heading.TLabel", wraplength=500)
        self.title.pack(fill="x", pady=5)
        self.meta = ttk.Label(left, wraplength=510)
        self.meta.pack(fill="x", pady=5)
        self.sourcebanner = ttk.Label(left, wraplength=560, foreground="#875400")
        self.sourcebanner.pack(fill="x", pady=5)
        suggestions = ttk.Frame(left)
        suggestions.pack(fill="x", pady=4)
        ttk.Button(suggestions, text="View AI suggestion", command=self.view_suggestion).pack(
            side="left"
        )
        ttk.Button(suggestions, text="Use AI suggestion", command=self.use_suggestion).pack(
            side="left", padx=4
        )
        ttk.Button(suggestions, text="Restore saved review", command=self.restore_review).pack(
            side="left"
        )
        ttk.Label(left, text="Original collected caption — select words to attach evidence").pack(
            anchor="w"
        )
        capframe = ttk.Frame(left)
        capframe.pack(fill="both", expand=True, pady=5)
        self.caption = tk.Text(
            capframe,
            wrap="word",
            font=("Helvetica", 12),
            height=15,
            exportselection=False,
            padx=10,
            pady=10,
        )
        scroll = ttk.Scrollbar(capframe, command=self.caption.yview)
        self.caption.configure(yscrollcommand=scroll.set)
        self.caption.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.caption.bind(
            "<Key>",
            lambda e: (
                None
                if (
                    e.state & 4
                    or e.state & 8
                    or e.keysym in ("Left", "Right", "Up", "Down", "Home", "End", "Next", "Prior")
                )
                else "break"
            ),
        )
        self.caption.bind("<<Paste>>", lambda e: "break")
        self.caption.bind("<<Cut>>", lambda e: "break")
        self.caption.bind("<<Undo>>", lambda e: "break")
        self.caption.bind("<<Redo>>", lambda e: "break")
        ttk.Button(left, text="Open original post", command=self.open_post).pack(anchor="w", pady=4)
        ttk.Label(left, text="Evidence target:").pack(anchor="w")
        self.target = tk.StringVar()
        self.targetcombo = ttk.Combobox(left, textvariable=self.target, state="readonly")
        self.targetcombo.pack(fill="x", pady=4)
        evbuttons = ttk.Frame(left)
        evbuttons.pack(fill="x")
        ttk.Button(evbuttons, text="Attach selected caption text", command=self.attach).pack(
            side="left"
        )
        ttk.Button(evbuttons, text="Remove selected evidence", command=self.remove_evidence).pack(
            side="left", padx=4
        )
        self.evlist = tk.Listbox(left, height=5, exportselection=False)
        self.evlist.pack(fill="x", pady=6)
        self.evlist.bind("<<ListboxSelect>>", self.highlight_evidence)
        # Scrollable annotation panel.
        canvas = tk.Canvas(right, highlightthickness=0)
        sb = ttk.Scrollbar(right, command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        form = ttk.Frame(canvas, padding=8)
        window = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))

        def wheel(e):
            canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

        form.bind("<Enter>", lambda e: root.bind_all("<MouseWheel>", wheel))
        form.bind("<Leave>", lambda e: root.unbind_all("<MouseWheel>"))
        ttk.Label(form, text="1. Caption assessability", style="Heading.TLabel").pack(anchor="w")
        self.assess = tk.StringVar()
        cb = ttk.Combobox(form, textvariable=self.assess, values=ASSESS, state="readonly")
        cb.pack(fill="x", pady=5)
        cb.bind("<<ComboboxSelected>>", lambda e: self.changed())
        self.group(form, "2. Broad topics", "Topic", self.schema["topics"])
        ttk.Label(form, text="3. Specific subjects", style="Heading.TLabel").pack(
            anchor="w", pady=(9, 2)
        )
        ttk.Label(
            form, text="Separate tags with semicolons: foundation; concealer", wraplength=460
        ).pack(anchor="w")
        self.subjects = tk.StringVar()
        self.subjectentry = ttk.Entry(form, textvariable=self.subjects)
        self.subjectentry.pack(fill="x", pady=4)
        self.subjectunknown = tk.BooleanVar()
        ttk.Checkbutton(
            form, text=UNKNOWN, variable=self.subjectunknown, command=self.subject_unknown
        ).pack(anchor="w")
        self.subjects.trace_add("write", lambda *args: self.changed())
        self.subject_picker = ttk.Frame(form)
        self.subject_picker.pack(fill="x", pady=4)
        self.picker_topics = None
        self.picker_choices = {}
        ttk.Label(
            form,
            text="Topic dropdowns suggest subjects. Use the text field above "
            "to add any missing subjects, separated by semicolons.",
            wraplength=460,
        ).pack(anchor="w", pady=3)
        self.group(form, "4. Content purposes", "Purpose", PURPOSES)
        self.group(
            form,
            "5. Brand mention & commercial disclosure"
            if self.policy_v2
            else "5. Explicit commercial disclosure",
            "Disclosure",
            self.schema["disclosures"],
        )
        if self.policy_v2:
            ttk.Label(
                form,
                text="Brand evaluations below set the brand labels above. "
                "Select each brand's exact caption name/handle and attach evidence.",
                wraplength=460,
            ).pack(anchor="w", pady=5)
            self.brand_name = tk.StringVar()
            ttk.Label(form, text="Brand name / handle (as written in caption)").pack(anchor="w")
            ttk.Entry(form, textvariable=self.brand_name).pack(fill="x", pady=3)
            self.brand_eval = tk.StringVar(value=BRAND_EVALUATIONS[0])
            ttk.Combobox(
                form, textvariable=self.brand_eval, values=BRAND_EVALUATIONS, state="readonly"
            ).pack(fill="x", pady=3)
            row = ttk.Frame(form)
            row.pack(fill="x")
            ttk.Button(row, text="Add / update brand", command=self.add_brand).pack(side="left")
            ttk.Button(row, text="Remove selected brand", command=self.remove_brand).pack(
                side="left", padx=4
            )
            self.brand_list = tk.Listbox(form, height=4, exportselection=False)
            self.brand_list.pack(fill="x", pady=4)
            self.brand_list.bind("<<ListboxSelect>>", self.select_brand)
        self.group(form, "6. Text languages", "Language", LANGUAGES)
        ttk.Label(
            form, text="8. Review note (optional; explain Other)", style="Heading.TLabel"
        ).pack(anchor="w", pady=(10, 3))
        self.notes = tk.Text(form, height=4, wrap="word", font=("Helvetica", 11))
        self.notes.pack(fill="x")
        self.notes.bind("<<Modified>>", self.note_changed)
        ttk.Label(form, text="Decision status").pack(anchor="w", pady=(8, 2))
        self.reviewstatus = tk.StringVar(value="Saved")
        cb = ttk.Combobox(
            form,
            textvariable=self.reviewstatus,
            values=["Saved", "Needs another look", "Draft"],
            state="readonly",
        )
        cb.pack(fill="x")
        cb.bind("<<ComboboxSelected>>", lambda e: self.changed())
        ttk.Button(form, text="Clear labels and evidence", command=self.clear_labels).pack(
            anchor="w", pady=10
        )
        bottom = ttk.Frame(root, padding=10)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="← Previous", command=lambda: self.navigate(-1)).pack(side="left")
        ttk.Button(bottom, text="Next →", command=lambda: self.navigate(1)).pack(
            side="left", padx=5
        )
        ttk.Button(bottom, text="Skip post", command=self.skip).pack(side="left", padx=5)
        ttk.Button(bottom, text="Save chosen status", command=self.save).pack(side="right")
        ttk.Button(
            bottom, text="Confirm & next →", command=lambda: self.save(advance=True, status="Saved")
        ).pack(side="right", padx=5)
        self.notice = ttk.Label(root, text="", padding=(10, 0, 10, 8))
        self.notice.pack(fill="x")
        self.loading = False
        self.filter_rows(self.store.setting("last_post"))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-s>", lambda e: self.save())
        root.bind("<Command-s>", lambda e: self.save())

    def group(self, form, title, dim, labels, unknown=True):
        ttk.Label(form, text=title, style="Heading.TLabel").pack(anchor="w", pady=(10, 3))
        frame = ttk.Frame(form)
        frame.pack(fill="x")
        self.vars[dim] = {}
        for i, label in enumerate(labels + ([UNKNOWN] if unknown else [])):
            var = tk.BooleanVar()
            self.vars[dim][label] = var
            button = ttk.Checkbutton(
                frame,
                text=label,
                variable=var,
                command=lambda d=dim, label_item=label: self.toggle(d, label_item),
            )
            button.grid(
                row=i if dim == "Disclosure" else i // 2,
                column=0 if dim == "Disclosure" else i % 2,
                sticky="w",
                padx=(0, 8),
                pady=2,
            )
            if self.policy_v2 and dim == "Disclosure" and label in BRAND_EVALUATIONS:
                button.configure(state="disabled")

    def toggle(self, dim, label):
        vs = self.vars[dim]
        if dim == "Disclosure" and self.policy_v2:
            if vs[label].get():
                if label in (UNKNOWN, NO_BRAND_OR_DISCLOSURE):
                    for other, var in vs.items():
                        if other != label:
                            var.set(False)
                    self.brand_mentions = []
                    self.refresh_brands()
                else:
                    vs[UNKNOWN].set(False)
                    vs[NO_BRAND_OR_DISCLOSURE].set(False)
                    if label in (NO_COMMERCIAL, "Unclear"):
                        for other in RELATIONSHIPS + [NO_COMMERCIAL, "Unclear"]:
                            if other != label:
                                vs[other].set(False)
                    elif label in RELATIONSHIPS:
                        vs[NO_COMMERCIAL].set(False)
                        vs["Unclear"].set(False)
            self.changed()
            return
        exclusive = (
            [UNKNOWN]
            if dim != "Disclosure"
            else [UNKNOWN, "No explicit disclosure observed", "Unclear"]
        )
        if vs[label].get():
            for label_item, v in vs.items():
                if label_item != label and (label in exclusive or label_item in exclusive):
                    v.set(False)
        self.changed()

    def brand_key(self, record):
        return "Brand|" + record["brand"] + "|" + record["evaluation"]

    def refresh_brands(self):
        self.brand_list.delete(0, "end")
        for record in self.brand_mentions:
            self.brand_list.insert("end", record["brand"] + " — " + record["evaluation"])

    def sync_brand_labels(self):
        for label in BRAND_EVALUATIONS:
            self.vars["Disclosure"][label].set(
                any(b["evaluation"] == label for b in self.brand_mentions)
            )
        if self.brand_mentions:
            self.vars["Disclosure"][UNKNOWN].set(False)
            self.vars["Disclosure"][NO_BRAND_OR_DISCLOSURE].set(False)
        self.refresh_brands()

    def add_brand(self):
        name, evaluation = self.brand_name.get().strip(), self.brand_eval.get()
        if not name or "|" in name or name.casefold() not in self.current["caption"].casefold():
            messagebox.showerror(
                "Brand name", "Enter the brand name/handle exactly as written in the caption."
            )
            return
        existing = next(
            (b for b in self.brand_mentions if b["brand"].casefold() == name.casefold()), None
        )
        record = dict(brand=name, evaluation=evaluation)
        if existing:
            previous = self.evidence.pop(self.brand_key(existing), [])
            if existing["evaluation"] == evaluation:
                self.evidence[self.brand_key(record)] = previous
            self.brand_mentions[self.brand_mentions.index(existing)] = record
        else:
            self.brand_mentions.append(record)
        self.sync_brand_labels()
        self.changed()
        self.target.set(self.brand_key(record))
        self.notice.configure(
            text="Brand added. Highlight caption evidence and attach it to this brand."
        )

    def select_brand(self, event=None):
        selected = self.brand_list.curselection()
        if selected:
            record = self.brand_mentions[selected[0]]
            self.brand_name.set(record["brand"])
            self.brand_eval.set(record["evaluation"])
            self.target.set(self.brand_key(record))

    def remove_brand(self):
        selected = self.brand_list.curselection()
        if selected:
            record = self.brand_mentions.pop(selected[0])
            self.evidence.pop(self.brand_key(record), None)
            self.sync_brand_labels()
            self.changed()

    def subject_unknown(self):
        if self.subjectunknown.get():
            self.subjects.set("")
        self.subjectentry.configure(state="disabled" if self.subjectunknown.get() else "normal")
        self.changed()

    def note_changed(self, e=None):
        if self.notes.edit_modified():
            self.changed()
            self.notes.edit_modified(False)

    def labels(self):
        labels = {
            d: [label_item for label_item, v in vs.items() if v.get()]
            for d, vs in self.vars.items()
        }
        labels["Subject"] = (
            [UNKNOWN]
            if self.subjectunknown.get()
            else list(dict.fromkeys(x.strip() for x in self.subjects.get().split(";") if x.strip()))
        )
        return labels

    def changed(self):
        if self.loading:
            return
        self.dirty = True
        self.refresh_subject_pickers()
        self.notice.configure(text="Unsaved changes — use Save or Save & next.")
        self.update_targets()

    def refresh_subject_pickers(self):
        topics = tuple(
            label
            for label, variable in self.vars["Topic"].items()
            if variable.get() and label != UNKNOWN
        )
        if topics == self.picker_topics:
            return
        self.picker_topics = topics
        previous = {topic: variable.get() for topic, variable in self.picker_choices.items()}
        for child in self.subject_picker.winfo_children():
            child.destroy()
        self.picker_choices = {}
        for topic in topics:
            ttk.Label(self.subject_picker, text=topic).pack(anchor="w", pady=(4, 1))
            choices = getattr(self, "subject_catalog", SUBJECT_CATALOG).get(topic, [])
            if not choices:
                ttk.Label(
                    self.subject_picker, text="Enter a specific subject in the text field."
                ).pack(anchor="w")
                continue
            frame = ttk.Frame(self.subject_picker)
            frame.pack(fill="x")
            variable = tk.StringVar(value=previous.get(topic, choices[0]))
            self.picker_choices[topic] = variable
            ttk.Combobox(frame, textvariable=variable, values=choices, state="readonly").pack(
                side="left", fill="x", expand=True
            )
            ttk.Button(
                frame, text="Add subject", command=lambda v=variable: self.choose_subject(v.get())
            ).pack(side="right", padx=3)

    def choose_subject(self, subject):
        self.subjectunknown.set(False)
        self.subjectentry.configure(state="normal")
        self.subjects.set(add_subject(self.subjects.get(), subject))
        self.changed()

    def update_targets(self):
        targets = [
            d + "|" + label_item
            for d, ls in self.labels().items()
            for label_item in ls
            if d != "Language"
            and label_item
            not in [
                UNKNOWN,
                "No explicit disclosure observed",
                "Unclear",
                NO_COMMERCIAL,
                NO_BRAND_OR_DISCLOSURE,
            ]
            and not (self.policy_v2 and d == "Disclosure" and label_item in BRAND_EVALUATIONS)
        ]
        if self.policy_v2:
            targets.extend(self.brand_key(record) for record in self.brand_mentions)
        self.targetcombo.configure(values=targets)
        if self.target.get() not in targets:
            self.target.set(targets[0] if targets else "")
        self.refresh_evidence()

    def refresh_evidence(self):
        self.evlist.delete(0, "end")
        self.evindex = []
        selected = {d + "|" + label_item for d, ls in self.labels().items() for label_item in ls}
        if self.policy_v2:
            selected.update(self.brand_key(record) for record in self.brand_mentions)
        for key, entries in self.evidence.items():
            if key not in selected:
                continue
            for i, e in enumerate(entries):
                self.evlist.insert("end", key + " → " + e["excerpt"].replace("\n", " ")[:110])
                self.evindex.append((key, i))

    def attach(self):
        key = self.target.get()
        if not key:
            messagebox.showinfo("Choose a label", "Select a label on the right first.")
            return
        try:
            a = self.caption.index("sel.first")
            b = self.caption.index("sel.last")
        except tk.TclError:
            messagebox.showinfo(
                "Select evidence", "Highlight words in the caption, then attach them."
            )
            return
        # Use Python string offsets, including non-BMP emoji, rather than Tcl character counts.
        text = self.current["caption"]
        start = self.offset(a, text)
        end = self.offset(b, text)
        entry = dict(excerpt=text[start:end], start=start, end=end)
        if not entry["excerpt"].strip():
            return
        entries = self.evidence.setdefault(key, [])
        if entry not in entries:
            entries.append(entry)
        self.changed()

    def offset(self, index, text):
        # Tcl may count emoji as two characters. Prefix text converted to Python gives real offsets.
        return len(self.caption.get("1.0", index))

    def remove_evidence(self):
        selected = self.evlist.curselection()
        if selected:
            key, i = self.evindex[selected[0]]
            self.evidence[key].pop(i)
            self.changed()

    def clear_labels(self):
        self.loading = True
        for vs in self.vars.values():
            for v in vs.values():
                v.set(False)
        self.subjectunknown.set(False)
        self.subjectentry.configure(state="normal")
        self.subjects.set("")
        self.evidence = {}
        if self.policy_v2:
            self.brand_mentions = []
            self.brand_name.set("")
            self.refresh_brands()
        self.loading = False
        self.changed()

    def collect(self, status=None):
        labels = self.labels()
        keys = {d + "|" + label_item for d, ls in labels.items() for label_item in ls}
        exposed = self.store.was_exposed(self.current["post_id"])
        origin = "AI-assisted" if exposed else self.editor_origin
        suggestion = self.store.suggestion(self.current["post_id"])
        sid = suggestion["suggestion_id"] if exposed and suggestion else self.editor_suggestion_id
        result = dict(
            reviewer=self.reviewer.get().strip() or "Reviewer",
            assessability=self.assess.get(),
            status=status or self.reviewstatus.get(),
            notes=self.notes.get("1.0", "end-1c"),
            labels=labels,
            evidence={k: v for k, v in self.evidence.items() if k in keys and v},
            annotation_origin=origin,
            suggestion_id=sid,
        )
        if self.policy_v2:
            result["brand_mentions"] = [
                dict(record, evidence=self.evidence.get(self.brand_key(record), []))
                for record in self.brand_mentions
            ]
            for record in result["brand_mentions"]:
                result["evidence"].pop("Disclosure|" + record["evaluation"], None)
            # Per-brand evidence supplies the corresponding aggregate Disclosure evidence.
            for record in result["brand_mentions"]:
                result["evidence"].setdefault("Disclosure|" + record["evaluation"], []).extend(
                    record["evidence"]
                )
        return result

    def save(self, advance=False, status=None):
        if not self.current:
            return False
        try:
            self.store.save(self.current["post_id"], self.collect(status))
        except Exception as e:
            messagebox.showerror("Cannot save", str(e))
            return False
        self.store.set_setting("reviewer", self.reviewer.get().strip())
        self.dirty = False
        pid = self.current["post_id"]
        idx = self.filtered.index(pid)
        self.rows = self.store.posts()
        self.update_progress()
        self.notice.configure(
            text="Saved to task database. " + self.current["handle"] + " • " + pid
        )
        if advance:
            nextpid = self.filtered[idx + 1] if idx + 1 < len(self.filtered) else None
            self.filter_rows(nextpid or pid)
            if nextpid is None:
                messagebox.showinfo(
                    "End of selection",
                    "You reached the last post in this selection. Export a backup when ready.",
                )
        else:
            self.filter_rows(pid)
        self.notice.configure(text="Saved to task database • " + pid)
        return True

    def guard(self):
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel(
            "Unsaved changes",
            "Save this review before leaving?\nYes = save, No = discard, Cancel = stay.",
        )
        if answer is None:
            return False
        if answer:
            return self.save()
        self.dirty = False
        return True

    def navigate(self, delta):
        if not self.current:
            return
        i = self.filtered.index(self.current["post_id"]) + delta
        target = self.filtered[i] if 0 <= i < len(self.filtered) else None
        if not self.guard():
            return
        if target and target in self.filtered:
            self.load(target)

    def skip(self):
        if self.current:
            self.save(advance=True, status="Skipped")

    def filter_event(self, e=None):
        if not self.guard():
            self.creator.set(self.lastfilters[0])
            self.statusfilter.set(self.lastfilters[1])
            return
        self.filter_rows()

    def filter_rows(self, preferred=None):
        self.lastfilters = (self.creator.get(), self.statusfilter.get())

        def matches(p):
            f = self.statusfilter.get()
            if f == "All statuses":
                return True
            if f == "Unresolved suggestions":
                return (
                    p["status"] == "Awaiting confirmation"
                    and p["suggestion_assessability"] != "Sufficient to label"
                )
            if f == "Differs from AI":
                return p["differs_from_ai"]
            return p["status"] == f

        self.filtered = [
            p["post_id"]
            for p in self.rows
            if (self.creator.get() == "All creators" or p["handle"] == self.creator.get())
            and matches(p)
        ]
        self.update_progress()
        if self.filtered:
            self.load(preferred if preferred in self.filtered else self.filtered[0])
        else:
            self.current = None
            self.title.configure(text="No posts match these filters")
            self.meta.configure(text="Choose another creator or status.")
            self.caption.configure(state="normal")
            self.caption.delete("1.0", "end")
            self.caption.configure(state="disabled")
            self.notice.configure(text="No posts selected.")
            self.dirty = False

    def update_progress(self):
        from collections import Counter

        c = Counter(p["status"] for p in self.rows)
        self.progress.configure(
            text=f"Saved {c['Saved']}/{len(self.rows)} • Pending {c['Awaiting confirmation'] + c['Not reviewed']} • Flagged {c['Needs another look']} • Draft {c['Draft']}"
        )

    def load(self, pid):
        self.loading = True
        self.current = next(p for p in self.rows if p["post_id"] == pid)
        p = self.current
        r = self.store.review(pid)
        self.title.configure(text=p["handle"] + " — " + p["display_name"])
        pos = self.filtered.index(pid) + 1
        self.meta.configure(
            text=f"Post {pos}/{len(self.filtered)} in selection • {p['format'] or 'Format unknown'}\n{pid} • {p['status']}\nCaption completeness not verified; review collected text only."
        )
        self.caption.configure(state="normal")
        self.caption.delete("1.0", "end")
        self.caption.insert("1.0", p["caption"])
        self.caption.configure(state="disabled")
        self.caption.tag_remove("evidence", "1.0", "end")
        self.editor_origin = r.get("annotation_origin", "human independent")
        self.editor_suggestion_id = r.get("suggestion_id")
        suggestion = self.store.suggestion(pid)
        # Loading suggested fields records exposure; only Save/Confirm creates a decision.
        auto = r["status"] == "Not reviewed" and suggestion is not None and self.auto_suggestions
        if auto:
            r = suggestion
            self.store.mark_exposed(pid)
            self.editor_origin = "AI-assisted"
            self.editor_suggestion_id = r["suggestion_id"]
        self.apply_fields(r)
        self.store.set_setting("last_post", pid)
        self.loading = False
        self.dirty = False
        self.sourcebanner.configure(
            text=(
                "AI suggestion — awaiting your review and confirmation. Unknown fields are intentional."
                if auto
                else (
                    "Manual annotation — no decision saved yet."
                    if r["status"] == "Not reviewed"
                    else "Saved human decision • " + self.editor_origin
                )
                + ". Use AI suggestion only if assisted review is intended."
            )
        )
        self.notice.configure(
            text="Read caption and evidence, edit as needed, then Confirm & next. Pending suggestions are not saved human judgments."
        )

    def apply_fields(self, r):
        p = self.current
        self.assess.set(
            r.get("assessability") or ("Missing/unusable" if not p["caption"].strip() else "")
        )
        for d, vs in self.vars.items():
            for label_item, v in vs.items():
                v.set(label_item in r["labels"].get(d, []))
        subjects = r["labels"].get("Subject", [])
        self.subjectunknown.set(UNKNOWN in subjects)
        self.subjects.set("; ".join(x for x in subjects if x != UNKNOWN))
        self.subjectentry.configure(state="disabled" if self.subjectunknown.get() else "normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", r.get("notes", ""))
        self.notes.edit_modified(False)
        self.reviewstatus.set(
            r.get("status", "Needs another look")
            if r.get("status", "Needs another look") in ["Saved", "Needs another look", "Draft"]
            else "Saved"
        )
        import copy

        self.evidence = copy.deepcopy(r["evidence"])
        if getattr(self, "policy_v2", False):
            self.brand_mentions = [
                dict(brand=b["brand"], evaluation=b["evaluation"])
                for b in r.get("brand_mentions", [])
            ]
            for record, original in zip(
                self.brand_mentions, r.get("brand_mentions", []), strict=True
            ):
                self.evidence[self.brand_key(record)] = copy.deepcopy(original.get("evidence", []))
            self.brand_name.set("")
            self.refresh_brands()
        if hasattr(self, "subject_picker"):
            self.picker_topics = None
            self.refresh_subject_pickers()
        self.update_targets()

    def view_suggestion(self):
        if not self.current:
            return
        pid = self.current["post_id"]
        s = self.store.suggestion(pid)
        if not s:
            messagebox.showinfo(
                "No suggestion", "No AI suggestion has been imported for this post."
            )
            return
        self.store.mark_exposed(pid)
        w = tk.Toplevel(self.root)
        w.title("AI suggestion — " + pid)
        w.geometry("850x720")
        text = tk.Text(w, wrap="word", padx=15, pady=15, font=("Helvetica", 12))
        text.pack(fill="both", expand=True)
        sections = [
            "AI-GENERATED SUGGESTION — NOT CONFIRMED",
            self.current["handle"] + " • " + pid,
            "Assessability: " + s["assessability"],
        ]
        for d in DIMENSIONS:
            sections.append("\n" + d + ": " + ("; ".join(s["labels"][d]) or "(not answered)"))
            for label in s["labels"][d]:
                for e in s["evidence"].get(d + "|" + label, []):
                    sections.append("  " + label + " → " + e["excerpt"])
        for brand in s.get("brand_mentions", []):
            sections.append("\nBrand: " + brand["brand"] + " — " + brand["evaluation"])
            sections.extend("  " + entry["excerpt"] for entry in brand["evidence"])
        sections.extend(["\nNotes: " + s["notes"], "\nORIGINAL CAPTION", self.current["caption"]])
        text.insert("1.0", "\n".join(sections))
        text.configure(state="disabled")
        self.sourcebanner.configure(
            text="AI suggestion viewed. Any new save for this post is recorded as AI-assisted; the previously saved judgment remains intact until you save."
        )

    def use_suggestion(self):
        if not self.current:
            return
        if self.dirty and not messagebox.askyesno(
            "Use AI suggestion", "Discard unsaved editor changes and load the AI suggestion?"
        ):
            return
        s = self.store.suggestion(self.current["post_id"])
        if not s:
            messagebox.showinfo(
                "No suggestion", "No AI suggestion has been imported for this post."
            )
            return
        self.store.mark_exposed(self.current["post_id"])
        self.loading = True
        self.apply_fields(s)
        self.loading = False
        self.editor_origin = "AI-assisted"
        self.editor_suggestion_id = s["suggestion_id"]
        self.changed()
        self.sourcebanner.configure(
            text="AI suggestion loaded in editor. Review and edit before confirming. Saved judgment has not been replaced."
        )

    def restore_review(self):
        if not self.current:
            return
        if self.dirty and not messagebox.askyesno(
            "Restore saved review", "Discard editor changes and reload the last saved review?"
        ):
            return
        self.load(self.current["post_id"])

    def highlight_evidence(self, event=None):
        selected = self.evlist.curselection()
        if not selected or not self.current:
            return
        key, i = self.evindex[selected[0]]
        e = self.evidence[key][i]
        cap = self.current["caption"]

        # Compute Tcl columns using Tcl string length, avoiding emoji offset errors.
        def idx(offset):
            prefix = cap[:offset]
            line = prefix.count("\n") + 1
            tail = prefix.rsplit("\n", 1)[-1]
            return f"{line}.{self.root.tk.call('string', 'length', tail)}"

        self.caption.tag_remove("evidence", "1.0", "end")
        self.caption.tag_configure("evidence", background="#ffe7a3", foreground="#151515")
        self.caption.tag_add("evidence", idx(e["start"]), idx(e["end"]))
        self.caption.see(idx(e["start"]))

    def open_post(self):
        if self.current and self.current["url"]:
            webbrowser.open(self.current["url"])

    def export(self):
        if not self.guard():
            return
        base = filedialog.askdirectory(title="Choose a folder for export and database backup")
        if not base:
            return
        try:
            folder = self.store.export(
                Path(base) / ("BrandBridge_Export_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
            )
            messagebox.showinfo(
                "Export complete",
                f"Exported task snapshots, annotations, suggestions, exposures and revision history to:\n{folder}",
            )
        except Exception as e:
            messagebox.showerror("Export failed", str(e))

    def guide(self):
        w = tk.Toplevel(self.root)
        w.title("Caption labelling guide")
        w.geometry("760x650")
        text = tk.Text(w, wrap="word", padx=15, pady=15, font=("Helvetica", 12))
        text.pack(fill="both", expand=True)
        text.insert("1.0", self.store.guide)
        text.configure(state="disabled")

    def close(self):
        if self.guard():
            self.store.db.close()
            self.root.destroy()
