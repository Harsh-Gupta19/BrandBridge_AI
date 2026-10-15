"""Select/freeze caption data, launch inference, and evaluate frozen human references."""
import concurrent.futures
import json
import os
import random
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog,messagebox,ttk
from . import core


def launch(output_root=None,tab='classification'):
 from .datasets import REVIEW_MODES, REVIEW_SCOPES
 repo=Path(__file__).resolve().parents[2]
 out=Path(output_root or repo/'backend/classification_outputs/workspace').resolve()
 root=tk.Tk();root.title('BrandBridge — Classification datasets & evaluation');root.geometry('1250x900')
 pool=concurrent.futures.ThreadPoolExecutor(max_workers=1);pending=[]
 state={'datasets':[],'tasks':[],'posts':[],'source':None,'source_info':{},'references':[],'runs':[],'selected_dataset':None,'busy':False}
 reference_mode=tk.StringVar(value='Independent human-reviewed')
 review_scope=tk.StringVar(value='All matching annotation tasks')
 require_both=tk.BooleanVar(value=False)
 top=ttk.Frame(root,padding=10);top.pack(fill='x')
 ttk.Label(top,text='Operator').pack(side='left');operator=tk.StringVar(value=os.getenv('USER',''));ttk.Entry(top,textvariable=operator,width=25).pack(side='left',padx=8)
 status=tk.StringVar(value='Connect with your configured DATABASE_URL. Migration 0014 is required.')
 ttk.Label(top,textvariable=status,wraplength=850).pack(side='left',padx=10)
 tabs=ttk.Notebook(root);tabs.pack(fill='both',expand=True,padx=10,pady=5)
 choose=ttk.Frame(tabs,padding=10);manage=ttk.Frame(tabs,padding=10);evaluate=ttk.Frame(tabs,padding=10)
 tabs.add(choose,text='Select captions / classify');tabs.add(manage,text='Datasets & reference labels');tabs.add(evaluate,text='Evaluate / compare runs')
 tabs.select(manage if tab=='datasets' else choose)
 log=tk.Text(root,height=5,wrap='word');log.pack(fill='x',padx=10,pady=5)
 def say(text):log.insert('end',str(text)+'\n');log.see('end')
 def db_call(fn):
  from .storage import configured_engine
  from .datasets import Datasets
  from .evaluation import Evaluations
  engine=configured_engine()
  try:return fn(Datasets(engine),Evaluations(engine))
  finally:engine.dispose()
 def background(fn,callback):
  if state['busy']:messagebox.showinfo('Operation active','Wait for the current operation to finish.',parent=root);return
  state['busy']=True;status.set('Working…')
  future=pool.submit(db_call,fn);pending.append((future,callback))
 def poll():
  for future,callback in list(pending):
   if future.done():
    pending.remove((future,callback));state['busy']=False
    try:callback(future.result());status.set('Ready')
    except Exception as exc:status.set('Operation failed; local data retained.');say(str(exc));messagebox.showerror('Operation failed',str(exc),parent=root)
  root.after(200,poll)
 def op():
  value=operator.get().strip()
  if not value:raise ValueError('Enter an operator name.')
  return value
 def safe(fn):
  def wrapper():
   try:fn()
   except Exception as exc:messagebox.showerror('Check inputs',str(exc),parent=root)
  return wrapper
 def tree(parent,columns,height=8):
  box=ttk.Frame(parent);box.pack(fill='both',expand=True)
  t=ttk.Treeview(box,columns=columns,show='headings',selectmode='extended',height=height)
  for c in columns:t.heading(c,text=c);t.column(c,width=150,stretch=True)
  t.pack(side='left',fill='both',expand=True)
  scroll=ttk.Scrollbar(box,orient='vertical',command=t.yview);scroll.pack(side='right',fill='y');t.configure(yscrollcommand=scroll.set)
  return t
 # Three interchangeable sources. Database preview uses the existing annotation query.
 modebar=ttk.Frame(choose);modebar.pack(fill='x',pady=5)
 ttk.Label(modebar,text='Reference review type').pack(side='left')
 ttk.Combobox(modebar,textvariable=reference_mode,values=list(REVIEW_MODES),state='readonly',width=38).pack(side='left',padx=8)
 ttk.Label(choose,text='This choice controls eligible reference judgments, not caption membership. It is retained with the dataset selection; freeze reference labels in the next tab.',wraplength=1150).pack(anchor='w')
 scopebar=ttk.Frame(choose);scopebar.pack(fill='x',pady=5)
 ttk.Label(scopebar,text='Find saved reviews in').pack(side='left')
 ttk.Combobox(scopebar,textvariable=review_scope,values=list(REVIEW_SCOPES),state='readonly',width=38).pack(side='left',padx=8)
 ttk.Checkbutton(scopebar,text='Require both Topic and Purpose for reviewed selection',variable=require_both).pack(side='left')
 source=tk.StringVar(value='Annotation task');sourcebar=ttk.Frame(choose);sourcebar.pack(fill='x')
 ttk.Label(sourcebar,text='Source').pack(side='left')
 ttk.Combobox(sourcebar,textvariable=source,values=['Annotation task','Database selection','Caption JSON'],state='readonly',width=25).pack(side='left',padx=8)
 task=tk.StringVar();taskbox=ttk.Combobox(sourcebar,textvariable=task,state='readonly',width=65);taskbox.pack(side='left',padx=5)
 def tasks_ready(rows):
  state['tasks']=rows;taskbox['values']=[r['name']+' | '+r['id'] for r in rows]
  if rows:taskbox.current(0)
 ttk.Button(sourcebar,text='Refresh tasks',command=lambda:background(lambda d,e:d.task_list(),tasks_ready)).pack(side='left')
 filters={};grid=ttk.Frame(choose);grid.pack(fill='x',pady=5)
 specifications=[('creator','Creator / handle',''),('platform','Platform (e.g. INSTAGRAM)',''),('media_type','Format (e.g. REEL)',''),('caption_contains','Caption contains',''),('provenance','Provenance',''),('country','Creator country',''),('city','Creator city',''),('date_from','Published from YYYY-MM-DD',''),('date_to','Published through YYYY-MM-DD',''),('limit','Preview limit (max 10000)','500')]
 for i,(key,label,default) in enumerate(specifications):
  box=ttk.Frame(grid,padding=3);box.grid(row=i//5,column=i%5,sticky='ew');ttk.Label(box,text=label).pack(anchor='w')
  var=tk.StringVar(value=default);filters[key]=var;ttk.Entry(box,textvariable=var,width=22).pack(fill='x')
 for i in range(5):grid.columnconfigure(i,weight=1)
 nonempty=tk.BooleanVar(value=True);ttk.Checkbutton(choose,text='Database: nonempty captions only',variable=nonempty).pack(anchor='w')
 ttk.Label(choose,text='Preview is capped at the chosen limit. Select all DISPLAYED, individual rows, or a reproducible random sample; no hidden rows are selected.',wraplength=1150).pack(anchor='w')
 posts_tree=tree(choose,('post_id','handle','caption'),height=10)
 def show_posts(document,kind,info,total=None):
  from .datasets import normalize_posts
  rows=normalize_posts(document);state.update(posts=rows,source=kind,source_info=info,source_document=document)
  state['reviewed_selection']=None
  posts_tree.delete(*posts_tree.get_children())
  for i,p in enumerate(rows):posts_tree.insert('', 'end',iid=str(i),values=(p['post_id'],p.get('handle',''),p['caption'].replace('\n',' ')[:200]))
  say(f'Preview: {len(rows)} displayed'+(f' of {total} database matches' if total is not None else '')+'. Select rows before freezing.')
 def preview():
  if state['busy']:raise ValueError('Wait for the current operation to finish.')
  kind=source.get()
  if kind=='Caption JSON':
   path=filedialog.askopenfilename(title='Choose caption JSON',filetypes=[('JSON','*.json')],parent=root)
   if path:
    doc=core.read_json(path);show_posts(doc,'json',{'file_name':Path(path).name,'file_sha256':core.caption_hash(Path(path).read_text(encoding='utf-8'))})
  elif kind=='Annotation task':
   index=taskbox.current()
   if index<0:raise ValueError('Refresh and choose an annotation task.')
   task_id=state['tasks'][index]['id']
   background(lambda d,e:d.task_source(task_id),lambda doc:show_posts(doc,'annotation_task',{'task_id':task_id,'task_name':doc['name']}))
  else:
   f={k:v.get().strip() for k,v in filters.items() if k!='limit'};f.update(nonempty=nonempty.get(),history='All',task_type='caption classification')
   limit=int(filters['limit'].get())
   background(lambda d,e:d.preview_database(f,limit),lambda result:show_posts(result,'database',{'filters':f},result['total']))
 actions=ttk.Frame(choose);actions.pack(fill='x',pady=5)
 ttk.Button(actions,text='Load / preview source',command=safe(preview)).pack(side='left')
 ttk.Button(actions,text='Select all displayed',command=lambda:posts_tree.selection_set(posts_tree.get_children())).pack(side='left',padx=5)
 sample=tk.StringVar(value='20');seed=tk.StringVar(value='42')
 ttk.Label(actions,text='Sample size').pack(side='left');ttk.Entry(actions,textvariable=sample,width=6).pack(side='left')
 ttk.Label(actions,text='Seed').pack(side='left',padx=5);ttk.Entry(actions,textvariable=seed,width=6).pack(side='left')
 def select_sample():
  count=int(sample.get())
  if count<1:raise ValueError('Sample size must be positive.')
  ids=list(posts_tree.get_children());selected=random.Random(int(seed.get())).sample(ids,min(count,len(ids)))
  posts_tree.selection_set(selected);say(f'Selected {len(selected)} of {len(ids)} displayed rows; seed {seed.get()}.')
 ttk.Button(actions,text='Select random sample',command=safe(select_sample)).pack(side='left',padx=5)
 def select_reviewed():
  if not state['posts']:raise ValueError('Load / preview source first.')
  document={'posts':state['posts']};kind=state['source'];info=dict(state['source_info'])
  mode=REVIEW_MODES[reference_mode.get()];scope=REVIEW_SCOPES[review_scope.get()];both=require_both.get()
  def ready(result):
   ids=set(result['post_ids'])
   posts_tree.selection_set([str(i) for i,post in enumerate(state['posts']) if post['post_id'] in ids])
   state['reviewed_selection']={k:v for k,v in result.items() if k!='post_ids'}
   say(f'Selected {len(ids)} reviewed captions from {len(state["posts"])} displayed. '+json.dumps(state['reviewed_selection']))
  background(lambda d,e:d.reviewed_selection(document,kind,info,mode,review_scope=scope,require_both=both),ready)
 ttk.Button(choose,text='Select captions with eligible reviewed labels',command=safe(select_reviewed)).pack(anchor='w',pady=4)
 name=tk.StringVar(value='Classification pilot');bottom=ttk.Frame(choose);bottom.pack(fill='x',pady=5)
 ttk.Label(bottom,text='Dataset name').pack(side='left');ttk.Entry(bottom,textvariable=name,width=40).pack(side='left',padx=5)
 def create_dataset():
  selected=[state['posts'][int(i)] for i in sorted(posts_tree.selection(),key=int)]
  if not selected:raise ValueError('Select captions from the preview.')
  kind=state['source'];info=dict(state['source_info']);info['selection']={'selected_post_ids':[p['post_id'] for p in selected],'sample_seed':seed.get()}
  info['reference_review_mode']=REVIEW_MODES[reference_mode.get()]
  info['reference_review_scope']=REVIEW_SCOPES[review_scope.get()]
  if state.get('reviewed_selection'):info['reviewed_selection']=state['reviewed_selection']
  source_doc=state['source_document'];schema=source_doc.get('label_schema',{}) if isinstance(source_doc,dict) else {}
  dataset_name=name.get();who=op()
  if kind=='database': fn=lambda d,e:d.freeze_database_selection(dataset_name,who,info['filters'],selected,info)
  else:fn=lambda d,e:d.create(dataset_name,who,{'posts':selected,'label_schema':schema},kind,info)
  def created(dataset_id):state['selected_dataset']=dataset_id;say('Frozen dataset saved: '+dataset_id);refresh_datasets()
  background(fn,created)
 ttk.Button(bottom,text='Freeze selected dataset',command=safe(create_dataset)).pack(side='left',padx=5)
 def detail(_event=None):
  selection=posts_tree.selection()
  if len(selection)==1:
   p=state['posts'][int(selection[0])];say(p['post_id']+'\n'+p['caption'])
 posts_tree.bind('<<TreeviewSelect>>',detail)
 # Dataset registry and reference freeze controls.
 bar=ttk.Frame(manage);bar.pack(fill='x')
 dataset_tree=tree(manage,('name','posts','source','id'),height=6)
 def selected_review_mode(_event=None):
  ids=dataset_tree.selection()
  if len(ids)==1:
   selected=next((row for row in state['datasets'] if row['id']==ids[0]),None)
   mode=selected.get('reference_review_mode') if selected else None
   if mode:
    reference_mode.set(next((label for label,key in REVIEW_MODES.items() if key==mode),'Independent human-reviewed'))
   scope=selected.get('reference_review_scope') if selected else None
   review_scope.set(next((label for label,key in REVIEW_SCOPES.items() if key==scope),'All matching annotation tasks'))
 dataset_tree.bind('<<TreeviewSelect>>',selected_review_mode)
 def datasets_ready(rows):
  state['datasets']=rows;dataset_tree.delete(*dataset_tree.get_children())
  for r in rows:dataset_tree.insert('', 'end',iid=r['id'],values=(r['name'],r['posts'],r['source'],r['id']))
  chosen=state['selected_dataset']
  if chosen in dataset_tree.get_children():dataset_tree.selection_set(chosen);dataset_tree.see(chosen)
 def refresh_datasets():background(lambda d,e:d.list(),datasets_ready)
 ttk.Button(bar,text='Refresh datasets',command=refresh_datasets).pack(side='left')
 def dataset_id():
  ids=dataset_tree.selection()
  if len(ids)!=1:raise ValueError('Select exactly one saved dataset in Datasets & reference labels.')
  state['selected_dataset']=ids[0];return ids[0]
 def launch_inference():
  did=dataset_id()
  def ready(document):
   folder=out/'datasets'/did;folder.mkdir(parents=True,exist_ok=True);path=folder/'dataset.json';core.write_json(path,document)
   subprocess.Popen([sys.executable,'-m','tools.caption_classifier','run-gui','--source',str(path),'--output-root',str(out/'runs')],cwd=repo)
   say('Classification window opened for frozen dataset '+did)
  background(lambda d,e:d.export(did),ready)
 ttk.Button(bar,text='Run model on selected dataset',command=safe(launch_inference)).pack(side='left',padx=5)
 def export_dataset():
  did=dataset_id()
  target=filedialog.asksaveasfilename(defaultextension='.json',initialfile='classification_dataset.json',parent=root)
  if target:background(lambda d,e:d.export(did),lambda doc:(core.write_json(target,doc),say('Dataset exported: '+target)))
 ttk.Button(bar,text='Export dataset JSON',command=safe(export_dataset)).pack(side='left')
 refcontrols=ttk.Frame(manage);refcontrols.pack(fill='x',pady=8)
 reviewer=tk.StringVar();refname=tk.StringVar(value='Reference labels')
 ttk.Label(refcontrols,text='Reviewer (blank = agreement across reviewers)').pack(side='left');ttk.Entry(refcontrols,textvariable=reviewer,width=22).pack(side='left',padx=5)
 ttk.Label(refcontrols,text='Reference review type').pack(side='left',padx=5)
 ttk.Combobox(refcontrols,textvariable=reference_mode,values=list(REVIEW_MODES),state='readonly',width=38).pack(side='left')
 scopecontrols=ttk.Frame(manage);scopecontrols.pack(fill='x',pady=4)
 ttk.Label(scopecontrols,text='Find saved reviews in').pack(side='left')
 ttk.Combobox(scopecontrols,textvariable=review_scope,values=list(REVIEW_SCOPES),state='readonly',width=38).pack(side='left',padx=8)
 ttk.Label(scopecontrols,text='Across tasks: match post ID + exact caption hash; conflicts stay excluded.').pack(side='left')
 refpath=tk.StringVar();pathbar=ttk.Frame(manage);pathbar.pack(fill='x')
 ttk.Label(pathbar,text='Optional human annotation JSON (blank = current database decisions)').pack(side='left')
 ttk.Entry(pathbar,textvariable=refpath,width=45).pack(side='left',padx=5)
 def pick_reviews():
  path=filedialog.askopenfilename(title='Choose human annotation export',filetypes=[('JSON','*.json')],parent=root)
  if path:refpath.set(path)
 ttk.Button(pathbar,text='Browse',command=pick_reviews).pack(side='left')
 coverage_text=tk.Text(manage,height=8,wrap='word');coverage_text.pack(fill='both',expand=True,pady=5)
 def reviews_input():
  if not refpath.get().strip():return None,None
  document=core.read_json(refpath.get())
  reviews=document.get('reviews') if isinstance(document,dict) else document
  if not isinstance(reviews,list):raise ValueError('Reference JSON needs a reviews list. Model results are not human references.')
  if isinstance(document,dict) and document.get('label_schema'):
   reviews=[dict(r,source_label_schema=r.get('source_label_schema',document['label_schema'])) for r in reviews]
  return reviews,{'kind':'human annotation JSON','file_name':Path(refpath.get()).name,'document_sha256':core.digest(document)}
 def view_coverage():
  did=dataset_id();reviews,_=reviews_input();who=reviewer.get();mode=REVIEW_MODES[reference_mode.get()];scope=REVIEW_SCOPES[review_scope.get()]
  def ready(result):coverage_text.delete('1.0','end');coverage_text.insert('end',json.dumps(result,ensure_ascii=False,indent=2))
  background(lambda d,e:{'reference_review_type':mode,'review_scope':scope,'selected_mode':d.coverage(did,reviews,who,origin_mode=mode,review_scope=scope),'all_saved_origins':d.coverage(did,reviews,who,False,review_scope=scope)},ready)
 refbar=ttk.Frame(manage);refbar.pack(fill='x')
 ttk.Button(refbar,text='Inspect current label coverage',command=safe(view_coverage)).pack(side='left')
 ttk.Label(refbar,text='Reference name').pack(side='left',padx=5);ttk.Entry(refbar,textvariable=refname,width=25).pack(side='left')
 def freeze_reference():
  did=dataset_id();reviews,info=reviews_input();who=op();rv=reviewer.get();mode=REVIEW_MODES[reference_mode.get()];nm=refname.get();scope=REVIEW_SCOPES[review_scope.get()]
  def ready(result):say('Frozen reference v'+str(result['version'])+': '+result['id']);refresh_evaluation()
  background(lambda d,e:d.freeze_reference(did,nm,who,reviews,rv,source_info=info,origin_mode=mode,review_scope=scope),ready)
 ttk.Button(refbar,text='Freeze NEW reference version',command=safe(freeze_reference)).pack(side='left',padx=5)
 ttk.Label(manage,text='Saved decisions are references, not verified truth. Conflicts, unresolved/unfinished dimensions and schema/hash mismatches are excluded. Each freeze creates a new immutable version.',wraplength=1150).pack(anchor='w',pady=5)
 # Fair comparisons use the exact same caption intersection for every selected run.
 evalbar=ttk.Frame(evaluate);evalbar.pack(fill='x')
 reference=tk.StringVar();referencebox=ttk.Combobox(evalbar,textvariable=reference,state='readonly',width=80);referencebox.pack(side='left')
 def evaluation_ready(result):
  refs,runs=result;state['references']=refs;state['runs']=runs
  referencebox['values']=[f'v{r["version"]} {r["name"]} | {r["id"]}' for r in refs]
  if refs:referencebox.current(0)
  runs_tree.delete(*runs_tree.get_children())
  for r in runs:runs_tree.insert('', 'end',iid=r['id'],values=(r['model'],r['posts'],','.join(r['dimensions']),str(r['thresholds']),r['id']))
 def refresh_evaluation():
  did=dataset_id();background(lambda d,e:(d.references(did),e.runs()),evaluation_ready)
 ttk.Button(evalbar,text='Load references / saved runs',command=safe(refresh_evaluation)).pack(side='left',padx=5)
 ttk.Label(evaluate,text='First select a dataset on the previous tab. Select one or more runs below (Cmd/Ctrl-click). Old or overlapping runs are allowed only on exact matching captions; all runs use the same evaluated intersection.',wraplength=1150).pack(anchor='w',pady=8)
 runs_tree=tree(evaluate,('model','posts','dimensions','thresholds','run_id'),height=8)
 dimsbar=ttk.Frame(evaluate);dimsbar.pack(fill='x',pady=5);topics=tk.BooleanVar(value=True);purposes=tk.BooleanVar(value=True)
 ttk.Checkbutton(dimsbar,text='Topic',variable=topics).pack(side='left');ttk.Checkbutton(dimsbar,text='Purpose',variable=purposes).pack(side='left')
 result_text=tk.Text(evaluate,height=14,wrap='word');result_text.pack(fill='both',expand=True)
 def compare():
  index=referencebox.current()
  if index<0:raise ValueError('Load and select a frozen reference version.')
  selected=list(runs_tree.selection());dimensions=[d for d,v in [('Topic',topics),('Purpose',purposes)] if v.get()]
  rid=state['references'][index]['id'];who=op()
  def ready(result):
   folder=out/'comparisons'/result['comparison_id'];folder.mkdir(parents=True,exist_ok=True);core.write_json(folder/'comparison.json',result)
   summary={'comparison_id':result['comparison_id'],'reference_version':result['reference_version'],'rule':result['evaluation_rule'],'excluded':result['missing_reference_matches_by_run'],
      'runs':{k:{'model':v['identity']['model_id'],'metrics':v['metrics'],'errors':v['errors']} for k,v in result['runs'].items()}}
   result_text.delete('1.0','end');result_text.insert('end',json.dumps(summary,ensure_ascii=False,indent=2));say('Comparison saved in database and '+str(folder/'comparison.json'))
  background(lambda d,e:e.compare(rid,selected,dimensions,who),ready)
 ttk.Button(dimsbar,text='Evaluate selected runs / save comparison',command=safe(compare)).pack(side='left',padx=10)
 def close():
  if state['busy']:messagebox.showinfo('Operation active','Wait for the current database operation before closing.',parent=root);return
  pool.shutdown(wait=False,cancel_futures=True);root.destroy()
 root.protocol('WM_DELETE_WINDOW',close);root.after(200,poll);root.mainloop()
