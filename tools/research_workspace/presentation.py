"""Small shared Tk widgets and readable summaries; no database or inference logic."""
from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk
from typing import Any


def table(parent: Any, columns: tuple[str, ...], height: int = 12) -> ttk.Treeview:
    """Build a scrollable multi-select table using named headings."""
    holder = ttk.Frame(parent); holder.pack(fill='both', expand=True, pady=5)
    tree = ttk.Treeview(holder, columns=columns, show='headings', height=height, selectmode='extended')
    for column in columns:
        tree.heading(column, text=column); tree.column(column, width=130, stretch=True)
    horizontal=ttk.Scrollbar(holder,orient='horizontal',command=tree.xview)
    tree.configure(xscrollcommand=horizontal.set);horizontal.pack(side='bottom',fill='x')
    scroll = ttk.Scrollbar(holder, orient='vertical', command=tree.yview)
    tree.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); tree.pack(fill='both',expand=True)
    return tree


def field(parent: Any, label: str, default: str = '', choices: list[str] | tuple[str,...] | None = None) -> tk.StringVar:
    """Create one labelled entry or read-only choice and return its value variable."""
    row = ttk.Frame(parent); row.pack(fill='x', pady=2)
    ttk.Label(row,text=label,width=26).pack(side='left')
    value = tk.StringVar(value=default)
    widget = ttk.Combobox(row,textvariable=value,values=choices,state='readonly') if choices is not None else ttk.Entry(row,textvariable=value)
    widget.pack(side='left',fill='x',expand=True)
    return value


def text(parent: Any, height: int = 8) -> tk.Text:
    """Create a read-only-style report area with word wrapping."""
    widget = tk.Text(parent,height=height,wrap='word'); widget.pack(fill='both',expand=True,pady=5)
    return widget


def show(widget: tk.Text, value: Any) -> None:
    """Display concise prose or explicit inspected values without editable JSON parameters."""
    widget.delete('1.0','end')
    widget.insert('end',value if isinstance(value,str) else json.dumps(value,indent=2,ensure_ascii=False,default=str))


def name_of(row: dict[str,Any], labels: dict[str,dict[str,Any]] | None = None) -> str:
    """Resolve friendly names with unambiguous legacy version fallback."""
    return (labels or {}).get(row['id'],{}).get('name') or row['payload'].get('name') or f"{row['kind'].replace('_',' ').title()} {row['version']}"


def summary(report: dict[str,Any]) -> str:
    """Describe extraction verification without dumping thousands of jobs/settings."""
    counts = report.get('counts',{})
    lines = [f"{key.title()}: {value:,}" for key,value in counts.items()]
    if 'annotations' in report:
        lines.append('Annotation decisions: '+str(report['annotations'].get('annotation_decisions',0)))
    if 'embedding_jobs' in report:
        lines.append(f"Embeddings verified reusable: {report['reusable_jobs']:,} / {report['embedding_jobs']:,}")
    task = report.get('task_import')
    if task:
        lines.extend([f"Frozen task: {task['name']}", f"Changed source captions: {len(task['changed_source_ids'])}",
                      f"Missing current sources: {len(task['missing_source_ids'])}"])
    lines.append('Original data is preserved. CORE is never written by this workflow.')
    return '\n'.join(lines)


def scroll_page(notebook: ttk.Notebook, title: str) -> ttk.Frame:
    """Keep long forms reachable on laptop screens with a vertically scrollable tab."""
    page=ttk.Frame(notebook);notebook.add(page,text=title)
    canvas=tk.Canvas(page,highlightthickness=0)
    scrollbar=ttk.Scrollbar(page,orient='vertical',command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
    body=ttk.Frame(canvas,padding=8);identifier=canvas.create_window((0,0),window=body,anchor='nw')
    body.bind('<Configure>',lambda event:canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>',lambda event:canvas.itemconfigure(identifier,width=event.width))
    return body


def split_summary(proposal: dict[str,Any]) -> str:
    """Explain a split/reference preview using counts and warnings instead of internal manifests."""
    split=proposal['split']
    lines=[f"Can save: {'Yes' if split['feasible'] else 'No'}",f"Excluded records: {proposal['excluded_records']}",
           'Required dimensions: '+', '.join(proposal['dimensions'])]
    for part,stats in split.get('partitions',{}).items():
        lines.append(f"{part.title()}: {stats['captions']} captions")
    for dim,coverage in proposal['reference']['coverage'].items():
        lines.append(f"{dim}: {coverage['included']} eligible; {coverage['excluded']} unavailable; {coverage['conflicts']} conflicts")
    lines.append('Creator/shared-post/duplicate groups stay intact; ratios are approximate. Unavailable labels are masked, never negative.')
    lines.extend('Warning: '+warning for warning in split['warnings'])
    return '\n'.join(lines)


def metrics_summary(payload: dict[str,Any], names: dict[str,str]) -> str:
    """Render per-dimension/per-label evaluation and coverage while retaining full evidence in storage."""
    lines=[f"Partition: {payload['partition'].title()}",f"Available reference dimensions: {payload['reference_available']}",
           f"Unavailable reference dimensions: {payload.get('reference_unavailable','unknown')}",
           f"Common evaluated caption/dimension pairs: {len(payload['evaluated_intersection'])}"]
    for identifier,run in payload['runs'].items():
        lines.extend(['',names.get(identifier,'Selected run'),f"Missing predictions: {payload['missing_predictions'][identifier]}"])
        for dim,metrics in run['metrics'].items():
            m=metrics['micro'];macro=metrics['macro_f1_supported_labels'];exact=metrics['exact_set_accuracy']
            lines.extend([f"{dim} — {metrics['captions']} captions",f"Micro precision {m['precision']:.3f} · recall {m['recall']:.3f} · F1 {m['f1']:.3f}",
                          f"Supported-label macro F1: {macro if macro is not None else 'unavailable'} · Exact-set accuracy: {exact if exact is not None else 'unavailable'}",
                          'Label | Support | Precision | Recall | F1'])
            for label,value in metrics['per_label'].items():
                lines.append(f"{label} | {value['support']} | {value['precision']:.3f} | {value['recall']:.3f} | {value['f1']:.3f}")
        lines.append(f"Caption/dimension errors: {len(run['errors'])}")
        for error in run['errors'][:15]:
            lines.append(f"{error['dimension']}: missed {', '.join(error['missed']) or 'none'}; extra {', '.join(error['extra']) or 'none'}")
        if len(run['errors'])>15:lines.append('First 15 errors shown; full errors and exact intersection remain saved in evaluation evidence.')
    return '\n'.join(lines)
