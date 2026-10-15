"""Small operation-driven workspace window; database work runs in owned workers."""
from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any

from .common import plain, write_json
from .connections import Connections
from .operations import OPERATIONS, execute


class Workspace:
    """Expose connected research workflows with explicit targets and JSON review."""

    def __init__(self, root: tk.Tk, connections: str | None, output: str | None, initial: str = 'collections'):
        """Build a navigation tree and keep all widget updates on the main thread."""
        self.root, self.connection_file = root, connections
        self.output = Path(output or '.local/research/console')
        try:
            declarations=Connections(connections).config
            self.role_names=' · '.join(f'{role.upper()}: {entry["name"]}' for role,entry in declarations.items() if role in ('core','research'))
        except (OSError,ValueError,KeyError):
            self.role_names='Named connections are not yet configured'
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.running = False
        self.action = 'collections'
        self.last: Any = None
        root.title('BrandBridge · CORE / RESEARCH workspace')
        root.geometry('1200x850')
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.banner = ttk.Label(root, text='Explicit named roles · no connection fallback · no schema setup on launch', padding=10)
        self.banner.pack(fill='x')
        pane = ttk.Panedwindow(root, orient='horizontal'); pane.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(pane, show='tree', selectmode='browse', height=25)
        pane.add(self.tree, weight=1)
        sections = {}
        for key, operation in OPERATIONS.items():
            if operation.section not in sections:
                sections[operation.section] = self.tree.insert('', 'end', text=operation.section, open=True)
            self.tree.insert(sections[operation.section], 'end', iid=key, text=key.replace('_', ' '))
        self.tree.bind('<<TreeviewSelect>>', self.select)
        body = ttk.Frame(pane, padding=8); pane.add(body, weight=3)
        self.target = ttk.Label(body, wraplength=750); self.target.pack(fill='x')
        ttk.Label(body, text='Operation parameters (JSON). Copy returned IDs into later actions. Save/review previews before freezing.').pack(anchor='w')
        self.request = tk.Text(body, height=12, wrap='word'); self.request.pack(fill='both', expand=True)
        bar = ttk.Frame(body); bar.pack(fill='x')
        self.run_button = ttk.Button(bar, text='Run selected operation', command=self.run); self.run_button.pack(side='left')
        ttk.Button(bar, text='Cancel at safe checkpoint', command=self.cancel.set).pack(side='left')
        ttk.Button(bar, text='Load request', command=self.load_request).pack(side='left')
        ttk.Button(bar, text='Save result', command=self.save_result).pack(side='left')
        ttk.Button(bar, text='Open research annotation', command=self.annotate).pack(side='left')
        self.progress = ttk.Progressbar(body, mode='indeterminate'); self.progress.pack(fill='x')
        self.result = tk.Text(body, height=22, wrap='none'); self.result.pack(fill='both', expand=True)
        self.tree.selection_set(initial)
        root.after(100, self.poll)

    def select(self, event: Any = None) -> None:
        """Show the selected operation's routing and declared default request."""
        selected = self.tree.selection()
        if not selected or selected[0] not in OPERATIONS or self.running:
            return
        self.action = selected[0]; spec = OPERATIONS[self.action]
        self.target.configure(text=f'Reads: {spec.reads} | Writes: {spec.writes}')
        self.request.delete('1.0', 'end'); self.request.insert('1.0', json.dumps(spec.example, indent=2))

    def run(self) -> None:
        """Capture immutable inputs before starting a worker with fresh connections."""
        if self.running:
            return
        try:
            values = json.loads(self.request.get('1.0', 'end'))
            if not isinstance(values, dict):
                raise ValueError('Request must be an object')
        except ValueError as exc:
            self.show({'error': str(exc)}); return
        self.running = True; self.cancel.clear(); self.progress.start()
        self.run_button.configure(state='disabled')
        action = self.action
        self.banner.configure(text=f'{self.role_names} · collection/snapshot {values.get("collection", "not selected")} · '
            f'release {values.get("release_id", "working additions")} · reference {values.get("reference_id", "see selected release")} · '
            f'split {values.get("partition", "not selected")} · reads {OPERATIONS[action].reads} · writes {OPERATIONS[action].writes}')

        def worker() -> None:
            """Use no Tk widgets or shared SQLAlchemy sessions from this thread."""
            try:
                result = execute(action, values, Connections(self.connection_file), self.cancel,
                                 lambda message: self.events.put(('progress', message)))
                self.events.put(('result', result))
            except Exception as exc:
                self.events.put(('result', {'error_type': type(exc).__name__,
                    'message': str(exc) if isinstance(exc, (ValueError, InterruptedError)) else 'Operation failed; check named connection and schema version.'}))
        threading.Thread(target=worker, daemon=True).start()

    def show(self, result: Any) -> None:
        """Keep the full result available for review and explicit artifact export."""
        self.last = result
        self.result.delete('1.0', 'end'); self.result.insert('1.0', json.dumps(plain(result), indent=2, ensure_ascii=False))

    def poll(self) -> None:
        """Deliver worker completion and stop progress on the UI thread."""
        try:
            kind, result = self.events.get_nowait()
            if kind=='progress':
                self.result.insert('end',str(result)+'\n'); self.result.see('end')
            else:
                self.show(result); self.running = False; self.progress.stop()
                self.run_button.configure(state='normal')
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def load_request(self) -> None:
        """Load a previously reviewed operation request from a local JSON file."""
        path = filedialog.askopenfilename(filetypes=[('JSON', '*.json')])
        if path:
            self.request.delete('1.0', 'end'); self.request.insert('1.0', Path(path).read_text())

    def save_result(self) -> None:
        """Export the visible result without exporting any connection URL."""
        path = filedialog.asksaveasfilename(defaultextension='.json')
        if path and self.last is not None:
            write_json(path, self.last)

    def annotate(self) -> None:
        """Launch the existing editor using only the explicit research storage adapter.

        The current request must supply collection and reviewer. Loading the editor
        is a short read; extraction and inference remain independent worker actions.
        """
        from .annotations import ResearchEditorStore
        from .storage import Store
        from tools.annotation_facility.editor import App
        try:
            args = json.loads(self.request.get('1.0', 'end'))
            binding = Connections(self.connection_file).get('research')
            store = ResearchEditorStore(Store(binding), args['collection'], args.get('reviewer', 'Researcher'),
                                        synthetic_ids=args.get('synthetic_ids'))
            window = tk.Toplevel(self.root)
            App(window, store)
            window.title(store.workspace_label)
            window.bind('<Destroy>', lambda event: binding.engine.dispose() if event.widget is window else None)
        except Exception as exc:
            self.show({'error_type': type(exc).__name__, 'message': 'Select a completed collection and configured RESEARCH connection.'})

    def close(self) -> None:
        """Require running work to finish or reach a cancellation checkpoint before closing."""
        if self.running:
            self.cancel.set()
            self.show({'status': 'Cancellation requested. Wait for transaction/checkpoint completion.'})
            return
        self.root.destroy()


def launch(connections: str | None = None, output: str | None = None, initial: str = 'collections') -> None:
    """Preserve the existing console process model with a separate workspace window."""
    root = tk.Tk(); Workspace(root, connections, output, initial); root.mainloop()
