"""Explicit compatible query encoding and relevance judgment forms for research retrieval."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

from .presentation import field, table, text, show


class RetrievalView:
    """Keep relevance judgments distinct from unjudged hits and classifier labels."""

    def __init__(self, models_view: Any):
        """Build one retrieval window with selected configuration, query and per-hit judgments."""
        self.view=models_view;self.app=models_view.app;self.dataset=models_view.dataset;self.hits=[];self.judgments={};self.run=None
        self.window=tk.Toplevel(self.app.root);self.window.title('RESEARCH retrieval · '+self.app.dataset['name']);self.window.geometry('1000x800')
        ttk.Label(self.window,text='Reads selected RESEARCH dataset vectors; query encoding uses cached compatible weights. No CORE access.').pack(anchor='w')
        self.configurations={}
        from .models import embeddings
        self.choice=field(self.window,'Embedding configuration','',[])
        self.query=field(self.window,'Query','');self.k=field(self.window,'Top k','10')
        ttk.Button(self.window,text='Load available configurations',command=self.load).pack(anchor='w')
        ttk.Button(self.window,text='Encode query and retrieve',command=self.search).pack(anchor='w')
        self.ranking=table(self.window,('Rank','Score','Text','Relevance'),8)
        self.grade=field(self.window,'Selected hit relevance','Unjudged',('Unjudged','0','1','2','3'))
        ttk.Button(self.window,text='Apply judgment to selected hits',command=self.judge).pack(anchor='w')
        self.total=field(self.window,'Exhaustive relevant total (optional)','')
        self.exhaustive=tk.BooleanVar(value=False)
        ttk.Checkbutton(self.window,text='All dataset candidates were retrieved and graded (enable exhaustive nDCG)',variable=self.exhaustive).pack(anchor='w')
        ttk.Label(self.window,text='Leave the total blank unless you know all relevant items in this search universe. Unjudged is unknown, not irrelevant.').pack(anchor='w')
        ttk.Button(self.window,text='Save judgments and evaluate',command=self.evaluate).pack(anchor='w')
        self.report=text(self.window,6)

    def load(self) -> None:
        """Inspect stored configurations without downloading/loading any encoder weights."""
        from .models import embeddings
        self.app.research(lambda s:list({r['configuration']['fingerprint']:r['configuration'] for r in embeddings(s,self.dataset) if r.get('configuration')}.values()),self.loaded)

    def loaded(self, rows: list[dict[str,Any]]) -> None:
        """Offer exact model/dimension/revision combinations with unambiguous indices."""
        self.configurations={f"{r['model_id']} · {r['dimensions']}d · {r['revision'][:8]} · {i+1}":r for i,r in enumerate(rows)}
        # The shared field creates a combobox in its own frame.
        for widget in self.window.winfo_children():
            for child in widget.winfo_children():
                if isinstance(child,ttk.Combobox) and str(child.cget('textvariable'))==str(self.choice):child.configure(values=list(self.configurations))
        if self.configurations:self.choice.set(next(iter(self.configurations)))

    def search(self) -> None:
        """Run query encoding only after an explicit user action, with exact configuration checks."""
        from .retrieval_service import search
        try:config=self.configurations[self.choice.get()];k=int(self.k.get());query=self.query.get()
        except (KeyError,ValueError):messagebox.showerror('Retrieval','Load/select a configuration and positive top-k.');return
        operator=self.app.operator.get();version=self.view.versions[self.view.version.get()];partition=self.view.partition.get()
        if version and partition=='test' and not messagebox.askyesno('Test retrieval','Record explicit access to final Test inputs?'):return
        fields=['caption','bio'] if self.view.fields.get()=='caption + bio' else [self.view.fields.get()]
        synthetic=[self.view.views.synthetic_choices[self.view.synthetic.get()]] if not version and self.view.synthetic.get()!='None' else []
        self.app.research(lambda s:search(s,self.dataset,config,query,k,operator,version,partition,fields=fields,synthetic_ids=synthetic),self.searched)

    def searched(self, run: dict[str,Any]) -> None:
        """Present ranked hits with unknown relevance until the operator judges them."""
        self.run=run;self.hits=run['payload']['hits'];self.judgments={};self.ranking.delete(*self.ranking.get_children())
        for index,hit in enumerate(self.hits):self.ranking.insert('','end',iid=str(index),values=(index+1,f"{hit['score']:.4f}",hit['text'][:140],'Unjudged'))
        show(self.report,'Retrieval completed. Execution success is not a quality score. Judge hits to evaluate relevance.')

    def judge(self) -> None:
        """Record explicit grades; removing a grade restores unknown relevance."""
        for key in self.ranking.selection():
            index=int(key);source=self.hits[index]['source_key'];grade=self.grade.get()
            if grade=='Unjudged':self.judgments.pop(source,None)
            else:self.judgments[source]=int(grade)
            values=list(self.ranking.item(key,'values'));values[-1]=grade;self.ranking.item(key,values=values)

    def evaluate(self) -> None:
        """Persist ranking/judgment scope and coverage-aware metrics using the existing evaluator."""
        from .retrieval_service import evaluate
        if not self.run:return
        try:total=int(self.total.get()) if self.total.get().strip() else None
        except ValueError:messagebox.showerror('Relevant total','Use a positive integer or leave blank.');return
        run=self.run;judgments=dict(self.judgments);operator=self.app.operator.get()
        grades=None
        if self.exhaustive.get():
            if len(self.hits)!=run['payload']['candidate_count'] or len(judgments)!=len(self.hits):
                messagebox.showerror('Incomplete candidate universe','Retrieve and grade every candidate before claiming exhaustive graded relevance.');return
            grades=judgments
            derived_total=sum(v>0 for v in judgments.values())
            if total is not None and total!=derived_total:
                messagebox.showerror('Relevant total','The supplied total disagrees with exhaustive grades.');return
            total=derived_total or None
        self.app.research(lambda s:evaluate(s,self.dataset,run['id'],judgments,operator,total,grades),lambda r:show(self.report,r['payload']))
