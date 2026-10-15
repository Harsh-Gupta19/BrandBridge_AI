"""Thin Tk controls over existing dataset selection and preparation services."""

import concurrent.futures
import json
import os
import subprocess
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


def launch(output_root=None):
    from tools.caption_classifier.datasets import REVIEW_MODES, Datasets
    from tools.caption_classifier.storage import configured_engine

    from .report import write_report
    from .service import Preparation

    repo = Path(__file__).resolve().parents[2]
    output = Path(output_root or repo / "backend/classification_outputs/preparation")
    root = tk.Tk()
    root.title("BrandBridge — Prepare dataset and splits")
    root.geometry("1200x850")
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    pending = []
    state = {
        "busy": False,
        "datasets": [],
        "references": [],
        "splits": [],
        "preview": None,
        "data": None,
        "selection": None,
    }
    top = ttk.Frame(root, padding=10)
    top.pack(fill="x")
    operator = tk.StringVar(value=os.getenv("USER", ""))
    ttk.Label(top, text="Operator").pack(side="left")
    ttk.Entry(top, textvariable=operator).pack(side="left", padx=8)
    status = tk.StringVar(value="Refresh datasets to begin. Migration 0015 required.")
    ttk.Label(top, textvariable=status).pack(side="left", padx=10)

    def worker(fn):
        engine = configured_engine()
        try:
            return fn(Datasets(engine), Preparation(engine))
        finally:
            engine.dispose()

    def background(fn, done):
        if state["busy"]:
            messagebox.showinfo("Working", "Wait for the current operation.", parent=root)
            return
        state["busy"] = True
        status.set("Working…")
        pending.append((pool.submit(worker, fn), done))

    def poll():
        for future, done in list(pending):
            if future.done():
                pending.remove((future, done))
                state["busy"] = False
                try:
                    done(future.result())
                    status.set("Ready")
                except Exception as exc:
                    status.set("Failed")
                    messagebox.showerror("Operation failed", str(exc), parent=root)
        root.after(150, poll)

    def safe(fn):
        def wrapped():
            try:
                fn()
            except Exception as exc:
                messagebox.showerror("Check inputs", str(exc), parent=root)

        return wrapped

    def selection():
        if dataset.current() < 0 or reference.current() < 0:
            raise ValueError("Choose a dataset and reference version")
        return state["datasets"][dataset.current()]["id"], state["references"][reference.current()][
            "id"
        ]

    def show(value):
        text.delete("1.0", "end")
        text.insert("1.0", json.dumps(value, ensure_ascii=False, indent=2))

    def workspace():
        subprocess.Popen(
            [sys.executable, "-m", "tools.caption_classifier", "gui", "--tab", "datasets"], cwd=repo
        )

    ttk.Button(
        root,
        text="Create dataset / reference using existing selection workspace",
        command=workspace,
    ).pack(anchor="w", padx=10)
    ttk.Label(
        root,
        text="Use annotation tasks, database selection or caption JSON there. "
        "Freeze a dataset and reference, then refresh here.",
        wraplength=1100,
    ).pack(anchor="w", padx=10)
    controls = ttk.Frame(root, padding=10)
    controls.pack(fill="x")
    dataset = ttk.Combobox(controls, state="readonly", width=65)
    dataset.grid(row=0, column=1, sticky="ew")
    reference = ttk.Combobox(controls, state="readonly", width=65)
    reference.grid(row=1, column=1, sticky="ew")
    ttk.Label(controls, text="Dataset").grid(row=0, column=0)
    ttk.Label(controls, text="Reference").grid(row=1, column=0)

    def refreshed(rows):
        state.update(datasets=rows, references=[], splits=[], preview=None)
        dataset["values"] = [f"{r['name']} | {r['posts']} captions | {r['id']}" for r in rows]
        dataset.set("")
        reference.set("")
        reference["values"] = []
        saved.set("")
        saved["values"] = []
        show({"datasets": rows, "note": "Actual frozen counts; no assumed collection size."})

    ttk.Button(
        controls,
        text="Refresh datasets",
        command=lambda: background(lambda d, p: d.list(), refreshed),
    ).grid(row=0, column=2)

    def selected(event=None):
        state["preview"] = None
        ds = state["datasets"][dataset.current()]["id"]

        def done(result):
            state["references"], state["splits"] = result
            labels = {key: label for label, key in REVIEW_MODES.items()}
            reference["values"] = [
                f"v{r['version']} {r['name']} | "
                + labels.get(
                    r["options"].get(
                        "review_mode",
                        "independent_human"
                        if r["options"].get("independent_only", True)
                        else "all_saved",
                    ),
                    "Unknown review type",
                )
                + f" | {r['id']}"
                for r in result[0]
            ]
            reference.set("")
            saved["values"] = [f"v{r['version']} {r['name']} | {r['id']}" for r in result[1]]
            saved.set("")

        background(lambda d, p: (d.references(ds), p.list(ds)), done)

    dataset.bind("<<ComboboxSelected>>", selected)
    ratio = tk.StringVar(value="0.70,0.15,0.15")
    seed = tk.StringVar(value="42")
    name = tk.StringVar(value="Split_v1")
    for row, (label, var) in enumerate(
        (("Train, Development, Test ratios", ratio), ("Random seed", seed), ("Split name", name)), 2
    ):
        ttk.Label(controls, text=label).grid(row=row, column=0, sticky="w")
        ttk.Entry(controls, textvariable=var).grid(row=row, column=1, sticky="ew")
    buttons = ttk.Frame(root, padding=10)
    buttons.pack(fill="x")

    def preview():
        ds, ref = selection()
        ratios = [float(x.strip()) for x in ratio.get().split(",")]
        random_seed = int(seed.get())

        def work(d, p):
            data = p.sources(ds, ref)
            from .logic import preview as generate

            proposed = generate(data, ratios, random_seed)
            path = output / ("preview_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
            write_report(path, data, proposed)
            return data, proposed, str(path / "report.html")

        def done(result):
            state.update(data=result[0], preview=result[1], selection=(ds, ref), report=result[2])
            show({k: v for k, v in result[1].items() if k not in ("membership", "group_ids")})
            status.set("Preview ready: " + result[2])

        background(work, done)

    ttk.Button(buttons, text="Overview / preview split", command=safe(preview)).pack(side="left")

    def report():
        if not state.get("report"):
            raise ValueError("Preview first")
        import webbrowser

        webbrowser.open(Path(state["report"]).resolve().as_uri())

    ttk.Button(buttons, text="Open graphs / report", command=safe(report)).pack(side="left", padx=5)

    def save():
        ds, ref = selection()
        proposed = state["preview"]
        who = operator.get()
        title = name.get()
        if proposed is None or state["selection"] != (ds, ref):
            raise ValueError("Preview the selected dataset/reference first")
        if proposed["settings"]["ratios"] != [
            float(x.strip()) for x in ratio.get().split(",")
        ] or proposed["settings"]["seed"] != int(seed.get()):
            raise ValueError("Settings changed; preview again")
        if not proposed["feasible"]:
            raise ValueError("; ".join(proposed["warnings"]))
        if not messagebox.askyesno(
            "Freeze split", "Save this preview as an immutable split version?", parent=root
        ):
            return

        def done(receipt):
            show(receipt)
            selected()

        background(lambda d, p: p.save(ds, ref, proposed, title, who), done)

    ttk.Button(buttons, text="Freeze preview", command=safe(save)).pack(side="left", padx=5)
    saved = ttk.Combobox(root, state="readonly", width=100)
    saved.pack(fill="x", padx=10)
    browse = ttk.Frame(root, padding=10)
    browse.pack(fill="x")

    def saved_id():
        if saved.current() < 0:
            raise ValueError("Select a saved split")
        return state["splits"][saved.current()]["id"]

    def load():
        sid = saved_id()

        def done(result):
            show({k: v for k, v in result[1].items() if k not in ("membership", "group_ids")})

        background(lambda d, p: p.load(sid), done)

    def export():
        sid = saved_id()
        folder = filedialog.askdirectory(title="Parent folder for a NEW split export", parent=root)
        if not folder:
            return
        destination = Path(folder) / (
            "split_" + sid + "_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        )
        background(lambda d, p: p.export(sid, destination), lambda path: show({"exported": path}))

    ttk.Button(browse, text="Inspect saved split", command=safe(load)).pack(side="left")
    ttk.Button(browse, text="Re-export saved split", command=safe(export)).pack(side="left", padx=5)
    frame = ttk.Frame(root)
    frame.pack(fill="both", expand=True, padx=10, pady=5)
    text = tk.Text(frame, wrap="word")
    scroll = ttk.Scrollbar(frame, command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    text.pack(fill="both", expand=True)

    def close():
        if state["busy"]:
            messagebox.showinfo("Working", "Wait for the operation before closing.", parent=root)
            return
        pool.shutdown(wait=False)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(150, poll)
    root.mainloop()
