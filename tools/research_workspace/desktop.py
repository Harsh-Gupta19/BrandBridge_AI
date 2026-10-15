"""Two-workspace desktop shell for preserved CORE tools and named RESEARCH datasets."""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

from .connections import Connections
from .operations import execute
from .presentation import field, table, text, show, summary


class Desktop:
    """Keep identifiers internal and execute long operations on one owned worker at a time."""

    def __init__(self, root: tk.Tk, connections: str | None = None, output: str | None = None):
        """Construct explicit CORE and RESEARCH entrances without contacting either database."""
        self.root,self.connection_file=root,connections
        self.output=Path(output or '.local/research/runs')
        self.events: queue.Queue = queue.Queue(); self.cancel=threading.Event(); self.busy=False
        self.dataset: dict[str,Any] | None=None; self.dataset_rows={}; self.task_rows={}; self.preview=None
        self.preview_request=None; self.pending_name=''; self.catalogue={}
        root.title('BrandBridge · CORE and RESEARCH'); root.geometry('1300x930'); root.minsize(1050,800)
        root.protocol('WM_DELETE_WINDOW',self.close)
        bar=ttk.Frame(root,padding=8);bar.pack(fill='x')
        ttk.Label(bar,text='BrandBridge Console',font=('',18,'bold')).pack(side='left')
        ttk.Button(bar,text='Settings / Advanced',command=self.advanced).pack(side='right')

        self.workspaces=ttk.Notebook(root);self.workspaces.pack(fill='both',expand=True,padx=8,pady=(0,8))
        self.core_workspace=ttk.Frame(self.workspaces,padding=16)
        self.research_workspace=ttk.Frame(self.workspaces,padding=8)
        self.workspaces.add(self.core_workspace,text='CORE — Data & Facilities')
        self.workspaces.add(self.research_workspace,text='RESEARCH — Datasets & Experiments')
        self.core_page()

        self.operator=field(self.research_workspace,'Researcher / reviewer','mohit_gupta')
        self.context=ttk.Label(self.research_workspace,text='Choose a research dataset. CORE is read only; research changes stay in RESEARCH.',padding=8)
        self.context.pack(fill='x')
        self.sections=ttk.Notebook(self.research_workspace);self.sections.pack(fill='both',expand=True)
        self.create=ttk.Frame(self.sections,padding=8);self.mine=ttk.Frame(self.sections,padding=8);self.global_models=ttk.Frame(self.sections,padding=8)
        for page,title in ((self.create,'Create Research Dataset'),(self.mine,'My Research Datasets'),(self.global_models,'Models & Results')):
            self.sections.add(page,text=title)
        self.create_page();self.dataset_list_page();self.models_page()
        footer=ttk.Frame(self.research_workspace,padding=8);footer.pack(fill='x')
        self.status=tk.StringVar(value='Ready — existing collections appear under My Research Datasets.')
        ttk.Label(footer,textvariable=self.status).pack(side='left',fill='x',expand=True)
        ttk.Button(footer,text='Cancel safely',command=self.cancel.set).pack(side='right')
        self.progress=ttk.Progressbar(self.research_workspace,mode='indeterminate');self.progress.pack(fill='x')
        self.logs=[];root.after(100,self.poll)

    def core_page(self) -> None:
        """Present the existing application tools as the explicit CORE workspace entrance."""
        ttk.Label(self.core_workspace,text='CORE — Existing application data and facilities',
                  font=('',16,'bold')).pack(anchor='w',pady=(4,8))
        ttk.Label(self.core_workspace,wraplength=980,justify='left',
                  text='Open the preserved CORE development console for data ingestion, CORE annotation, '
                       'embedding generation and search, mDeBERTa classification, dataset preparation, '
                       'portable workflows, run history and reports. Each facility states whether it reads '
                       'or writes CORE before you run it.').pack(anchor='w',pady=(0,12))
        ttk.Button(self.core_workspace,text='Open CORE Data & Facilities',
                   command=self.open_core_console).pack(anchor='w',ipadx=18,ipady=10)
        ttk.Separator(self.core_workspace).pack(fill='x',pady=18)
        ttk.Label(self.core_workspace,text='Available CORE facilities',font=('',13,'bold')).pack(anchor='w')
        ttk.Label(self.core_workspace,justify='left',wraplength=980,
                  text='• Bulk data ingestion\n• Annotation tasks and policy-based review\n'
                       '• Embedding generation, status, retrieval and relevance evaluation\n'
                       '• Caption classification with mDeBERTa\n• Dataset/reference/split preparation\n'
                       '• Portable inference, run history, reports and model code inspection').pack(anchor='w',pady=8)
        ttk.Label(self.core_workspace,foreground='#8a4b14',wraplength=980,justify='left',
                  text='CORE facilities retain the application’s existing DATABASE_URL behavior. '
                       'The RESEARCH workspace uses the separate named CORE and RESEARCH connections; '
                       'its extraction reads CORE without writing back.').pack(anchor='w',pady=8)
        ttk.Button(self.core_workspace,text='Go to RESEARCH Datasets & Experiments',
                   command=lambda:self.workspaces.select(self.research_workspace)).pack(anchor='w',pady=(12,0))

    def launch_process(self, module: str, *arguments: str) -> None:
        """Launch a preserved tool in a fresh process with the current secure environment."""
        command=[sys.executable,'-m',module,*arguments]
        if module=='tools.research_workspace' and self.connection_file:
            command.extend(['--connections',self.connection_file])
        subprocess.Popen(command,cwd=Path(__file__).resolve().parents[2])

    def open_core_console(self) -> None:
        """Open the preserved facility console filtered to CORE-owned tools."""
        self.launch_process('tools.brandbridge_console','--core')

    def async_call(self, work: Callable[[],Any], done: Callable[[Any],None], target: str) -> None:
        """Capture work on the main thread, then deliver results/errors without touching Tk in workers."""
        if self.busy:
            messagebox.showinfo('Operation active','Wait for the current operation or request safe cancellation.',parent=self.root);return
        self.busy=True;self.cancel.clear();self.progress.start();self.status.set(target)
        def worker() -> None:
            """Own all operation-local connections and report completion through a queue."""
            try:self.events.put(('done',(done,work())))
            except Exception as exc:self.events.put(('error',str(exc) if isinstance(exc,(ValueError,InterruptedError)) else f'{type(exc).__name__}: operation failed. Check Settings / Advanced connections.'))
        threading.Thread(target=worker,daemon=True).start()

    def operation(self, action: str, args: dict[str,Any], done: Callable[[Any],None]) -> None:
        """Invoke the same routed service used by CLI/tests, with captured immutable UI values."""
        self.async_call(lambda:execute(action,args,Connections(self.connection_file),self.cancel,
            lambda line:self.events.put(('progress',line))),done,
            'Reading CORE only' if action in ('tasks','task_preview','core_preview') else 'Reading/writing RESEARCH; CORE unchanged')

    def research(self, callback: Callable[[Any],Any], done: Callable[[Any],None]) -> None:
        """Resolve only RESEARCH for dataset operations, so CORE may be disconnected."""
        def worker() -> Any:
            """Dispose the operation's engine after its service call."""
            from .storage import Store
            connection=Connections(self.connection_file).get('research')
            try:return callback(Store(connection))
            finally:connection.engine.dispose()
        self.async_call(worker,done,'Reading/writing RESEARCH only; CORE not needed')

    def poll(self) -> None:
        """Process progress and completion on the Tk thread and keep the selected dataset visible."""
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='progress':self.logs.append(str(value));self.status.set(str(value))
                else:
                    self.busy=False;self.progress.stop()
                    if kind=='error':self.logs.append(value);self.status.set(value);messagebox.showerror('Could not complete operation',value,parent=self.root)
                    else:
                        callback,result=value
                        try:callback(result);self.status.set('Completed')
                        except Exception as exc:messagebox.showerror('Display error',str(exc),parent=self.root)
        except queue.Empty:pass
        self.root.after(100,self.poll)

    def create_page(self) -> None:
        """Provide task selection and supported core filters with record selection and review before copying."""
        self.source=ttk.Notebook(self.create);self.source.pack(fill='both',expand=True)
        tasks=ttk.Frame(self.source,padding=8);records=ttk.Frame(self.source,padding=8)
        self.source.add(tasks,text='From annotation task');self.source.add(records,text='From core records')
        ttk.Label(tasks,text='Copy exact task captions, policy, suggestions, reviews and history. Reads CORE; writes only RESEARCH when Create is clicked.').pack(anchor='w')
        ttk.Button(tasks,text='Show annotation tasks',command=lambda:self.operation('tasks',{},self.fill_tasks)).pack(anchor='w')
        self.tasks=table(tasks,('Task name','Policy','Items','Reviewed items','Created'),7)
        self.tasks.bind('<<TreeviewSelect>>',lambda e:self.clear_preview())
        self.filters={}
        for key,label in (('creator','Creator name / handle contains'),('account','Account handle contains'),('platform','Platform (blank = all)'),
                          ('date_from','Published from YYYY-MM-DD'),('date_to','Published to YYYY-MM-DD'),('media_type','Content format (blank = all)')):
            self.filters[key]=field(records,label)
        self.caption=field(records,'Caption availability','All',('All','Nonempty','Missing / blank'))
        self.records=table(records,('Creator','Platform','Format','Caption preview'),5)
        ttk.Label(records,text='After preview, optionally select rows. With no row selection, all matching records are copied.').pack(anchor='w')
        self.copy_name=field(self.create,'Research dataset name','My research dataset')
        self.copy_vectors=tk.BooleanVar(value=True)
        ttk.Checkbutton(self.create,text='Copy available embeddings (verify compatibility; no model loading)',variable=self.copy_vectors).pack(anchor='w')
        row=ttk.Frame(self.create);row.pack(fill='x')
        ttk.Button(row,text='Preview selected source',command=self.preview_source).pack(side='left')
        ttk.Button(row,text='Create Research Dataset',command=self.create_dataset).pack(side='left',padx=8)
        self.copy_summary=text(self.create,5)

    def clear_preview(self) -> None:
        """Discard a reviewed preview when task selection changes."""
        self.preview=None

    def fill_tasks(self, rows: list[dict[str,Any]]) -> None:
        """Populate readable task rows while retaining original IDs privately."""
        self.tasks.delete(*self.tasks.get_children());self.task_rows={}
        for index,row in enumerate(rows):
            key=str(index);self.task_rows[key]=row
            self.tasks.insert('', 'end',iid=key,values=(row['name'],row['policy'],row['items'],row['reviewed'],row['created_at']))

    def source_request(self) -> tuple[str,dict[str,Any]]:
        """Translate supported form fields into source filters, without editing JSON."""
        options={'include_embeddings':self.copy_vectors.get()}
        if self.source.index('current')==0:
            selection=self.tasks.selection()
            if len(selection)!=1:raise ValueError('Choose one annotation task')
            return 'task_preview',dict(options,task_id=self.task_rows[selection[0]]['id'])
        filters={k:v.get().strip() for k,v in self.filters.items() if v.get().strip()}
        if self.caption.get()=='Nonempty':filters['nonempty']=True
        if self.caption.get()=='Missing / blank':filters['caption_availability']='missing'
        return 'core_preview',dict(options,filters=filters)

    def preview_source(self) -> None:
        """Read a consistent source preview and show a concise summary plus selectable core rows."""
        try:action,args=self.source_request()
        except ValueError as exc:messagebox.showerror('Select source',str(exc),parent=self.root);return
        self.operation(action,args,lambda result:self.previewed(result,(action,args)))

    def previewed(self, result: dict[str,Any], request: tuple[str,dict[str,Any]]) -> None:
        """Keep the freshness hash internally and replace verbose vector/configuration dumps with counts."""
        self.preview_request=request
        self.preview=result;show(self.copy_summary,summary(result['report'])+('\n'+str(result.get('task_import')) if result.get('task_import') else ''))
        self.records.delete(*self.records.get_children());self.record_rows={}
        if self.preview_request[0]=='core_preview':
            for index,post in enumerate(result['posts']):
                key=str(index);self.record_rows[key]=post
                self.records.insert('','end',iid=key,values=(post.get('creator_name',post.get('creator_id','')),post.get('platform',''),post.get('media_type',''),post['caption'][:100]))

    def create_dataset(self) -> None:
        """Require a matching preview before starting one transactional, named dataset extraction."""
        try:
            action,args=self.source_request()
            if not self.preview or (action,args)!=self.preview_request:raise ValueError('Preview this source selection before creating the dataset')
            if not self.copy_name.get().strip():raise ValueError('Enter a readable dataset name')
            args=dict(args,name=self.copy_name.get().strip(),operator=self.operator.get(),preview_hash=self.preview['preview_hash'])
            if action=='core_preview' and self.records.selection():
                args['filters']=dict(args['filters'],post_ids=[self.record_rows[key]['id'] for key in self.records.selection()])
                # The subset needs its own freshness check; never reuse a superset hash.
                selected=dict(args['filters']);self.pending_name=args['name']
                self.operation('core_preview',{'filters':selected,'include_embeddings':self.copy_vectors.get()},
                    lambda preview:self.copy_subset(preview,selected));return
            self.operation('task_extract' if action=='task_preview' else 'extract',args,self.created)
        except ValueError as exc:messagebox.showerror('Create dataset',str(exc),parent=self.root)

    def copy_subset(self, preview: dict[str,Any], filters: dict[str,Any]) -> None:
        """Confirm exact selected record counts before the subset is copied."""
        if messagebox.askyesno('Copy selected records',summary(preview['report']),parent=self.root):
            self.operation('extract',{'filters':filters,'include_embeddings':self.copy_vectors.get(),
                'name':self.pending_name,'operator':self.operator.get(),'preview_hash':preview['preview_hash']},self.created)

    def created(self, result: dict[str,Any]) -> None:
        """Open the completed dataset and present verification; never treat a failed copy as complete."""
        self.open_dataset(result['collection'])

    def dataset_list_page(self) -> None:
        """List existing collections in place as readable datasets and open compatible completed ones."""
        self.list_holder=ttk.Frame(self.mine);self.list_holder.pack(fill='x')
        row=ttk.Frame(self.list_holder);row.pack(fill='x')
        ttk.Button(row,text='Refresh my datasets',command=lambda:self.operation('collections',{},self.fill_datasets)).pack(side='left')
        ttk.Button(row,text='Open selected dataset',command=self.open_selected).pack(side='left',padx=8)
        self.datasets=table(self.list_holder,('Dataset name','State','Created'),4)
        self.datasets.bind('<Double-1>',lambda e:self.open_selected())
        self.dataset_body=ttk.Frame(self.mine);self.dataset_body.pack(fill='both',expand=True)

    def fill_datasets(self, rows: list[dict[str,Any]]) -> None:
        """Show original names and IDs without copying, renaming or mutating old datasets."""
        self.datasets.delete(*self.datasets.get_children());self.dataset_rows={}
        for index,row in enumerate(rows):
            key=str(index);self.dataset_rows[key]=row
            self.datasets.insert('','end',iid=key,values=(row['name'],row['state'],row['created_at']))

    def open_selected(self) -> None:
        """Block incomplete attempts with an actionable message rather than hiding them."""
        selection=self.datasets.selection()
        if len(selection)!=1:return
        row=self.dataset_rows[selection[0]]
        if row['state']!='COMPLETED':messagebox.showinfo('Dataset incomplete','This copy is '+row['state']+'. Use Advanced to inspect/abandon the stopped attempt and retry.');return
        self.open_dataset(row['id'])

    def open_dataset(self, identifier: str) -> None:
        """Read research contents asynchronously, independent of core availability."""
        self.operation('dataset_open',{'collection':identifier},self.opened)

    def opened(self, document: dict[str,Any]) -> None:
        """Keep dataset context visible while constructing focused action tabs."""
        from .dataset_views import DatasetViews
        self.dataset=document
        self.context.configure(text=f"Dataset: {document['name']} · RESEARCH: {document['connection']} · Original contents preserved; additions versioned · No CORE writes")
        for child in self.dataset_body.winfo_children():child.destroy()
        self.views=DatasetViews(self,self.dataset_body,document)
        self.sections.select(self.mine)

    def refresh_open(self) -> None:
        """Refresh the selected dataset after a completed addition without losing its identity."""
        if self.dataset:self.open_dataset(self.dataset['id'])

    def models_page(self) -> None:
        """Browse installed capabilities without loading weights and direct results to an opened dataset."""
        ttk.Label(self.global_models,text='Open a dataset under My Research Datasets to run models, compare runs and save configurations.').pack(anchor='w')
        ttk.Button(self.global_models,text='Show supported models',command=lambda:self.research(lambda s:__import__('tools.research_workspace.models',fromlist=['catalogue']).catalogue(),self.show_models)).pack(anchor='w')
        ttk.Button(self.global_models,text='Run models on opened dataset',command=lambda:self.focus_dataset_tab(4)).pack(anchor='w')
        ttk.Button(self.global_models,text='Results & comparisons for opened dataset',command=lambda:self.focus_dataset_tab(5)).pack(anchor='w')
        ttk.Button(self.global_models,text='Saved models & configurations for opened dataset',command=lambda:self.focus_dataset_tab(6)).pack(anchor='w')
        self.model_table=table(self.global_models,('Model','Task','Inputs','Dimensions','Cached revisions'),8)
        self.model_details=text(self.global_models,6)
        self.model_table.bind('<<TreeviewSelect>>',self.select_model)

    def focus_dataset_tab(self, index: int) -> None:
        """Route model/results actions to the selected named dataset without exposing its ID."""
        if not self.dataset:
            messagebox.showinfo('Open dataset','Open a dataset from My Research Datasets first.');return
        self.sections.select(self.mine);self.views.tabs.select(index)

    def show_models(self, result: dict[str,Any]) -> None:
        """Render catalogue metadata and cache caveats, never a claim that weights are complete."""
        self.catalogue=result['models'];self.model_table.delete(*self.model_table.get_children())
        for key,spec in self.catalogue.items():self.model_table.insert('','end',iid=key,values=(spec['id'],spec['task'],', '.join(spec['inputs']),spec.get('dimensions','Topic/Purpose'),len(spec['cached_revisions'])))

    def select_model(self, event: Any = None) -> None:
        """Show exact adapter code/revision/settings/dependency metadata for the selected model."""
        selected=self.model_table.selection()
        if selected:show(self.model_details,self.catalogue[selected[0]])

    def advanced(self) -> None:
        """Keep connections, explicit setup, diagnostics, technical operations and legacy tools off the main path."""
        window=tk.Toplevel(self.root);window.title('Settings / Advanced')
        ttk.Label(window,text='Connections and setup never run automatically. Existing datasets are not migrated or removed.',padding=10).pack()
        ttk.Button(window,text='Check named connections',command=lambda:self.operation('connections',{},lambda r:messagebox.showinfo('Connections',str(r)))).pack(fill='x')
        ttk.Button(window,text='Set up RESEARCH schema explicitly',command=lambda:self.operation('setup',{},lambda r:messagebox.showinfo('Setup',str(r)))).pack(fill='x')
        ttk.Button(window,text='Technical research operations / portable workflows',command=lambda:self.launch_process('tools.research_workspace','gui','--advanced')).pack(fill='x')
        ttk.Button(window,text='All original development tools',command=lambda:self.launch_process('tools.brandbridge_console','--advanced')).pack(fill='x')
        report=text(window,15);show(report,'\n'.join(self.logs[-200:]) or 'No operation logs in this session.')

    def close(self) -> None:
        """Wait for safe worker completion rather than destroying a running transaction."""
        if self.busy:self.cancel.set();self.status.set('Cancellation requested; waiting for a safe checkpoint.');return
        self.root.destroy()
