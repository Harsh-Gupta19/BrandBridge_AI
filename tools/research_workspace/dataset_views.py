"""Focused dataset contents, annotation, enrichment and fixed-version forms."""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any

from .presentation import field, table, text, show, name_of, summary, scroll_page, split_summary


class DatasetViews:
    """Present one selected dataset while delegating persistence/algorithms to shared services."""

    def __init__(self, app: Any, parent: Any, document: dict[str,Any]):
        """Build seven shallow dataset tabs and retain exact artifact selections internally."""
        self.app,self.document,self.identifier=app,document,document['id']
        self.labels={r['payload']['target']:r['payload'] for r in document['additions'] if r['kind']=='display_label'}
        self.artifacts={r['id']:r for r in document['additions']}
        self.pages={};self.tabs=ttk.Notebook(parent);self.tabs.pack(fill='both',expand=True)
        for title in ('View Data','Annotations','Synthetic Additions','Versions & Splits','Run Models','Results & Comparisons','Saved Models & Configurations'):
            self.pages[title]=scroll_page(self.tabs,title)
        self.data_page();self.annotation_page();self.enrichment_page();self.versions_page()
        from .model_views import ModelViews
        self.models=ModelViews(self)

    def rows(self, kind: str) -> list[dict[str,Any]]:
        """Return compatible completed artifacts without exposing internal IDs as user input."""
        return [r for r in self.document['additions'] if r['kind']==kind and r['state']=='COMPLETED']

    def choices(self, kind: str) -> dict[str,str]:
        """Use names plus version numbers to distinguish identically named saved artifacts."""
        return {f"{name_of(r,self.labels)} · v{r['version']}":r['id'] for r in self.rows(kind)}

    def data_page(self) -> None:
        """Show original captions/source context and compatible copied/generated embedding coverage."""
        page=self.pages['View Data']
        ttk.Label(page,text=summary(self.document['report'])).pack(anchor='w')
        from .models import embeddings
        vectors=self.document['snapshot']['embeddings']
        groups={}
        for row in vectors:
            config=row.get('configuration') or {};key=(config.get('model_id','Unknown'),config.get('dimensions','?'))
            total,ready=groups.get(key,(0,0));groups[key]=(total+1,ready+int(row['reusable']))
        ttk.Label(page,text='Copied embedding coverage: '+('; '.join(f'{k[0]} ({k[1]} dimensions): {v[1]}/{v[0]} reusable' for k,v in groups.items()) or 'None available')).pack(anchor='w')
        self.data_table=table(page,('Creator','Platform','Format','Caption','Source state'),6)
        self.post_rows={}
        for index,p in enumerate(self.document['snapshot']['entities']['posts']):
            key=str(index);self.post_rows[key]=p
            self.data_table.insert('','end',iid=key,values=(p.get('creator_name',p.get('creator_id','Unknown')),p.get('platform',''),p.get('media_type',''),p['caption'][:100],
                'Missing current source' if p.get('source_missing') else 'Changed in CORE' if p.get('caption_changed') else 'Copied'))
        self.enrichment_choices={'Original data only':None,**self.choices('enrichment')}
        self.overlay=field(page,'Compare synthetic version','Original data only',list(self.enrichment_choices))
        self.data_details=text(page,6)
        self.data_table.bind('<<TreeviewSelect>>',self.inspect_post)
        ttk.Button(page,text='Export completeness CSV / JSON',command=self.export_completeness).pack(anchor='w')

    def inspect_post(self, event: Any=None) -> None:
        """Keep original NULL/blank/zero values separate from selected synthetic alternatives."""
        keys=self.data_table.selection()
        if not keys:return
        post=self.post_rows[keys[0]];identifier=self.enrichment_choices[self.overlay.get()]
        additions=self.artifacts[identifier]['payload']['values'] if identifier else []
        alternatives=[v for v in additions if v['entity_id']==post['id']]
        lines=[f"Creator: {post.get('creator_name',post.get('creator_id','Unknown'))}",f"Platform / format: {post.get('platform','Unavailable')} / {post.get('media_type','Unavailable')}",
            f"Published: {post.get('published_at') or 'Unavailable'}",'Original caption:',post['caption'] or '(No caption observed)',
            f"Observed metrics: {post.get('metrics_json') or 'Unavailable — not zero'}",
            f"Source caption changed: {bool(post.get('caption_changed'))}; current source missing: {bool(post.get('source_missing'))}"]
        lines.extend(f"Synthetic alternative: {v['field']} = {v['value']}" for v in alternatives)
        show(self.data_details,'\n'.join(lines))

    def export_completeness(self) -> None:
        """Use a chosen directory for documented completeness CSV/JSON output."""
        directory=filedialog.askdirectory(parent=self.app.root)
        if directory:self.app.operation('completeness_export',{'collection':self.identifier,'directory':directory,
            'enrichment_id':self.enrichment_choices[self.overlay.get()]},lambda r:messagebox.showinfo('Report saved',str(r)))

    def annotation_page(self) -> None:
        """Expose copied reviews/policies separately from new research review versions."""
        page=self.pages['Annotations'];snapshot=self.document['snapshot']
        ttk.Label(page,text='Imported decisions are preserved. Open the editor to create separate RESEARCH reviews; nothing is synced to CORE.').pack(anchor='w')
        self.policy_choices={f"Policy {t['label_schema'].get('version','unknown')} · {t.get('name','Imported task')}":t['label_schema'] for t in snapshot['annotations']['annotation_tasks']}
        from tools.annotation_facility import labels
        self.policy_choices.setdefault('Current policy 2.0',labels.SCHEMA)
        self.policy=field(page,'Editing policy',next(iter(self.policy_choices)),list(self.policy_choices))
        self.synthetic_choices=self.choices('synthetic_text')
        self.synthetic=field(page,'Additional synthetic caption','None',['None',*self.synthetic_choices])
        ttk.Button(page,text='Open research annotation editor',command=self.editor).pack(anchor='w')
        reviews=table(page,('Source','Reviewer','Origin','Status','Revision'),6)
        self.review_rows={}
        for index,r in enumerate(snapshot['annotations']['annotation_decisions']):
            key=str(index);self.review_rows[key]=r
            reviews.insert('','end',iid=key,values=(r['item_id'],r['reviewer'],r['origin'],r['status'],r['revision']))
        self.annotation_report=text(page,8)
        show(self.annotation_report,{'copied_policy_coverage':self.document['inspection'].get('annotation_coverage'),
            'new_research_reviews':len(self.rows('annotation')),'guides_and_limitations':snapshot['guides']})
        reviews.bind('<<TreeviewSelect>>',lambda e:show(self.annotation_report,self.review_rows[reviews.selection()[0]]) if reviews.selection() else None)

    def editor(self) -> None:
        """Load the existing research editor adapter off-thread and render it on the Tk thread."""
        from .annotations import ResearchEditorStore
        policy=self.policy_choices[self.policy.get()];reviewer=self.app.operator.get()
        synthetic_ids=[self.synthetic_choices[self.synthetic.get()]] if self.synthetic.get()!='None' else []
        self.app.research(lambda store:ResearchEditorStore(store,self.identifier,reviewer,policy,synthetic_ids),self.show_editor)

    def show_editor(self, store: Any) -> None:
        """Reuse the existing editor, including its visible workspace and explicit save actions."""
        from tools.annotation_facility.editor import App
        window=tk.Toplevel(self.app.root);App(window,store);window.title(store.workspace_label)

    def enrichment_page(self) -> None:
        """Preview/review/save the existing deterministic generator with named alternatives."""
        from .enrichment import GENERATORS
        page=self.pages['Synthetic Additions'];self.enrichment_preview=None
        ttk.Label(page,text='Optional. Observed values are never overwritten; simulation does not recover actual performance.').pack(anchor='w')
        self.generator=field(page,'Generator',next(iter(GENERATORS)),list(GENERATORS))
        self.mean=field(page,'Lognormal log mean (0–20)','5');self.sigma=field(page,'Lognormal log sigma (0–4)','1')
        self.comment_fraction=field(page,'Maximum comment / like fraction','0.1')
        self.seed=field(page,'Seed','42');self.simulated_date=field(page,'Simulated observation date','')
        self.enrichment_name=field(page,'Enrichment version name','Simulated engagement')
        ttk.Label(page,text=str(GENERATORS[next(iter(GENERATORS))]),wraplength=1000).pack(anchor='w')
        ttk.Button(page,text='Preview synthetic values',command=self.preview_enrichment).pack(anchor='w')
        ttk.Button(page,text='Save reviewed enrichment',command=self.save_enrichment).pack(anchor='w')
        self.enrichment_report=text(page,6)
        self.new_caption=field(page,'New synthetic caption','')
        creators=self.document['snapshot']['entities']['creators']
        self.creator_choices={f"{r.get('display_name','Creator')} · {index+1}":r['id'] for index,r in enumerate(creators)}
        self.new_creator=field(page,'Creator',next(iter(self.creator_choices),''),list(self.creator_choices))
        self.assumptions=field(page,'Text assumptions / provenance','Manually authored research scenario')
        ttk.Button(page,text='Save new synthetic caption (requires its own annotation)',command=self.save_text).pack(anchor='w')

    def preview_enrichment(self) -> None:
        """Generate a deterministic preview; no paid provider exists or is invoked."""
        try:
            seed=int(self.seed.get());parameters={'log_mean':float(self.mean.get()),'log_sigma':float(self.sigma.get()),'comment_fraction':[0,float(self.comment_fraction.get())]}
        except ValueError:messagebox.showerror('Seed','Seed must be an integer');return
        self.app.operation('enrichment_preview',{'collection':self.identifier,'seed':seed,'generator':self.generator.get(),
            'simulated_date':self.simulated_date.get() or None,'parameters':parameters},self.enrichment_previewed)

    def enrichment_previewed(self, proposed: dict[str,Any]) -> None:
        """Show parameters, assumptions and validation while retaining the full reviewed proposal internally."""
        self.enrichment_preview=proposed
        lines=[f"Generated alternatives: {len(proposed['values'])}",f"Seed: {proposed['seed']}",
               f"Parameters: {proposed['parameters']}",f"Validation: {proposed['validation']}",
               'Original observed values remain unchanged. Simulated scenarios are not measured performance.']
        captions={p['id']:p['caption'] for p in self.document['snapshot']['entities']['posts']}
        for value in proposed['values'][:12]:lines.append(f"{captions.get(value['entity_id'],'Caption')[:45]}… | {value['field']} = {value['value']}")
        show(self.enrichment_report,'\n'.join(lines))

    def save_enrichment(self) -> None:
        """Save only a reviewed proposal and append its friendly name as metadata."""
        if not self.enrichment_preview:messagebox.showinfo('Preview first','Preview the generator before saving.');return
        from . import enrichment
        from .datasets import Datasets
        proposed=self.enrichment_preview;name=self.enrichment_name.get();operator=self.app.operator.get()
        def save(store: Any) -> Any:
            """Persist the verified enrichment and its readable label without touching observed data."""
            if not name.strip():raise ValueError('Enter an enrichment name')
            row=enrichment.save(store,self.identifier,proposed,operator)
            Datasets(store).label(self.identifier,row['id'],name,'Synthetic fixed-prior simulation',operator)
            return row
        self.app.research(save,lambda r:self.app.refresh_open())

    def save_text(self) -> None:
        """Create new caption identity through the existing synthetic text service."""
        if not self.new_creator.get():return
        self.app.operation('synthetic_text',{'collection':self.identifier,'caption':self.new_caption.get(),
            'creator_id':self.creator_choices[self.new_creator.get()],'assumptions':self.assumptions.get(),'operator':self.app.operator.get()},lambda r:self.app.refresh_open())

    def versions_page(self) -> None:
        """Choose reference eligibility, exact addition versions and required labels before splitting."""
        page=self.pages['Versions & Splits'];self.version_proposal=None
        self.reference_choices={'Create reference from selected reviews':None,**self.choices('reference')}
        self.reference=field(page,'Reference','Create reference from selected reviews',list(self.reference_choices))
        self.review_mode=field(page,'Review eligibility','AI-assisted human reviewed',('AI-assisted human reviewed','Independent human reviewed','All saved (exploratory)'))
        self.review_selection=table(page,('Reviewer','Caption','Revision','Status'),3);self.review_ids={}
        for i,row in enumerate(self.rows('annotation')):
            key=str(i);self.review_ids[key]=row['id'];p=row['payload']
            self.review_selection.insert('','end',iid=key,values=(p['reviewer'],p['post_id'],p['revision'],p['status']))
        ttk.Label(page,text='Select exact research reviews above; none means copied reviews only. Conflicting labels remain unavailable.').pack(anchor='w')
        self.version_synthetic=field(page,'Synthetic caption','None',['None',*self.synthetic_choices])
        self.version_enrichment=field(page,'Synthetic metric version','None',['None',*self.choices('enrichment')])
        self.required=field(page,'Required dimensions','Topic and Purpose',('Topic and Purpose','Topic','Purpose'))
        self.require_labels=tk.BooleanVar(value=False)
        ttk.Checkbutton(page,text='Include only records with available labels in every required dimension',variable=self.require_labels).pack(anchor='w')
        self.ratios=field(page,'Train / Development / Test %','70 / 15 / 15');self.split_seed=field(page,'Split seed','42')
        self.version_name=field(page,'Version / split name','Version 1 · baseline')
        row=ttk.Frame(page);row.pack(fill='x')
        ttk.Button(row,text='Preview version & split',command=self.preview_version).pack(side='left')
        ttk.Button(row,text='Save fixed version & split',command=self.freeze_version).pack(side='left',padx=8)
        self.split_report=text(page,5)
        self.version_table=table(page,('Version name','Train','Development','Test','Reference'),3)
        for row in self.rows('release'):
            p=row['payload'];counts={part:list(p['split']['membership'].values()).count(part) for part in ('train','development','test')}
            self.version_table.insert('','end',iid=row['id'],values=(name_of(row,self.labels),counts['train'],counts['development'],counts['test'],p['reference'].get('review_mode','Legacy')))
        ttk.Button(page,text='Export selected fixed version',command=self.export_version).pack(anchor='w')

    def preview_version(self) -> None:
        """Translate readable split settings and explicit addition selections into a pure service preview."""
        modes={'AI-assisted human reviewed':'ai_assisted_human','Independent human reviewed':'independent_human','All saved (exploratory)':'all_saved'}
        try:
            ratios=tuple(float(v.strip())/100 for v in self.ratios.get().split('/'));seed=int(self.split_seed.get())
        except ValueError:messagebox.showerror('Split settings','Use percentages such as 70 / 15 / 15 and an integer seed');return
        enrich=self.choices('enrichment')
        args={'collection':self.identifier,'mode':modes[self.review_mode.get()],
            'annotation_ids':[self.review_ids[k] for k in self.review_selection.selection()],
            'enrichment_ids':[enrich[self.version_enrichment.get()]] if self.version_enrichment.get()!='None' else [],
            'synthetic_ids':[self.synthetic_choices[self.version_synthetic.get()]] if self.version_synthetic.get()!='None' else [],
            'dimensions':['Topic','Purpose'] if self.required.get()=='Topic and Purpose' else [self.required.get()],
            'require_labels':self.require_labels.get(),'ratios':ratios,'seed':seed,'reference_id':self.reference_choices[self.reference.get()]}
        self.app.operation('version_preview',args,self.version_previewed)

    def version_previewed(self, proposed: dict[str,Any]) -> None:
        """Explain whole-group allocation, masks, rare labels and approximate ratios before saving."""
        self.version_proposal=proposed
        show(self.split_report,split_summary(proposed))

    def freeze_version(self) -> None:
        """Persist the reviewed exact preview; changed labels/data require another version."""
        if not self.version_proposal:messagebox.showinfo('Preview first','Preview the version and split before saving');return
        self.app.operation('version_save',{'collection':self.identifier,'proposed':self.version_proposal,
            'name':self.version_name.get(),'operator':self.app.operator.get()},lambda r:self.app.refresh_open())

    def export_version(self) -> None:
        """Keep release inputs and answer keys separate in a new export directory."""
        selected=self.version_table.selection()
        if len(selected)!=1:return
        directory=filedialog.asksaveasfilename(parent=self.app.root,title='Choose a NEW export directory name')
        if directory:self.app.operation('release_export',{'collection':self.identifier,'identifier':selected[0],'directory':directory},lambda r:messagebox.showinfo('Export saved',str(r)))
