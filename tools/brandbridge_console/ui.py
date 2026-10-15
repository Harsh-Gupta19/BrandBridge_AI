"""Tkinter presentation. Worker threads communicate only through a main-thread queue."""
from __future__ import annotations

import json
import os
import queue
import shlex
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .comparison import compare
from .history import ACTIVE, History, discover_outputs, portable_signature, save_json
from .inspection import local_overview, model_inventory
from .registry import SECTIONS, SECTION_MAP, build_command, core_facilities, facilities, prerequisites, validate


class Console:
    def __init__(self, window, root, core_only=False):
        """Build the preserved facility console, optionally limited to CORE-owned tools."""
        self.window = window
        self.root = root
        self.history = History(root)
        self.registry = core_facilities() if core_only else facilities()
        mapped = {SECTION_MAP.get(facility.section, facility.section) for facility in self.registry}
        fixed = {'Overview', 'Models and code', 'Runs and artifacts'}
        self.sections = tuple(section for section in SECTIONS if section in mapped or section in fixed)
        self.events = queue.Queue()
        self.probe = {'database_status': 'checking', 'configurations': []}
        self.local = {}
        self.models = []
        self.records = {}
        self.variables = {}
        self.config_widgets = []
        self.pending = False
        self.closed = False
        self.log_record = None
        self.log_offset = 0
        self.child_handles = []
        self.checking = False
        self.last_active = None
        self.preferences_path = self.history.base / 'preferences.json'
        try:
            self.preferences = json.loads(self.preferences_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.preferences = {}
        window.title('BrandBridge — CORE Data & Facilities' if core_only else 'BrandBridge — Development Console')
        window.geometry('1200x850')
        window.minsize(960, 720)
        window.protocol('WM_DELETE_WINDOW', self.close)
        outer = ttk.Frame(window, padding=12)
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='BrandBridge CORE data & facilities' if core_only else 'BrandBridge development console', font=('', 19, 'bold')).pack(anchor='w')
        ttk.Label(outer, text='Existing application connection • each action shows its read/write behavior' if core_only else 'Launch tools • inspect evidence • compare saved runs', foreground='#456450').pack(anchor='w', pady=(2, 8))
        paned = ttk.Panedwindow(outer, orient='vertical')
        paned.pack(fill='both', expand=True)
        top = ttk.Frame(paned)
        paned.add(top, weight=4)
        self.sidebar = tk.Listbox(top, exportselection=False, width=24, height=10, font=('', 12), activestyle='none')
        for section in self.sections:
            self.sidebar.insert('end', section)
        self.sidebar.pack(side='left', fill='y', padx=(0, 12))
        self.sidebar.bind('<<ListboxSelect>>', self.select_section)
        self.pages = {}
        self.container = ttk.Frame(top)
        self.container.pack(side='left', fill='both', expand=True)
        self.overview_page()
        for section in (s for s in self.sections if s not in ('Overview', 'Models and code', 'Runs and artifacts')):
            self.facility_page(section)
        self.models_page()
        self.history_page()
        bottom = ttk.Frame(paned)
        paned.add(bottom, weight=1)
        controls = ttk.Frame(bottom)
        controls.pack(fill='x')
        self.status = tk.StringVar(value='Checking repository and prerequisites…')
        ttk.Label(controls, textvariable=self.status).pack(side='left', fill='x', expand=True)
        self.cancel_button = ttk.Button(controls, text='Cancel active run', command=self.cancel, state='disabled')
        self.cancel_button.pack(side='right')
        ttk.Button(controls, text='Open selected run folder', command=self.open_log_folder).pack(side='right', padx=6)
        self.progress = ttk.Progressbar(bottom, mode='indeterminate')
        self.progress.pack(fill='x', pady=4)
        self.log = self.textbox(bottom, height=9)
        self.sidebar.selection_set(0)
        self.show('Overview')
        self.refresh_checks()
        self.window.after(250, self.poll)

    @staticmethod
    def textbox(parent, height=10):
        holder = ttk.Frame(parent)
        holder.pack(fill='both', expand=True)
        text = tk.Text(holder, wrap='word', height=height, state='disabled', padx=8, pady=8)
        scroll = ttk.Scrollbar(holder, command=text.yview)
        scroll.pack(side='right', fill='y')
        text.configure(yscrollcommand=scroll.set)
        text.pack(side='left', fill='both', expand=True)
        return text

    @staticmethod
    def set_text(widget, text):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('end', text)
        widget.configure(state='disabled')

    def async_work(self, task, callback):
        def worker():
            try:
                result = task()
                self.events.put(('callback', (callback, result)))
            except Exception as exc:
                self.events.put(('error', f'{type(exc).__name__}: {exc}'))
        threading.Thread(target=worker, daemon=True).start()

    def page(self, section):
        page = ttk.Frame(self.container)
        self.pages[section] = page
        ttk.Label(page, text=section, font=('', 16, 'bold')).pack(anchor='w', pady=(0, 10))
        return page

    def show(self, section):
        for frame in self.pages.values():
            frame.pack_forget()
        self.pages[section].pack(fill='both', expand=True)

    def select_section(self, _event=None):
        """Open the requested section while preserving run-history refresh behavior."""
        if self.sidebar.curselection():
            section = self.sidebar.get(self.sidebar.curselection()[0])
            self.show(section)
            if section == 'Runs and artifacts':
                self.refresh_history()

    def overview_page(self):
        page = self.page('Overview')
        row = ttk.Frame(page)
        row.pack(fill='x')
        self.refresh_button = ttk.Button(row, text='Refresh status and configurations', command=self.refresh_checks)
        self.refresh_button.pack(side='left')
        ttk.Button(row, text='Open console guide', command=lambda: self.open_path(self.root / 'tools/brandbridge_console/README.md')).pack(side='left', padx=8)
        self.overview = self.textbox(page)

    def refresh_checks(self):
        if self.checking:
            return
        self.checking = True
        self.refresh_button.configure(state='disabled')
        def task():
            local = local_overview(self.root)
            local['python'] = sys.executable
            local['virtual_environment'] = os.getenv('VIRTUAL_ENV') or os.getenv('CONDA_PREFIX') or 'No activated environment reported'
            local['facilities'] = {f.id: prerequisites(f, self.root) for f in self.registry}
            env = dict(os.environ)
            env['PYTHONPATH'] = str(self.root) + os.pathsep + str(self.root / 'backend') + os.pathsep + env.get('PYTHONPATH', '')
            try:
                p = subprocess.run([sys.executable, '-m', 'tools.brandbridge_console.probe'],
                                   cwd=self.root / 'backend', env=env, capture_output=True, text=True, timeout=16)
                probe = json.loads(p.stdout) if p.returncode == 0 else {
                    'database_status': 'check failed', 'database_detail': 'Status process failed; check backend dependencies/configuration.', 'configurations': []}
            except subprocess.TimeoutExpired:
                probe = {'database_status': 'check failed', 'database_detail': 'Status check timed out. Check the database service.', 'configurations': []}
            except (OSError, ValueError):
                probe = {'database_status': 'check failed', 'database_detail': 'Unable to read status process response.', 'configurations': []}
            if shutil.which('docker'):
                try:
                    p = subprocess.run(['docker', 'compose', 'ps', '--status', 'running', '--services'],
                                       cwd=self.root, capture_output=True, text=True, timeout=5)
                    local['docker'] = p.stdout.strip().splitlines() if p.returncode == 0 else 'Check failed: Docker/Compose unavailable'
                except (OSError, subprocess.TimeoutExpired):
                    local['docker'] = 'Check failed: Docker status timed out or could not run'
            else:
                local['docker'] = 'Unavailable: Docker command not installed'
            return local, probe, model_inventory(self.root)
        self.async_work(task, self.checks_ready)

    def checks_ready(self, result):
        self.local, self.probe, self.models = result
        self.checking = False
        self.refresh_button.configure(state='normal')
        current = self.probe.get('current_migrations', [])
        expected = self.local['expected_migration_heads']
        state = 'Current' if current and set(current) == set(expected) else 'Compare revisions / apply required migrations separately'
        text = f"Repository: {self.root}\nPython: {sys.executable}\nEnvironment: {self.local['virtual_environment']}\n\n"
        text += f"Git: {json.dumps(self.local['git'], indent=2)}\n\n"
        text += f"Database: {self.probe['database_status']}\n{self.probe.get('database_detail', '')}\n"
        text += f"Applied revisions: {current or 'Unavailable / no migration table'}\nExpected repository heads: {expected}\n{state}\n"
        text += f"\nDocker running services: {self.local['docker']}\n\nFacilities:\n"
        for facility in self.registry:
            reasons = self.local['facilities'][facility.id]
            availability = '; '.join(reasons) if reasons else ('Database check: ' + self.probe['database_status'] if facility.needs_database else 'Available')
            text += f"• {facility.name}: {availability}\n"
        text += '\nA new process uses saved host code. Existing vectors are reused by the backend. Docker code needs an image rebuild when changed.\n'
        self.set_text(self.overview, text)
        for lb in self.config_widgets:
            lb.delete(0, 'end')
            for config in self.probe.get('configurations', []):
                lb.insert('end', f"{config['model']} · {config['dimensions']}D · {config['id']}")
        self.model_tree.delete(*self.model_tree.get_children())
        for index, model in enumerate(self.models):
            self.model_tree.insert('', 'end', iid=str(index), values=(model['key'], model['model_id'], model.get('dimensions', 'Unknown')))
        self.status.set('Status refreshed. Select a facility to continue.')
        for section in self.facility_widgets:
            self.update_facility(section)

    @property
    def facility_widgets(self):
        if not hasattr(self, '_facility_widgets'):
            self._facility_widgets = {}
        return self._facility_widgets

    def facility_page(self, section):
        """Group legacy and research entry points under the workspace navigation."""
        page = self.page(section)
        choices = [f for f in self.registry if SECTION_MAP.get(f.section, f.section) == section]
        selected = tk.StringVar(value=choices[0].name)
        combo = ttk.Combobox(page, values=[f.name for f in choices], textvariable=selected, state='readonly')
        combo.pack(fill='x', pady=(0, 6))
        description = ttk.Label(page, wraplength=790)
        description.pack(anchor='w', pady=4)
        reason = ttk.Label(page, wraplength=790, foreground='#9a3b16')
        reason.pack(anchor='w')
        # Scroll forms so all options remain reachable on small laptop displays.
        form_holder = ttk.Frame(page)
        form_holder.pack(fill='both', expand=True, pady=6)
        canvas = tk.Canvas(form_holder, highlightthickness=0)
        scroll = ttk.Scrollbar(form_holder, orient='vertical', command=canvas.yview)
        scroll.pack(side='right', fill='y')
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side='left', fill='both', expand=True)
        form = ttk.Frame(canvas)
        form_id = canvas.create_window((0, 0), window=form, anchor='nw')
        form.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(form_id, width=e.width))
        bar = ttk.Frame(page)
        bar.pack(fill='x', pady=4)
        run = ttk.Button(bar, text='Run', command=lambda: self.start(section))
        run.pack(side='left')
        ttk.Button(bar, text='Preview command', command=lambda: self.preview(section)).pack(side='left', padx=6)
        ttk.Button(bar, text='Documentation', command=lambda: self.open_docs(section)).pack(side='left')
        ttk.Button(bar, text='Browse reports', command=lambda: self.browse_reports(section)).pack(side='left', padx=6)
        self.facility_widgets[section] = {'choices': choices, 'selected': selected, 'form': form,
                                          'description': description, 'reason': reason, 'run': run}
        combo.bind('<<ComboboxSelected>>', lambda _e: self.update_facility(section, rebuild=True))
        self.update_facility(section, rebuild=True)

    def selected_facility(self, section):
        info = self.facility_widgets[section]
        return next(f for f in info['choices'] if f.name == info['selected'].get())

    def update_facility(self, section, rebuild=False):
        info = self.facility_widgets[section]
        facility = self.selected_facility(section)
        info['description'].configure(text=facility.description)
        reasons = prerequisites(facility, self.root)
        if facility.needs_database and self.probe['database_status'] != 'connected':
            reasons.append(f"Database {self.probe['database_status']}; refresh Overview after fixing it.")
        if facility.id == 'importer' and self.local.get('docker') is not None:
            services = self.local['docker']
            if not isinstance(services, list) or not {'backend', 'postgres'}.issubset(services):
                reasons.append('Start Docker Desktop and your backend/postgres services separately.')
        info['reason'].configure(text=('Writes to database through the existing tool. ' if facility.writes_database else 'Read-only / local output. ') + ('; '.join(reasons) if reasons else 'Prerequisites available.'))
        info['run'].configure(state='disabled' if reasons or self.pending or self.last_active else 'normal')
        if not rebuild:
            return
        form = info['form']
        for child in form.winfo_children():
            child.destroy()
        self.config_widgets = [widget for widget in self.config_widgets if widget.winfo_exists()]
        fields = {}
        previous = self.preferences.get(facility.id, {})
        for spec in facility.inputs:
            row = ttk.Frame(form)
            row.pack(fill='x', pady=4)
            ttk.Label(row, text=spec.label, width=31).pack(side='left', anchor='n')
            value = previous.get(spec.name, spec.default)
            if spec.kind == 'bool':
                variable = tk.BooleanVar(value=bool(value))
                ttk.Checkbutton(row, variable=variable).pack(side='left')
                fields[spec.name] = lambda v=variable: v.get()
            elif spec.kind == 'multi':
                states = []
                for option in spec.choices:
                    variable = tk.BooleanVar(value=option in value)
                    ttk.Checkbutton(row, text=option, variable=variable).pack(side='left', padx=5)
                    states.append((option, variable))
                fields[spec.name] = lambda states=states: [option for option, v in states if v.get()]
            elif spec.kind == 'multiline':
                widget = tk.Text(row, height=4, wrap='word')
                widget.insert('1.0', value or '')
                widget.pack(side='left', fill='x', expand=True)
                fields[spec.name] = lambda widget=widget: widget.get('1.0', 'end-1c')
            elif spec.kind == 'configs':
                holder = ttk.Frame(row)
                holder.pack(side='left', fill='x', expand=True)
                lb = tk.Listbox(holder, selectmode='extended', exportselection=False, height=4)
                lb.pack(fill='x')
                for config in self.probe.get('configurations', []):
                    lb.insert('end', f"{config['model']} · {config['dimensions']}D · {config['id']}")
                self.config_widgets.append(lb)
                variable = tk.StringVar(value=' '.join(value) if isinstance(value, (tuple, list)) else value)
                ttk.Label(holder, text='Cmd/Ctrl-click configurations above, or paste UUIDs below.').pack(anchor='w')
                ttk.Entry(holder, textvariable=variable).pack(fill='x')
                fields[spec.name] = lambda lb=lb, v=variable: ([lb.get(i).split(' · ')[-1] for i in lb.curselection()] if lb.curselection() else v.get().replace(',', ' ').split())
            else:
                variable = tk.StringVar(value='' if value is None else value)
                if spec.kind == 'choice':
                    ttk.Combobox(row, textvariable=variable, values=spec.choices, state='readonly').pack(side='left', fill='x', expand=True)
                else:
                    ttk.Entry(row, textvariable=variable).pack(side='left', fill='x', expand=True)
                if spec.kind in ('file', 'directory'):
                    ttk.Button(row, text='Browse', command=lambda v=variable, k=spec.kind: self.pick(v, k)).pack(side='left', padx=5)
                fields[spec.name] = lambda v=variable: v.get()
            if spec.help:
                ttk.Label(form, text=spec.help, wraplength=750, foreground='#555555').pack(anchor='w', padx=8)
        self.variables[facility.id] = fields

    def pick(self, variable, kind):
        value = filedialog.askdirectory() if kind == 'directory' else filedialog.askopenfilename()
        if value:
            variable.set(value)

    def values(self, facility):
        return {key: getter() for key, getter in self.variables[facility.id].items()}

    def preview(self, section):
        facility = self.selected_facility(section)
        try:
            command, cwd, _, _ = build_command(facility, self.values(facility), self.root, self.history.base / '<new-run>')
            from .history import Redactor
            text = Redactor(self.root)(f"Working directory: {cwd}\n\n{shlex.join(command)}")
            self.details('Command preview', text)
        except ValueError as exc:
            messagebox.showerror('Check inputs', str(exc), parent=self.window)

    def start(self, section):
        facility = self.selected_facility(section)
        if self.pending:
            return
        try:
            values = validate(facility, self.values(facility), self.root)
            reasons = prerequisites(facility, self.root)
            if reasons:
                raise ValueError('; '.join(reasons))
            if facility.needs_database and self.probe['database_status'] != 'connected':
                raise ValueError('Refresh Overview and resolve the database check first.')
        except ValueError as exc:
            messagebox.showerror('Check inputs', str(exc), parent=self.window)
            return
        self.pending = True
        self.status.set('Preparing run…')
        for name in self.facility_widgets:
            self.update_facility(name)
        def task():
            if any(r['status'] in ACTIVE for r in self.history.list()):
                raise ValueError('Another console-managed run is active. Finish or cancel it first.')
            signature = None
            if facility.requires_validation:
                signature = portable_signature(values)
                validation = self.history.validated(values, signature)
                if not validation:
                    raise ValueError('Run Validate returned results with these same inputs first, then review its log.')
            record = self.history.prepare(facility, values)
            if signature:
                record['approved_signature'] = signature
                record['validation_run_id'] = validation['id']
                save_json(Path(record['folder']) / 'run.json', record)
            process = self.history.launch(record)
            return record, process, values
        def ready(result):
            record, process, values = result
            self.pending = False
            self.child_handles.append(process)
            self.preferences[facility.id] = values
            save_json(self.preferences_path, self.preferences)
            self.watch_log(record)
            self.status.set('Started: ' + facility.name)
            self.refresh_history()
        self.async_work(task, ready)

    def open_docs(self, section):
        facility = self.selected_facility(section)
        if facility.docs:
            self.open_path(self.root / facility.docs[0])

    def browse_reports(self, section):
        facilities_in_section = {f.id for f in self.facility_widgets[section]['choices']}
        window = tk.Toplevel(self.window)
        window.title('Reports — ' + section)
        window.geometry('850x500')
        lb = tk.Listbox(window, exportselection=False)
        lb.pack(fill='both', expand=True, padx=12, pady=12)
        paths = set()
        for record in self.history.list():
            if record['facility'] in facilities_in_section:
                paths.update(discover_outputs(record))
        # Include existing pre-console reports and conventional annotation exports.
        roots = [self.root / 'backend/embedding_outputs']
        if section == 'Annotation':
            roots = [self.root / 'tools/annotation_facility/annotation_outputs']
        elif section == 'Data ingestion':
            roots = [self.root / 'reports/ingestion', Path.home() / 'BrandBridge_Import_Reports']
        for root in roots:
            if root.is_dir():
                paths.update(p for p in root.rglob('*') if p.is_file() and p.suffix in ('.html', '.json', '.csv', '.txt', '.zip'))
        ordered = sorted(paths, key=str)
        for path in ordered:
            lb.insert('end', str(path))
        ttk.Label(window, text='Select a report, then Open. Collected data stays in its existing output folder.').pack()
        ttk.Button(window, text='Open report', command=lambda: self.open_path(ordered[lb.curselection()[0]]) if lb.curselection() else None).pack(pady=8)

    def models_page(self):
        page = self.page('Models and code')
        ttk.Label(page, text='Model identifier, adapter and cached weights are separate locations. No weights are downloaded by this page.', wraplength=790).pack(anchor='w')
        self.model_tree = ttk.Treeview(page, columns=('key', 'identifier', 'dimensions'), show='headings', height=5)
        for key, title, width in (('key', 'Key', 60), ('identifier', 'Model identifier', 400), ('dimensions', 'Dimensions', 100)):
            self.model_tree.heading(key, text=title)
            self.model_tree.column(key, width=width)
        self.model_tree.pack(fill='x', pady=8)
        self.model_tree.bind('<<TreeviewSelect>>', self.select_model)
        bar = ttk.Frame(page)
        bar.pack(fill='x')
        for title, kind in (('Open adapter', 'implementation'), ('Open in VS Code', 'code'), ('Open weights folder', 'weights'), ('Open documentation', 'documentation')):
            ttk.Button(bar, text=title, command=lambda kind=kind: self.model_action(kind)).pack(side='left', padx=3)
        ttk.Label(page, text='Classification: use the Classification and Datasets & evaluation sections. Predictions remain separate from human decisions.').pack(anchor='w', pady=8)
        self.model_details = self.textbox(page)

    def select_model(self, _event=None):
        if not self.model_tree.selection():
            return
        model = dict(self.models[int(self.model_tree.selection()[0])])
        model['stored_configurations'] = [c for c in self.probe.get('configurations', []) if c['model'] == model['key']]
        self.set_text(self.model_details, json.dumps(model, indent=2, ensure_ascii=False))

    def model_action(self, kind):
        if not self.model_tree.selection():
            return
        model = self.models[int(self.model_tree.selection()[0])]
        if kind == 'code':
            path = model.get('implementation')
            if shutil.which('code') and path:
                subprocess.Popen(['code', path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                messagebox.showinfo('VS Code launcher unavailable', 'Install the code command from VS Code’s Command Palette, or use Open adapter.', parent=self.window)
        else:
            path = model.get(kind)
            if path and Path(path).exists():
                self.open_path(path)
            else:
                messagebox.showinfo('Location unavailable', 'No existing location was discovered. Review the model details.', parent=self.window)

    def history_page(self):
        """Retain the existing supervisor and artifacts browser in the reorganized console."""
        page = self.page('Runs and artifacts')
        filters = ttk.Frame(page)
        filters.pack(fill='x')
        self.facility_filter = tk.StringVar(value='All')
        self.status_filter = tk.StringVar(value='All')
        for label, variable, choices in (
            ('Facility', self.facility_filter, ['All', *[f.id for f in self.registry]]),
            ('Status', self.status_filter, ['All', 'starting', 'running', 'completed', 'failed', 'cancelled', 'interrupted'])):
            ttk.Label(filters, text=label).pack(side='left', padx=5)
            combo = ttk.Combobox(filters, textvariable=variable, values=choices, state='readonly', width=20)
            combo.pack(side='left')
            combo.bind('<<ComboboxSelected>>', lambda _e: self.refresh_history())
        ttk.Button(filters, text='Refresh', command=self.refresh_history).pack(side='left', padx=6)
        holder = ttk.Frame(page)
        holder.pack(fill='both', expand=True, pady=8)
        columns = ('facility', 'status', 'started', 'duration', 'exit')
        self.history_tree = ttk.Treeview(holder, columns=columns, show='headings', selectmode='extended', height=8)
        for key, title, width in zip(columns, ('Facility', 'Status', 'Started (UTC)', 'Seconds', 'Exit'), (210, 90, 190, 70, 45)):
            self.history_tree.heading(key, text=title)
            self.history_tree.column(key, width=width)
        scroll = ttk.Scrollbar(holder, command=self.history_tree.yview)
        scroll.pack(side='right', fill='y')
        self.history_tree.configure(yscrollcommand=scroll.set)
        self.history_tree.pack(fill='both', expand=True)
        self.history_tree.bind('<<TreeviewSelect>>', self.history_selected)
        bar = ttk.Frame(page)
        bar.pack(fill='x')
        for title, action in (('View settings', self.history_details), ('View logs', self.history_logs),
                              ('Open report', self.history_report), ('Open folder', self.history_folder),
                              ('Compare two selected runs', self.compare_runs)):
            ttk.Button(bar, text=title, command=action).pack(side='left', padx=3)
        ttk.Label(page, text='Cmd/Ctrl-click two runs to compare. A completed desktop session means the window closed; inspect its internal reports for operation outcomes.', wraplength=790).pack(anchor='w', pady=8)

    def refresh_history(self):
        records = self.history.list()
        self.records = {r['id']: r for r in records}
        selected = set(self.history_tree.selection())
        self.history_tree.delete(*self.history_tree.get_children())
        for record in records:
            if self.facility_filter.get() not in ('All', record['facility']):
                continue
            if self.status_filter.get() not in ('All', record['status']):
                continue
            duration = record.get('duration_seconds', '')
            self.history_tree.insert('', 'end', iid=record['id'], values=(record['name'], record['status'], record['started_at'][:19], duration, record.get('exit_code')))
            if record['id'] in selected:
                self.history_tree.selection_add(record['id'])
        active = next((r for r in records if r['status'] in ACTIVE), None)
        if active:
            self.cancel_button.configure(state='normal' if active['cancellable'] else 'disabled')
            if not self.last_active:
                self.progress.start(15)
                self.watch_log(active)
            self.status.set('Active: ' + active['name'] + (' — close its window when finished' if not active['cancellable'] else ''))
        else:
            self.progress.stop()
            self.cancel_button.configure(state='disabled')
            if self.last_active:
                finished = self.records.get(self.last_active['id'], self.last_active)
                self.status.set(f"{finished['name']}: {finished['status']}. Open its log/report for details.")
        self.last_active = active
        for section in self.facility_widgets:
            self.update_facility(section)
        if self.history.warnings:
            self.status.set('; '.join(self.history.warnings))

    def chosen(self):
        return [self.records[key] for key in self.history_tree.selection() if key in self.records]

    def history_selected(self, _event=None):
        records = self.chosen()
        if records:
            self.watch_log(records[0])

    def history_details(self):
        if self.chosen():
            self.details('Run settings and traceability', json.dumps(self.chosen()[0], indent=2, ensure_ascii=False))

    def history_logs(self):
        if self.chosen():
            self.watch_log(self.chosen()[0])

    def history_folder(self):
        if self.chosen():
            self.open_path(self.chosen()[0]['folder'])

    def history_report(self):
        if self.chosen():
            candidates = discover_outputs(self.chosen()[0])
            candidates = [p for p in candidates if p.name not in ('run.json', 'preferences.json')]
            if candidates:
                self.open_path(candidates[0])
            else:
                self.history_folder()

    def compare_runs(self):
        records = self.chosen()
        if len(records) != 2:
            messagebox.showinfo('Select two runs', 'Cmd/Ctrl-click exactly two history rows.', parent=self.window)
            return
        self.async_work(lambda: compare(*records, self.history.base / 'comparisons'), self.open_path)

    def watch_log(self, record):
        self.log_record = record
        self.log_offset = 0
        self.set_text(self.log, f"Run {record['id']} — {record['name']}\nFolder: {record['folder']}\n\n")
        self.read_log()

    def read_log(self):
        if not self.log_record:
            return
        path = Path(self.log_record['folder']) / 'console.log'
        if not path.is_file():
            return
        try:
            with path.open('rb') as handle:
                handle.seek(self.log_offset)
                data = handle.read(65536)
                # Avoid splitting a Unicode code point or log line between reads.
                end = data.rfind(b'\n')
                if end >= 0:
                    data = data[:end + 1]
                    self.log_offset += len(data)
                else:
                    return
            if data:
                self.log.configure(state='normal')
                self.log.insert('end', data.decode('utf-8', errors='replace'))
                # Bound the live widget, retaining the full persisted log on disk.
                lines = int(self.log.index('end-1c').split('.')[0])
                if lines > 3000:
                    self.log.delete('1.0', f'{lines - 2500}.0')
                self.log.see('end')
                self.log.configure(state='disabled')
        except OSError:
            pass

    def open_log_folder(self):
        if self.log_record:
            self.open_path(self.log_record['folder'])
        else:
            self.open_path(self.history.base)

    def cancel(self):
        if not self.last_active:
            return
        if self.last_active['execution'] == 'desktop':
            if not messagebox.askyesno('Close annotation window?', 'Save your annotation work first. Cancel will close the launched window.', parent=self.window):
                return
        self.history.cancel(self.last_active)
        self.status.set('Cancellation requested. Waiting for the process to stop…')

    def details(self, title, text):
        window = tk.Toplevel(self.window)
        window.title(title)
        window.geometry('900x580')
        widget = self.textbox(window)
        self.set_text(widget, text)

    def open_path(self, path):
        path = Path(path).expanduser().resolve()
        if not path.exists():
            messagebox.showerror('File unavailable', str(path), parent=self.window)
            return
        try:
            if sys.platform == 'darwin':
                subprocess.Popen(['open', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif os.name == 'nt':
                os.startfile(str(path))
            elif shutil.which('xdg-open'):
                subprocess.Popen(['xdg-open', str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                messagebox.showinfo('Open manually', str(path), parent=self.window)
        except OSError as exc:
            messagebox.showerror('Unable to open', str(exc), parent=self.window)

    def poll(self):
        if self.closed:
            return
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == 'callback':
                    callback, result = value
                    callback(result)
                elif kind == 'error':
                    self.pending = False
                    self.checking = False
                    self.refresh_button.configure(state='normal')
                    self.status.set(value)
                    messagebox.showerror('Action did not complete', value, parent=self.window)
        except queue.Empty:
            pass
        # Reap local supervisor handles, including detached runs completed after startup.
        self.child_handles = [process for process in self.child_handles if process.poll() is None]
        self.refresh_history()
        self.read_log()
        self.window.after(500, self.poll)

    def close(self):
        if self.pending:
            messagebox.showinfo('Preparing run', 'Wait until run preparation finishes before closing.', parent=self.window)
            return
        if self.last_active:
            if not messagebox.askyesno('Leave run active?', 'The run and its log recording will continue after closing this console. Reopen to inspect or cancel it. Close the console?', parent=self.window):
                return
        self.closed = True
        self.window.destroy()


def launch(root, core_only=False):
    """Launch the preserved console, optionally exposing only CORE-owned facilities."""
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        raise SystemExit('A graphical desktop is required. Use --check for headless inspection. '
                         'On macOS run from your local VS Code terminal.') from exc
    Console(window, root, core_only=core_only)
    window.mainloop()
