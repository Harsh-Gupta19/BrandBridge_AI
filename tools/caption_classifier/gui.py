"""Desktop configuration; inference runs in a cancellable child process."""
import os
import subprocess
import sys
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from . import core


def launch(output_root=None,source_path=None):
 root=Path(__file__).resolve().parents[2]
 output_root=Path(output_root or root/'backend/classification_outputs').resolve()
 window=tk.Tk();window.title('BrandBridge — mDeBERTa classification');window.geometry('1000x800')
 frame=ttk.Frame(window,padding=15);frame.pack(fill='both',expand=True)
 ttk.Label(frame,text='Topic and Purpose predictions — separate from human annotations',font=('',15,'bold')).pack(anchor='w')
 ttk.Label(frame,text='Select an annotation-task/pilot JSON. For database captions, export a fixed task in the annotation facility first.',wraplength=950).pack(anchor='w',pady=8)
 fields={}
 grid=ttk.Frame(frame);grid.pack(fill='x')
 def entry(key,label,default='',browse=False):
  row=len(fields);ttk.Label(grid,text=label).grid(row=row,column=0,sticky='w',pady=4)
  var=tk.StringVar(value=default);fields[key]=var
  ttk.Entry(grid,textvariable=var,width=80).grid(row=row,column=1,sticky='ew',padx=8)
  if browse:
   def pick():
    path=filedialog.askopenfilename(filetypes=[('JSON','*.json')],parent=window)
    if path: var.set(path)
   ttk.Button(grid,text='Browse',command=pick).grid(row=row,column=2)
 entry('source','Frozen dataset / caption source JSON',str(source_path or ''),browse=True)
 entry('handles','Handles (optional; commas or spaces)')
 entry('post_ids','Post IDs (optional; commas or spaces)')
 entry('limit','Sample limit (blank = all selected)')
 entry('seed','Sample seed','42')
 entry('batch','Inference pair batch size','2')
 entry('topic_threshold','Topic threshold — provisional','0.5')
 entry('purpose_threshold','Purpose threshold — provisional','0.5')
 entry('operator','Database import operator',os.getenv('USER',''))
 entry('revision','Weight revision (main or immutable commit)','main')
 grid.columnconfigure(1,weight=1)
 options=ttk.Frame(frame);options.pack(fill='x',pady=10)
 topic=tk.BooleanVar(value=True);purpose=tk.BooleanVar(value=True)
 ttk.Checkbutton(options,text='Topic',variable=topic).pack(side='left')
 ttk.Checkbutton(options,text='Purpose',variable=purpose).pack(side='left',padx=15)
 mode=tk.StringVar(value='Mac GPU (MPS)')
 ttk.Combobox(options,textvariable=mode,values=['CPU','Mac GPU (MPS)','Google Colab GPU'],state='readonly',width=24).pack(side='left',padx=15)
 autosave=tk.BooleanVar(value=True)
 ttk.Checkbutton(options,text='Save completed results to database',variable=autosave).pack(side='left')
 offline=tk.BooleanVar(value=False);ttk.Checkbutton(options,text='Cached weights only (local)',variable=offline).pack(side='left')
 ttk.Label(frame,text='Colab creates a notebook containing selected captions. Upload it yourself; GPU availability depends on Colab. No login or credentials are copied.',wraplength=950).pack(anchor='w')
 state={'process':None,'file':None,'log_path':None,'position':0,'run':None,'operation':None}
 log=tk.Text(frame,height=15,wrap='word');log.pack(fill='both',expand=True,pady=10)
 def say(s): log.insert('end',str(s)+'\n');log.see('end')
 def fresh(prefix):
  stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
  return output_root/(prefix+'_'+stamp)
 def busy(): return state['process'] is not None and state['process'].poll() is None
 def selected(): return [d for d,v in [('Topic',topic),('Purpose',purpose)] if v.get()]
 def split(key): return fields[key].get().replace(',',' ').split()
 def create_bundle():
  return core.prepare(fields['source'].get(),dimensions=selected(),limit=int(fields['limit'].get()) if fields['limit'].get().strip() else None,
                      seed=int(fields['seed'].get()),handles=split('handles'),post_ids=split('post_ids'),
                      topic_threshold=float(fields['topic_threshold'].get()),purpose_threshold=float(fields['purpose_threshold'].get()),revision=fields['revision'].get())
 def start():
  if busy(): messagebox.showinfo('Run active','Stop or finish the current run first.',parent=window);return
  try:
   bundle=create_bundle();batch=int(fields['batch'].get())
   if autosave.get() and not fields['operator'].get().strip():raise ValueError('Enter a database import operator, or uncheck database saving.')
   if batch<1: raise ValueError('Batch size must be positive.')
   run=fresh('colab_export' if mode.get()=='Google Colab GPU' else 'local');run.mkdir(parents=True)
   state['run']=run;core.write_json(run/'bundle.json',bundle)
   say(f'Selected {len(bundle["posts"])} captions; dimensions: {bundle["dimensions"]}')
   if mode.get()=='Google Colab GPU':
    path=core.export_notebook(bundle,run)
    say('Notebook ready: '+str(path));say('Open colab.research.google.com → Upload notebook → choose GPU runtime → Run cells in order.')
    say('Download classification_results.zip. Use Import Colab results below and select '+str(run/'bundle.json'))
    return
   device='cpu' if mode.get()=='CPU' else 'mps'
   cmd=[sys.executable,'-u','-m','tools.caption_classifier','run','--bundle',str(run/'bundle.json'),'--output',str(run),'--device',device,'--batch-size',str(batch)]
   if offline.get(): cmd.append('--offline')
   state['log_path']=run/'inference.log';state['position']=0
   state['file']=state['log_path'].open('w',encoding='utf-8')
   state['operation']='inference'
   state['process']=subprocess.Popen(cmd,cwd=root,stdout=state['file'],stderr=subprocess.STDOUT)
   say('Started '+device+' inference. First use downloads model weights; progress appears below.')
  except Exception as exc: messagebox.showerror('Cannot start',str(exc),parent=window)
 def stop():
  if busy(): state['process'].terminate();say('Stopping. Partial checkpoints are retained; a new run will use a fresh folder.')
 def import_results():
  if busy():messagebox.showinfo('Run active','Finish the current operation first.',parent=window);return
  try:
   b=filedialog.askopenfilename(title='Choose ORIGINAL exported bundle.json',filetypes=[('JSON','*.json')],parent=window)
   if not b:return
   z=filedialog.askopenfilename(title='Choose downloaded classification_results.zip',filetypes=[('ZIP','*.zip')],parent=window)
   if not z:return
   out=core.import_returned(b,z,fresh('colab_import'));state['run']=out
   say('Validated and imported: '+str(out));say('Returned prediction files validated. Human decisions are unchanged.')
   if autosave.get(): save_database()
  except Exception as exc: messagebox.showerror('Import rejected',str(exc),parent=window)
 def save_database():
  if busy():messagebox.showinfo('Run active','Finish the current operation first.',parent=window);return
  run=state['run']
  if not run or not (run/'results.json').exists():say('Choose a completed result folder first.');return
  operator=fields['operator'].get().strip()
  if not operator:say('Enter a database import operator first.');return
  state['log_path']=run/'database_import.log';state['position']=0
  state['file']=state['log_path'].open('w',encoding='utf-8')
  state['operation']='database'
  cmd=[sys.executable,'-u','-m','tools.caption_classifier','db-save','--folder',str(run),'--operator',operator]
  state['process']=subprocess.Popen(cmd,cwd=root,stdout=state['file'],stderr=subprocess.STDOUT)
  say('Saving predictions to dedicated experiment tables using DATABASE_URL. Migration 0013 is required.')
 def choose_run():
  if busy():messagebox.showinfo('Run active','Finish the current operation first.',parent=window);return
  path=filedialog.askdirectory(title='Choose completed classification run folder',parent=window)
  if path:state['run']=Path(path);say('Selected run: '+path)
 def open_path(report=False):
  path=state['run'] or output_root
  if report: path=path/'report.html'
  if not path.exists(): messagebox.showinfo('No output','Create or import results first.',parent=window);return
  cmd=['open',str(path)] if sys.platform=='darwin' else ['xdg-open',str(path)]
  try: subprocess.Popen(cmd)
  except OSError as exc: say(str(exc))
 buttons=ttk.Frame(frame);buttons.pack(fill='x')
 for label,fn in [('Run / create Colab notebook',start),('Stop local run',stop),('Import Colab results',import_results),('Open run folder',open_path),('Open report',lambda:open_path(True))]:
  ttk.Button(buttons,text=label,command=fn).pack(side='left',padx=3)
 dbbuttons=ttk.Frame(frame);dbbuttons.pack(fill='x',pady=5)
 ttk.Button(dbbuttons,text='Choose existing run folder',command=choose_run).pack(side='left')
 ttk.Button(dbbuttons,text='Save current results to database',command=save_database).pack(side='left',padx=8)
 def poll():
  if state['log_path'] and state['log_path'].exists():
   with state['log_path'].open(encoding='utf-8',errors='replace') as f:
    f.seek(state['position']);s=f.read();state['position']=f.tell()
   if s: say(s.rstrip())
  if state['process'] is not None and state['process'].poll() is not None:
   code=state['process'].returncode;operation=state['operation'];state['process']=None
   if state['file']:state['file'].close();state['file']=None
   say(('Database save completed.' if operation=='database' else 'Inference completed.') if code==0 else f'Run stopped/failed (exit {code}). Review the log. For MPS problems, choose CPU and run again.')
   if code==0 and operation=='inference' and autosave.get():save_database()
  window.after(400,poll)
 def close():
  if busy():
   if not messagebox.askyesno('Active inference','Stop the local inference run and close?',parent=window):return
   state['process'].terminate()
  window.destroy()
 window.protocol('WM_DELETE_WINDOW',close);window.after(400,poll);window.mainloop()
