"""Explicit review and confirmation of selected AI suggestions."""

import copy
import json
import tkinter as tk
from tkinter import messagebox, ttk


class BulkSession:
    def __init__(self, store):
        self.store = store
        self.inspected = {}

    def inspect(self, pid):
        review = self.store.review(pid)
        if review["revision"]:
            raise ValueError("An existing review must be revised in the individual editor.")
        self.store.mark_exposed(pid)
        suggestion = self.store.suggestion(pid)
        # Refuse a suggestion replaced between exposure recording and loading.
        self.inspected[pid] = copy.deepcopy(suggestion)
        return suggestion

    def confirm(self, pids):
        saved, failed = [], {}
        for pid in pids:
            try:
                if pid not in self.inspected:
                    raise ValueError("Inspect this caption and suggestion first.")
                payload = copy.deepcopy(self.inspected[pid])
                if self.store.suggestion(pid) != payload:
                    raise ValueError("AI suggestion changed. Inspect it again before confirming.")
                payload.update(status="Saved", annotation_origin="AI-assisted")
                self.store.save(pid, payload)
                del self.inspected[pid]
                saved.append(pid)
            except Exception as exc:
                failed[pid] = str(exc)
        return saved, failed


class BulkReview:
    def __init__(self, root, store):
        self.root, self.store = root, store
        self.session = BulkSession(store)
        root.title("BrandBridge — Bulk AI review — " + store.reviewer)
        root.geometry("1200x800")
        ttk.Label(root, text="Select a row to inspect its full caption and AI evidence. "
                  "Cmd/Ctrl-click to select inspected rows, then confirm selected. "
                  "Use the individual editor for corrections.", wraplength=1100).pack(padx=10, pady=10)
        pane = ttk.Panedwindow(root, orient="vertical")
        pane.pack(fill="both", expand=True, padx=10)
        table = ttk.Frame(pane)
        pane.add(table, weight=1)
        self.tree = ttk.Treeview(table, columns=("handle", "caption", "review"),
                                 show="headings", selectmode="extended")
        for name, width in (("handle", 160), ("caption", 650), ("review", 160)):
            self.tree.heading(name, text=name.title())
            self.tree.column(name, width=width)
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        detail = ttk.Frame(pane)
        pane.add(detail, weight=2)
        self.text = tk.Text(detail, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(detail, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.notice = ttk.Label(root, text="Loading pending suggestions…")
        self.notice.pack(anchor="w", padx=10, pady=5)
        ttk.Button(root, text="Confirm selected inspected rows", command=self.confirm).pack(pady=8)
        self.rows = {p["post_id"]: p for p in store.posts()
                     if p["status"] == "Awaiting confirmation"}
        for pid, post in self.rows.items():
            self.tree.insert("", "end", iid=pid,
                             values=(post["handle"], post["caption"].replace("\n", " ")[:200], "Pending"))
        self.notice.configure(text=f"{len(self.rows)} pending suggestions. Existing reviews are excluded.")
        self.tree.bind("<<TreeviewSelect>>", self.inspect)

    def inspect(self, event=None):
        pid = self.tree.focus()
        if pid not in self.rows:
            return
        try:
            suggestion = self.session.inspect(pid)
            content = ("CAPTION\n" + self.rows[pid]["caption"]
                       + "\n\nAI SUGGESTION — review all labels and evidence\n"
                       + json.dumps(suggestion, ensure_ascii=False, indent=2))
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("1.0", content)
            self.text.configure(state="disabled")
            self.tree.set(pid, "review", "Inspected")
        except Exception as exc:
            messagebox.showerror("Cannot inspect", str(exc), parent=self.root)

    def confirm(self):
        selected = list(self.tree.selection())
        if not selected:
            return
        if not messagebox.askyesno("Confirm human review",
                f"Save {len(selected)} selected suggestions as your AI-assisted human decisions? "
                "Confirm only if you have reviewed each caption, labels and evidence. "
                "Each row saves separately; invalid or conflicting rows remain pending.", parent=self.root):
            return
        saved, failed = self.session.confirm(selected)
        for pid in saved:
            del self.rows[pid]
            self.tree.delete(pid)
        self.notice.configure(text=f"Saved {len(saved)}; failed {len(failed)}; pending {len(self.rows)}.")
        if failed:
            messagebox.showerror("Rows not saved", "\n".join(
                f"{self.rows[pid]['handle']}: {error}" for pid, error in failed.items()), parent=self.root)

    def close(self):
        self.root.destroy()

    def guard(self):
        return True
