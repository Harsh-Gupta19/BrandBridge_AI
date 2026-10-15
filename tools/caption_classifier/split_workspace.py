"""Thin asynchronous selection UI around saved splits and the existing model runner."""

import concurrent.futures
import json
import os
import subprocess
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from . import core
from .datasets import Datasets
from .split_runs import MODELS, SplitRuns, evaluation_report
from .storage import configured_engine


def launch(output_root=None):
    repo = Path(__file__).resolve().parents[2]
    output = Path(output_root or repo / "backend/classification_outputs/split_runs").resolve()
    root = tk.Tk()
    root.title("BrandBridge — Run model on saved split")
    root.geometry("1250x900")
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    state = {"busy": False, "datasets": [], "splits": [], "runs": []}
    pending = []
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    operator = tk.StringVar(value=os.getenv("USER", ""))
    ttk.Label(frame, text="Operator").pack(anchor="w")
    ttk.Entry(frame, textvariable=operator).pack(anchor="w")

    def combo(label):
        ttk.Label(frame, text=label).pack(anchor="w", pady=(6, 0))
        box = ttk.Combobox(frame, state="readonly", width=130)
        box.pack(fill="x")
        return box

    model = combo("Model adapter")
    model["values"] = [v["name"] for v in MODELS.values()]
    model.current(0)
    dataset = combo("Frozen dataset")
    split = combo("Saved split (includes its frozen reference)")
    partition = combo("Partition")
    partition["values"] = ["train", "development", "test"]
    partition.set("development")
    ttk.Label(
        frame,
        text="Development: choose thresholds/model settings. Test: final evaluation only. "
        "This launches inference, not fine-tuning. Only mDeBERTa is currently implemented.",
        wraplength=1150,
    ).pack(anchor="w", pady=8)
    bar = ttk.Frame(frame)
    bar.pack(fill="x")
    table = ttk.Treeview(
        frame,
        columns=("model", "posts", "dimensions", "thresholds", "id"),
        show="headings",
        selectmode="extended",
        height=7,
    )
    for column in table["columns"]:
        table.heading(column, text=column.title())
        table.column(column, width=190)
    table.pack(fill="x", pady=10)
    dimensions = ttk.Frame(frame)
    dimensions.pack(fill="x")
    topic = tk.BooleanVar(value=True)
    purpose = tk.BooleanVar(value=True)
    ttk.Checkbutton(dimensions, text="Evaluate Topic", variable=topic).pack(side="left")
    ttk.Checkbutton(dimensions, text="Evaluate Purpose", variable=purpose).pack(side="left", padx=8)
    status = tk.StringVar(value="Refresh datasets to begin.")
    ttk.Label(frame, textvariable=status).pack(anchor="w")
    log = tk.Text(frame, wrap="word")
    log.pack(fill="both", expand=True, pady=8)

    def display(value):
        log.delete("1.0", "end")
        log.insert("1.0", json.dumps(value, ensure_ascii=False, indent=2))

    def work(fn):
        engine = configured_engine()
        try:
            return fn(Datasets(engine), SplitRuns(engine))
        finally:
            engine.dispose()

    def background(fn, done):
        if state["busy"]:
            raise ValueError("Wait for the current operation to finish.")
        state["busy"] = True
        status.set("Working…")
        pending.append((pool.submit(work, fn), done))

    def safe(fn):
        def wrapped(*args):
            try:
                fn(*args)
            except Exception as exc:
                messagebox.showerror("Check inputs", str(exc), parent=root)

        return wrapped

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

    def selected():
        if dataset.current() < 0 or split.current() < 0:
            raise ValueError("Select a dataset and saved split.")
        return state["splits"][split.current()]["id"], partition.get()

    def refresh():
        def done(rows):
            state.update(datasets=rows, splits=[], runs=[])
            dataset["values"] = [f"{r['name']} | {r['posts']} captions | {r['id']}" for r in rows]
            dataset.set("")
            split.set("")
            split["values"] = []
            table.delete(*table.get_children())

        background(lambda d, s: d.list(), done)

    def dataset_selected(event=None):
        if dataset.current() < 0:
            return
        did = state["datasets"][dataset.current()]["id"]
        split.set("")
        split["values"] = []
        table.delete(*table.get_children())

        def done(rows):
            state["splits"] = rows
            split["values"] = [
                f"v{r['version']} {r['name']} | reference {r['reference_id']} | {r['id']}"
                for r in rows
            ]
            display(
                {
                    "saved_splits": rows,
                    "note": "Select a split, then launch the runner or refresh completed runs.",
                }
            )

        background(lambda d, s: s.preparation.list(did), done)

    dataset.bind("<<ComboboxSelected>>", safe(dataset_selected))

    def clear_runs(event=None):
        table.delete(*table.get_children())
        state["runs"] = []

    split.bind("<<ComboboxSelected>>", clear_runs)
    partition.bind("<<ComboboxSelected>>", clear_runs)

    def fresh(prefix):
        return output / (prefix + "_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))

    def launch_runner():
        sid, part = selected()
        key = list(MODELS)[model.current()]
        if part == "test" and not messagebox.askyesno(
            "Final Test partition",
            "Use Test only after model and thresholds are fixed. Open the Test runner?",
            parent=root,
        ):
            return
        directory = fresh("inputs")

        def done(path):
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "tools.caption_classifier",
                    "run-gui",
                    "--source",
                    path,
                    "--output-root",
                    str(output / "inference"),
                ],
                cwd=repo,
            )
            display(
                {
                    "runner_opened": path,
                    "model": MODELS[key],
                    "next": "Choose device, dimensions, thresholds and batch size in the runner. "
                    "Keep database saving enabled. After completion, refresh runs here.",
                }
            )

        background(lambda d, s: s.write_inputs(sid, part, directory, key), done)

    def refresh_runs():
        sid, part = selected()

        def done(rows):
            state["runs"] = rows
            table.delete(*table.get_children())
            for row in rows:
                table.insert(
                    "",
                    "end",
                    iid=row["id"],
                    values=(
                        row["model"],
                        row["posts"],
                        ", ".join(row["dimensions"]),
                        json.dumps(row["thresholds"]),
                        row["id"],
                    ),
                )
            display(
                {
                    "split_id": sid,
                    "partition": part,
                    "completed_runs": len(rows),
                    "note": "Select one or more runs, select dimensions, then evaluate. "
                    "Sample runs are allowed; inspect evaluated coverage.",
                }
            )

        background(lambda d, s: s.runs(sid, part), done)

    def evaluate():
        sid, part = selected()
        ids = list(table.selection())
        who = operator.get().strip()
        dims = [d for d, var in [("Topic", topic), ("Purpose", purpose)] if var.get()]
        if not ids or not dims or not who:
            raise ValueError("Select completed runs, dimensions and enter operator.")
        destination = fresh("evaluation")

        def operation(d, s):
            result = s.evaluate(sid, part, ids, dims, who)
            destination.mkdir(parents=True, exist_ok=False)
            core.write_json(destination / "comparison.json", result)
            (destination / "report.html").write_text(evaluation_report(result), encoding="utf-8")
            return result

        def done(result):
            state["report"] = destination / "report.html"
            display(
                {
                    "report_file": str(destination / "comparison.json"),
                    "reference_options": result["reference_options"],
                    "split": result["split"],
                    "missing_reference_matches_by_run": result["missing_reference_matches_by_run"],
                    "metrics": {rid: run["metrics"] for rid, run in result["runs"].items()},
                    "report_html": str(destination / "report.html"),
                }
            )

        background(operation, done)

    def open_report():
        import webbrowser

        if not state.get("report"):
            raise ValueError("Evaluate a completed run first.")
        webbrowser.open(state["report"].as_uri())

    for label, fn in [
        ("Refresh datasets", refresh),
        ("Open model runner", launch_runner),
        ("Refresh completed runs", refresh_runs),
        ("Evaluate selected runs", evaluate),
        ("Open evaluation report", open_report),
    ]:
        ttk.Button(bar, text=label, command=safe(fn)).pack(side="left", padx=4)

    def close():
        if state["busy"]:
            messagebox.showinfo(
                "Working", "Wait for the current operation to complete.", parent=root
            )
            return
        pool.shutdown(wait=False)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(150, poll)
    root.mainloop()
