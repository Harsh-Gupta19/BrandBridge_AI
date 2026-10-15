"""Model execution, judged retrieval, comparisons and saved candidate forms for an opened dataset."""
from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any
from uuid import uuid4

from .presentation import field, table, text, show, name_of, metrics_summary


class ModelViews:
    """Use model capabilities and internal selected IDs while keeping normal actions form based."""

    def __init__(self, views: Any):
        """Build task-specific model controls and readable saved run/configuration tables."""
        self.views,self.app,self.dataset=views,views.app,views.identifier
        self.preview=None;self.preview_args=None
        self.run_page();self.results_page();self.saved_page()

    def run_page(self) -> None:
        """Keep classification and embedding execution separate, with explicit input scope and partition."""
        from .models import CATALOGUE
        page=self.views.pages['Run Models']
        ttk.Label(page,text='Pretrained inference only. mDeBERTa reads captions directly; it does not consume BGE/E5/Qwen vectors. No training/deployment is implemented.').pack(anchor='w')
        self.versions={'Working dataset':None,**self.views.choices('release')}
        self.version=field(page,'Dataset version','Working dataset',list(self.versions))
        self.synthetic=field(page,'Working synthetic caption','None',['None',*self.views.synthetic_choices])
        self.partition=field(page,'Partition (fixed version)','development',('train','development','test'))
        self.model_choices={spec['id']:key for key,spec in CATALOGUE.items()}
        self.model=field(page,'Model',next(iter(self.model_choices)),list(self.model_choices))
        self.fields=field(page,'Input fields','caption',('caption','bio','caption + bio'))
        self.config_choices={'New settings':None,**self.views.choices('saved_configuration'),**self.views.choices('candidate')}
        self.config_payloads={r['id']:r['payload'] for r in [*self.views.rows('saved_configuration'),*self.views.rows('candidate')]}
        for row in self.views.document['snapshot']['embeddings']:
            config=row.get('configuration')
            if not config:continue
            config=dict(config,model_id=config.get('model_id',config.get('settings',{}).get('model_id','Unknown')))
            key='copied:'+config['fingerprint']
            self.config_choices[f"Copied {config['model_id']} · {config['dimensions']}d · {config['revision'][:8]}"]=key
            self.config_payloads[key]={'model_id':config['model_id'],'revision':config['revision'],'configuration':config,'input_fields':['caption']}
        self.configuration=field(page,'Saved configuration','New settings',list(self.config_choices))
        ttk.Button(page,text='Load selected saved settings',command=self.load_settings).pack(anchor='w')
        self.revision=field(page,'Model revision (cached)','main');self.device=field(page,'Runtime device','cpu',('cpu','mps','cuda'))
        self.width=field(page,'Output dimensions (native if blank)','');self.chunk_tokens=field(page,'Embedding chunk token budget','480')
        self.topic=field(page,'Topic threshold','0.5');self.purpose=field(page,'Purpose threshold','0.5')
        self.run_name=field(page,'Run name','Baseline');self.notes=field(page,'Run notes','')
        row=ttk.Frame(page);row.pack(fill='x')
        ttk.Button(row,text='Preview inputs / coverage',command=self.preview_run).pack(side='left')
        self.run_button=ttk.Button(row,text='Generate / reuse embeddings',command=self.run);self.run_button.pack(side='left',padx=8)
        self.model.trace_add('write',lambda *args:self.run_button.configure(text='Run classification' if self.model_choices.get(self.model.get())=='mdeberta' else 'Generate / reuse embeddings'))
        self.run_report=text(page,6)
        ttk.Button(page,text='Export classification notebook for Colab',command=self.export_colab).pack(anchor='w')
        ttk.Button(page,text='Import returned Colab classification ZIP',command=self.import_colab).pack(anchor='w')

    def arguments(self) -> dict[str,Any]:
        """Validate model capabilities and capture every visible execution setting."""
        from .models import CATALOGUE
        key=self.model_choices[self.model.get()];spec=CATALOGUE[key]
        fields=['caption','bio'] if self.fields.get()=='caption + bio' else [self.fields.get()]
        if any(f not in spec['inputs'] for f in fields):raise ValueError('This model does not support those input fields')
        version=self.versions[self.version.get()]
        if version and self.synthetic.get()!='None':raise ValueError('A fixed version already freezes its selected synthetic captions; choose None here')
        if key=='mdeberta' and not version:raise ValueError('Save/select a fixed dataset version before classification')
        if version and fields!=['caption']:raise ValueError('Fixed versions currently freeze caption inputs only')
        args={'collection':self.dataset,'model':key,'fields':fields,'revision':self.revision.get().strip(),
              'device':self.device.get(),'release_id':version,'partition':self.partition.get(),
              'name':self.run_name.get().strip(),'notes':self.notes.get(),
              'thresholds':(float(self.topic.get()),float(self.purpose.get())),
              'dimensions':int(self.width.get()) if self.width.get().strip() else None,
              'synthetic_ids':[self.views.synthetic_choices[self.synthetic.get()]] if self.synthetic.get()!='None' else [],
              'chunk_tokens':int(self.chunk_tokens.get()),'saved':self.config_choices[self.configuration.get()]}
        if args['saved']:
            saved=self.config_payloads[args['saved']];config=saved['configuration'];settings=config.get('settings',{})
            if (saved['model_id']!=spec['id'] or saved['revision']!=args['revision'] or saved['input_fields']!=fields
                or (key=='mdeberta' and config['thresholds']!=dict(zip(('Topic','Purpose'),args['thresholds'])))
                or (settings and (settings['dimensions']!=args['dimensions'] or settings['chunk_tokens']!=args['chunk_tokens']))):
                raise ValueError('Settings differ from the saved configuration. Load its settings or choose New settings for an experiment.')
        if not args['name'] or not args['revision']:raise ValueError('Run name and model revision are required')
        if any(not 0<=v<=1 for v in args['thresholds']):raise ValueError('Thresholds must be between zero and one')
        return args

    def load_settings(self) -> None:
        """Populate form fields from an immutable saved configuration without loading weights."""
        selected=self.config_choices[self.configuration.get()]
        if not selected:return
        p=self.config_payloads[selected];c=p['configuration'];settings=c.get('settings',{})
        model_id=p['model_id']
        if model_id not in self.model_choices:messagebox.showerror('Unsupported adapter','This manifest needs an adapter not installed here.');return
        self.model.set(model_id);self.revision.set(p['revision']);self.fields.set(' + '.join(p['input_fields']))
        self.width.set(str(settings.get('dimensions','')));self.chunk_tokens.set(str(settings.get('chunk_tokens',480)))
        thresholds=c.get('thresholds',{});self.topic.set(str(thresholds.get('Topic',.5)));self.purpose.set(str(thresholds.get('Purpose',.5)))
        show(self.run_report,'Saved settings loaded. Preview before running. Weights are not part of this configuration manifest.')

    def preview_run(self) -> None:
        """Preview exact scope, masks and reusable vector results with no encoder load."""
        try:args=self.arguments()
        except (ValueError,KeyError) as exc:messagebox.showerror('Model settings',str(exc));return
        from . import models,releases
        def preview(store: Any) -> dict[str,Any]:
            """Resolve version-bound text and exact selected settings on the research worker."""
            texts=models.execution_texts(store,self.dataset,args['fields'],synthetic_ids=args['synthetic_ids'],release_id=args['release_id'],partition=args['partition'])
            settings=None
            if args['saved']:
                settings=self.config_payloads[args['saved']]['configuration'].get('settings')
            available={}
            if settings:
                from .vectors import verify
                for row in models.embeddings(store,self.dataset):
                    if row.get('configuration') and row['configuration'].get('settings')==settings:
                        available.setdefault(row['job']['source_key'],[]).append(row)
            reusable=sum(any(not verify(r['job'],r['configuration'],r['chunks'],value) for r in available.get(key,[])) for key,value in texts.items()) if settings else None
            coverage=None
            if args['release_id']:
                version=releases.load(store,self.dataset,args['release_id'])['payload']
                document=releases.inputs(store,self.dataset,args['release_id'],args['partition'])
                ids={p['post_id'] for p in document['posts']}
                coverage={dim:sum(r['post_id'] in ids and r['dimension']==dim for r in version['reference']['labels']) for dim in ('Topic','Purpose')}
            possible=len(document['posts']) if args['release_id'] else sum(len(store.load(self.dataset)['snapshot']['entities'][{'caption':'posts','bio':'creators'}[f]]) for f in args['fields'])
            return {'inputs':len(texts),'excluded_empty_inputs':possible-len(texts),'coverage':coverage,'reusable_exact_results':reusable,
                'note':'Exact reuse is determined after resolving runtime configuration' if settings is None else 'Exact saved configuration/source/chunk verification',
                'model':models.catalogue()['models'][args['model']], 'partition':args['partition'] if args['release_id'] else 'Not applicable: working dataset',
                'scope':'Fixed dataset version' if args['release_id'] else 'Working dataset',
                'source_hash':store.load(self.dataset)['source_hash']}
        self.app.research(preview,lambda result:self.previewed(result,args))

    def previewed(self, result: dict[str,Any], args: dict[str,Any]) -> None:
        """Show actual counts/coverage and metadata; success here is not model evaluation."""
        self.preview_args=args;self.preview=result
        spec=result['model']
        lines=[f"Inputs: {result['inputs']} nonempty; excluded empty: {result.get('excluded_empty_inputs',0)}",
            f"Scope: {result['scope']} · partition: {result['partition']}",f"Reference coverage: {result['coverage'] or 'Not applicable to this working selection'}",
            f"Exact-compatible reusable results: {result['reusable_exact_results'] if result['reusable_exact_results'] is not None else 'Resolved at execution'}",
            f"Model: {spec['id']}",f"Task: {spec['task']} · supported inputs: {', '.join(spec['inputs'])}",
            f"Dimensions / outputs: {spec.get('dimensions',spec.get('outputs'))}",f"Requested revision: {args['revision']}",
            f"Cached revisions: {', '.join(spec['cached_revisions']) or 'None detected'}",f"Dependencies: {spec['dependencies']}",
            f"Code: {spec['code']}",spec['cache_note'],result['note']]
        show(self.run_report,'\n'.join(lines))

    def run(self) -> None:
        """Launch only a reviewed unchanged selection; Test always requires a deliberate confirmation."""
        try:
            args=self.arguments()
            if not self.preview or args!=self.preview_args:raise ValueError('Preview these exact model settings before running')
        except (ValueError,KeyError) as exc:messagebox.showerror('Preview required',str(exc));return
        if args['partition']=='test' and args['release_id'] and not messagebox.askyesno('Final Test inputs','Run on held-out Test inputs? Use Development for model/threshold selection. This access will be recorded.'):return
        from . import models
        from .datasets import Datasets
        operator=self.app.operator.get();directory=self.app.output/('classification-'+uuid4().hex)
        def execute(store: Any) -> Any:
            """Reuse research-only model services and append readable run metadata after completion."""
            if args['partition']=='test' and args['release_id']:
                store.add(self.dataset,'test_use',{'action':'explicit test inference','release':args['release_id'],'model':args['model'],'request':uuid4().hex},operator)
            if args['model']=='mdeberta':
                if args['saved']:
                    from .releases import load
                    config=self.config_payloads[args['saved']]['configuration']
                    if config['descriptions']!=load(store,self.dataset,args['release_id'])['payload']['label_descriptions']:
                        raise ValueError('Saved label descriptions are incompatible with this fixed version')
                row=models.classify(store,self.dataset,args['release_id'],args['partition'],operator,directory,
                    device=args['device'],revision=args['revision'],thresholds=args['thresholds'],cancel=self.app.cancel,
                    progress=lambda message:self.app.events.put(('progress',message)))
            else:
                expected=self.config_payloads[args['saved']]['configuration'].get('settings') if args['saved'] else None
                row=models.generate_embeddings(store,self.dataset,args['model'],args['fields'],operator,args['revision'],
                    device=args['device'],dimensions=args['dimensions'],chunk_tokens=args['chunk_tokens'],
                    synthetic_ids=args['synthetic_ids'],release_id=args['release_id'],partition=args['partition'] if args['release_id'] else None,
                    cancel=self.app.cancel,expected_settings=expected,
                    progress=lambda message:self.app.events.put(('progress',message)))
            Datasets(store).label(self.dataset,row['id'],args['name'],args['notes'],operator)
            return row
        self.app.research(execute,lambda r:self.app.refresh_open())

    def export_colab(self) -> None:
        """Export a fixed classification selection without reference answers or database credentials."""
        from .classification_portable import export
        try:
            args=self.arguments()
            if args['model']!='mdeberta':raise ValueError('Choose mDeBERTa and a fixed dataset version for this notebook')
        except ValueError as exc:messagebox.showerror('Portable classification',str(exc));return
        if args['partition']=='test' and not messagebox.askyesno('Test export','Record explicit final Test input export?'):return
        directory=filedialog.asksaveasfilename(title='Choose a NEW notebook directory name')
        if not directory:return
        operator=self.app.operator.get()
        self.app.research(lambda s:export(s,self.dataset,args['release_id'],args['partition'],args['revision'],args['thresholds'],directory,operator),lambda r:show(self.run_report,r))

    def import_colab(self) -> None:
        """Validate a selected binding and returned archive before research-only prediction storage."""
        from .classification_portable import import_results
        binding=filedialog.askopenfilename(title='Select research_binding.json',filetypes=[('Binding','*.json')])
        if not binding:return
        archive=filedialog.askopenfilename(title='Select returned results ZIP',filetypes=[('ZIP','*.zip')])
        if not archive:return
        directory=self.app.output/('portable-classification-'+uuid4().hex);name=self.run_name.get();operator=self.app.operator.get()
        self.app.research(lambda s:import_results(s,self.dataset,binding,archive,str(directory),name,operator),lambda r:self.app.refresh_open())

    def results_page(self) -> None:
        """Offer actual metrics/comparisons and a separate relevance-judged retrieval workflow."""
        page=self.views.pages['Results & Comparisons']
        self.runs=table(page,('Run name','Version & split / partition','Reference','Model','Configuration','Changes vs baseline','Metrics / coverage','Notes'),5)
        self.run_rows={}
        predictions=self.views.rows('prediction')
        baseline=predictions[0]['payload']['configuration'] if predictions else None
        evaluations=self.views.rows('evaluation')
        for row in predictions:
            p=row['payload'];version=self.views.artifacts.get(p['release'])
            friendly=name_of(version,self.views.labels) if version else 'Legacy version'
            evidence=[e['payload'] for e in evaluations if row['id'] in e['payload'].get('runs',{})]
            latest=evidence[-1] if evidence else None
            metrics=latest['runs'][row['id']]['metrics'] if latest else None
            changes=[k for k,v in p['configuration'].items() if baseline and baseline.get(k)!=v]
            label=self.views.labels.get(row['id'],{})
            self.run_rows[row['id']]=row
            self.runs.insert('','end',iid=row['id'],values=(name_of(row,self.views.labels),friendly+' / '+p['partition'],name_of(self.views.artifacts[version['payload']['reference_id']],self.views.labels) if version and version['payload']['reference_id'] in self.views.artifacts else 'Frozen legacy reference',p['configuration']['model'],
                str(p['configuration']['thresholds']),', '.join(changes) or 'Baseline',
                '; '.join(f"{d} F1={v['micro']['f1']:.3f}" for d,v in metrics.items())+f"; common dimensions={len(latest['evaluated_intersection'])}" if metrics else 'Not evaluated',label.get('notes','')))
        row=ttk.Frame(page);row.pack(fill='x')
        ttk.Button(row,text='Evaluate / compare selected runs',command=self.compare).pack(side='left')
        ttk.Button(row,text='Inspect selected predictions / scores',command=self.inspect_run).pack(side='left',padx=6)
        self.result_name=field(page,'Run label','Threshold experiment');self.result_notes=field(page,'Notes','')
        ttk.Button(page,text='Save label / notes',command=self.label_run).pack(anchor='w')
        self.derived_topic=field(page,'Derived Topic threshold','0.6');self.derived_purpose=field(page,'Derived Purpose threshold','0.6')
        ttk.Button(page,text='Create derived Development run from scores',command=self.derive).pack(anchor='w')
        self.metrics=text(page,6)
        self.retrieval_runs=table(page,('Retrieval run','Version / partition','Precision','Judgment coverage','Recall','nDCG'),3)
        self.retrieval_evaluations={}
        retrieval_rows={r['id']:r for r in self.views.rows('retrieval_run')}
        for evidence in self.views.rows('retrieval_evaluation'):
            ep=evidence['payload'];m=ep['metrics'];source=retrieval_rows.get(ep['run'])
            if source:
                self.retrieval_evaluations[evidence['id']]=evidence
                self.retrieval_runs.insert('','end',iid=evidence['id'],values=(name_of(source,self.views.labels),ep['partition'] or 'Working dataset',m['precision_at_effective_k'],m['judgment_coverage'],m['recall_at_effective_k'],m['ndcg_at_k']))
        ttk.Button(page,text='Compare selected retrieval evaluations',command=self.compare_retrieval).pack(anchor='w')
        ttk.Button(page,text='Open retrieval and relevance judgments',command=self.retrieval).pack(anchor='w')

    def compare_retrieval(self) -> None:
        """Block incompatible retrieval judgments/scopes using the dataset comparison service."""
        from .datasets import Datasets
        identifiers=list(self.retrieval_runs.selection());operator=self.app.operator.get()
        self.app.research(lambda s:Datasets(s).compare_retrieval(self.dataset,identifiers,operator),lambda r:show(self.metrics,r['payload']))

    def selected_run(self) -> str:
        """Require one selected run for inspect/save/threshold actions."""
        selected=self.runs.selection()
        if len(selected)!=1:raise ValueError('Select one classification run')
        return selected[0]

    def compare(self) -> None:
        """Use existing evaluation metrics and explicit Test audit for compatible selected runs."""
        selected=list(self.runs.selection())
        if not selected:messagebox.showinfo('Select runs','Select one run to evaluate or multiple runs to compare.');return
        final=any(self.run_rows[i]['payload']['partition']=='test' for i in selected)
        if final and not messagebox.askyesno('Final Test evaluation','Record an explicit final Test evaluation? Do not use Test to select thresholds.'):return
        self.app.operation('compare_runs',{'collection':self.dataset,'run_ids':selected,'operator':self.app.operator.get(),'final_test':final},self.compared)

    def compared(self, row: dict[str,Any]) -> None:
        """Show per-dimension/per-label metrics, errors, sample coverage and common intersection."""
        self.latest_evaluation=row
        if row['id'] not in self.views.artifacts:self.views.document['additions'].append(row)
        self.views.artifacts[row['id']]=row
        names={i:name_of(r,self.views.labels) for i,r in self.run_rows.items()}
        show(self.metrics,metrics_summary(row['payload'],names))
        for identifier,result in row['payload']['runs'].items():
            message='; '.join(f"{d} F1={v['micro']['f1']:.3f}" for d,v in result['metrics'].items())
            self.runs.set(identifier,'Metrics / coverage',message+f"; common dimensions={len(row['payload']['evaluated_intersection'])}")
        for widget in self.views.pages['Saved Models & Configurations'].winfo_children():widget.destroy()
        self.saved_page()

    def inspect_run(self) -> None:
        """Inspect saved scores and thresholds without running a model again."""
        try:
            payload=self.run_rows[self.selected_run()]['payload']
            lines=[f"Model: {payload['configuration']['model']}",f"Revision: {payload['configuration']['revision']}",f"Thresholds: {payload['configuration']['thresholds']}"]
            for prediction in payload['result']['predictions'][:20]:
                lines.append('')
                for dimension,scores in prediction['scores'].items():
                    top=sorted(scores.items(),key=lambda pair:-pair[1])[:5]
                    lines.append(f"{dimension}: selected {', '.join(prediction['labels'][dimension]) or 'none'}")
                    lines.append('Top scores: '+', '.join(f'{label}={score:.3f}' for label,score in top))
            lines.append('First 20 prediction summaries shown. Full scores remain in saved run artifacts.')
            show(self.metrics,'\n'.join(lines))
        except ValueError as exc:messagebox.showinfo('Select run',str(exc))

    def label_run(self) -> None:
        """Append human-readable labels such as Baseline or Candidate without overwriting runs."""
        from .datasets import Datasets
        try:identifier=self.selected_run()
        except ValueError as exc:messagebox.showinfo('Select run',str(exc));return
        name,notes,operator=self.result_name.get(),self.result_notes.get(),self.app.operator.get()
        self.app.research(lambda s:Datasets(s).label(self.dataset,identifier,name,notes,operator),lambda r:self.app.refresh_open())

    def derive(self) -> None:
        """Re-threshold Development scores through an append-only derived configuration service."""
        try:identifier=self.selected_run();thresholds={'Topic':float(self.derived_topic.get()),'Purpose':float(self.derived_purpose.get())}
        except ValueError as exc:messagebox.showerror('Threshold experiment',str(exc));return
        self.app.operation('rethreshold',{'collection':self.dataset,'run_id':identifier,'thresholds':thresholds,
            'name':self.result_name.get(),'operator':self.app.operator.get()},lambda r:self.app.refresh_open())

    def saved_page(self) -> None:
        """Save pretrained configurations or evidence-backed candidates and export truthful manifests."""
        page=self.views.pages['Saved Models & Configurations']
        ttk.Label(page,text='Saving settings does not train weights. Training and deployment are future extensions. Manifests require external model/tokenizer weights.').pack(anchor='w')
        eligible=[*self.views.rows('prediction'),*[r for r in self.views.rows('model_run') if r['payload'].get('configuration')]]
        self.save_runs={f"{name_of(r,self.views.labels)} · {i+1}":r['id'] for i,r in enumerate(eligible)}
        self.save_run=field(page,'Completed run',next(iter(self.save_runs),''),list(self.save_runs))
        self.evidence_choices={'None':None,**self.views.choices('evaluation'),**self.views.choices('retrieval_evaluation')}
        self.evidence=field(page,'Evaluation evidence','None',list(self.evidence_choices))
        self.saved_name=field(page,'Configuration / candidate name','Baseline configuration');self.saved_notes=field(page,'Notes','')
        row=ttk.Frame(page);row.pack(fill='x')
        ttk.Button(row,text='Save Configuration',command=lambda:self.save(False)).pack(side='left')
        ttk.Button(row,text='Mark as Candidate',command=lambda:self.save(True)).pack(side='left',padx=8)
        self.saved=table(page,('Name','Kind','Model','Revision','Weights','Self-contained'),5)
        for row in [*self.views.rows('saved_configuration'),*self.views.rows('candidate')]:
            p=row['payload'];self.saved.insert('','end',iid=row['id'],values=(p['name'],row['kind'],p['model_id'],p['revision'],'Pretrained external','No'))
        self.saved_report=text(page,5)
        self.saved.bind('<<TreeviewSelect>>',lambda e:show(self.saved_report,self.views.artifacts[self.saved.selection()[0]]['payload']) if self.saved.selection() else None)
        ttk.Button(page,text='Export selected configuration manifest',command=self.export).pack(anchor='w')
        ttk.Button(page,text='Import configuration manifest',command=self.import_manifest).pack(anchor='w')

    def save(self, candidate: bool) -> None:
        """Validate a selected run/evidence pair before saving a named reusable configuration."""
        if not self.save_run.get():messagebox.showinfo('No runs','Complete a model run first.');return
        self.app.operation('save_configuration',{'collection':self.dataset,'run_id':self.save_runs[self.save_run.get()],
            'name':self.saved_name.get(),'notes':self.saved_notes.get(),'operator':self.app.operator.get(),
            'evaluation_id':self.evidence_choices[self.evidence.get()],'candidate':candidate},lambda r:self.app.refresh_open())

    def export(self) -> None:
        """Export a new manifest file with hashes and external-dependency caveats."""
        selected=self.saved.selection()
        if len(selected)!=1:return
        path=filedialog.asksaveasfilename(defaultextension='.json',parent=self.app.root)
        if path:self.app.operation('candidate_export',{'collection':self.dataset,'identifier':selected[0],'path':path},lambda r:messagebox.showinfo('Manifest exported',str(r)))

    def import_manifest(self) -> None:
        """Import settings for reuse, without transferring benchmark ownership or trained-weight claims."""
        path=filedialog.askopenfilename(filetypes=[('Configuration manifest','*.json')],parent=self.app.root)
        if path:self.app.operation('candidate_import',{'collection':self.dataset,'path':path,'operator':self.app.operator.get()},lambda r:self.app.refresh_open())

    def retrieval(self) -> None:
        """Provide form-based compatible query encoding and a relevance judgment table."""
        from .retrieval_view import RetrievalView
        RetrievalView(self)
