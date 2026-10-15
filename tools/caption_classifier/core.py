"""Portable multi-label NLI runner. Imports ML dependencies only during inference."""
from __future__ import annotations
import csv
import hashlib
import html
import json
import math
import platform
import random
import shutil
import sys
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

MODEL_ID = 'MoritzLaurer/mDeBERTa-v3-base-mnli-xnli'
FORMAT = 'brandbridge-caption-classification-v1'
DESCRIPTIONS = {
 'Topic': {
  'Beauty & personal care': 'This caption discusses makeup, skincare, haircare, fragrance or personal grooming.',
  'Fashion & accessories': 'This caption discusses clothing, outfits, footwear, jewellery or fashion accessories.',
  'Food & beverages': 'This caption discusses food, drinks, cooking, recipes, restaurants or dining.',
  'Travel & hospitality': 'This caption discusses travel, destinations, sightseeing, accommodation or hospitality.',
  'Fitness & wellness': 'This caption discusses exercise, physical fitness or wellness practices.',
  'Gadgets and Technology': 'This caption discusses gadgets, electronics, software or technology.',
  'Children Products': 'This caption discusses products intended for children, such as toys, baby care or children clothing.',
  'Personal life': 'This caption describes family, relationships, personal milestones or daily life experiences.',
  'Entertainment & arts': 'This caption discusses music, dance, acting, scripted drama or other arts and creative performance.',
  'Other': 'This caption discusses an identifiable topic outside beauty, fashion, food, travel, fitness, technology, children products, personal life and entertainment or arts.'},
 'Purpose': {
  'Tutorial/how-to': 'This caption gives instructions or explicitly presents the current post as a tutorial, how-to or routine.',
  'Review/evaluation': 'This caption evaluates performance, quality, strengths or limitations of something.',
  'Recommendation': 'This caption explicitly endorses or encourages trying, choosing or buying something.',
  'Comparison': 'This caption compares alternatives on at least one stated feature.',
  'Personal experience/story': 'This caption recounts personal use, a visit, an experience or an event.',
  'Information/explanation': 'This caption gives substantive facts or explains a subject.',
  'Entertainment': 'This caption presents explicit humour, drama, performance or an entertaining narrative.',
  'Showcase': 'This caption presents a product, outfit, look, place or creative result.'}}


def now():
 return datetime.now(timezone.utc).isoformat()


def digest(value):
 return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def caption_hash(text):
 return hashlib.sha256(text.encode()).hexdigest()


def write_json(path, value):
 Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def read_json(path):
 return json.loads(Path(path).read_text(encoding='utf-8'))


def check_bundle(bundle):
 if bundle.get('format') != FORMAT or bundle.get('bundle_hash') != digest({k:v for k,v in bundle.items() if k != 'bundle_hash'}):
  raise ValueError('Invalid source bundle or bundle hash.')
 if bundle['model_id'] != MODEL_ID or not bundle['dimensions'] or any(d not in DESCRIPTIONS for d in bundle['dimensions']):
  raise ValueError('Unsupported model or dimension.')
 for d in bundle['dimensions']:
  if list(bundle['descriptions'][d]) != list(DESCRIPTIONS[d]):
   raise ValueError('Label catalogue differs from Policy 2.0.')
  if not all(isinstance(v,str) and v.strip() for v in bundle['descriptions'][d].values()):
   raise ValueError('Descriptions must be nonempty text.')
  t=bundle['thresholds'][d]
  if not isinstance(t,(float,int)) or not math.isfinite(t) or not 0<=t<=1:
   raise ValueError('Threshold must be between zero and one.')
 ids=[]
 for p in bundle['posts']:
  if not isinstance(p['caption'],str) or p['caption_sha256'] != caption_hash(p['caption']):
   raise ValueError('Caption hash mismatch.')
  ids.append(p['post_id'])
 if not ids or len(set(ids))!=len(ids):
  raise ValueError('Source selection must contain unique post IDs.')
 return bundle


def prepare(source, dimensions=('Topic','Purpose'), limit=None, seed=42, handles=(), post_ids=(),
            topic_threshold=.5, purpose_threshold=.5, revision='main', descriptions=None):
 data=read_json(source)
 rows=data.get('posts') if isinstance(data,dict) else data
 if not isinstance(rows,list):
  raise ValueError('Choose an annotation task / pilot JSON with a posts list, or a list of posts.')
 dimensions=list(dict.fromkeys(dimensions))
 if not dimensions or any(d not in DESCRIPTIONS for d in dimensions):
  raise ValueError('Select Topic, Purpose or both.')
 if limit is not None and limit<1:
  raise ValueError('Sample limit must be positive.')
 if not revision.strip():
  raise ValueError('Weight revision is required.')
 hs={h.lstrip('@').lower() for h in handles}
 ps=set(post_ids)
 posts=[]
 for p in rows:
  pid=str(p.get('post_id') or p.get('id') or '')
  if not pid:
   raise ValueError('Every source record requires post_id or id; IDs are never invented.')
  handle=str(p.get('handle') or '')
  if hs and handle.lstrip('@').lower() not in hs: continue
  if ps and pid not in ps: continue
  caption=p.get('caption') or ''
  if not isinstance(caption,str): raise ValueError('Caption must be text or null.')
  posts.append({'post_id':pid,'caption':caption,'caption_sha256':caption_hash(caption),
                'handle':handle,'creator_id':p.get('creator_id'),'source_task_id':data.get('task_id') if isinstance(data,dict) else None})
 if limit and len(posts)>limit:
  posts=random.Random(seed).sample(posts,limit)
 description_set=descriptions or DESCRIPTIONS
 bundle={'format':FORMAT,'run_id':str(uuid.uuid4()),'created_at':now(),'policy_version':'2.0',
         'description_version':'2.0-nli-1','source_scope':'caption_only','model_id':MODEL_ID,
         'revision_requested':revision,'dimensions':dimensions,
         'thresholds':{'Topic':topic_threshold,'Purpose':purpose_threshold},
         'descriptions':{d:description_set[d] for d in dimensions},
         'selection':{'seed':seed,'limit':limit,'handles':sorted(hs),'post_ids':sorted(ps)},'posts':posts}
 if isinstance(data,dict) and data.get('dataset_id'):
  bundle['source_dataset_id']=data['dataset_id']
  bundle['source_dataset_hash']=data.get('dataset_hash')
 if isinstance(data,dict) and data.get('split_id'):
  bundle['source_split']={k:data[k] for k in ('split_id','split_version','partition','source_fingerprint') if k in data}
 bundle['bundle_hash']=digest(bundle)
 return check_bundle(bundle)


def token_windows(text, tokenizer, budget, overlap=64):
 if budget<=overlap: raise ValueError('Token budget is too small for window overlap.')
 # This full-caption scan only finds offsets; it is never passed to the model.
 # Suppress its model-length warning while retaining every token for windowing.
 # The actual caption/hypothesis pairs are checked against max_length in infer().
 encoded=tokenizer(text,add_special_tokens=False,return_offsets_mapping=True,truncation=False,verbose=False)
 offsets=encoded['offset_mapping']
 if not offsets: return []
 result=[]
 for start in range(0,len(offsets),budget-overlap):
  end=min(start+budget,len(offsets))
  a,b=offsets[start][0],offsets[end-1][1]
  result.append({'start':a,'end':b,'text':text[a:b]})
  if end==len(offsets): break
 return result


def infer(bundle, output, device='cpu', batch_size=2, offline=False, progress=print):
 check_bundle(bundle)
 if device not in ('cpu','mps','cuda'): raise ValueError('Choose cpu, mps or cuda.')
 if batch_size<1: raise ValueError('Batch size must be positive.')
 output=Path(output)
 output.mkdir(parents=True,exist_ok=True)
 if (output/'results.json').exists(): raise ValueError('Output already contains results; choose a fresh run folder.')
 write_json(output/'bundle.json',bundle)
 progress('Loading PyTorch and model dependencies...',flush=True)
 import torch
 import transformers
 from transformers import AutoTokenizer, AutoModelForSequenceClassification
 if device=='mps' and not torch.backends.mps.is_available():
  raise ValueError('Mac GPU unavailable in this interpreter. Choose CPU.')
 if device=='cuda' and not torch.cuda.is_available():
  raise ValueError('CUDA GPU unavailable. Enable a Colab GPU runtime or choose CPU.')
 progress('Loading model weights (first run downloads weights)...',flush=True)
 tokenizer=AutoTokenizer.from_pretrained(MODEL_ID,revision=bundle['revision_requested'],local_files_only=offline,use_fast=True)
 model=AutoModelForSequenceClassification.from_pretrained(MODEL_ID,revision=bundle['revision_requested'],local_files_only=offline)
 resolved=getattr(model.config,'_commit_hash',None)
 token_resolved=tokenizer.init_kwargs.get('_commit_hash')
 if resolved and token_resolved and resolved != token_resolved:
  raise ValueError('Tokenizer and model revision differ. Retry using an immutable revision.')
 label_ids={str(v).lower():int(k) for k,v in model.config.id2label.items()}
 if 'entailment' not in label_ids or 'contradiction' not in label_ids:
  raise ValueError('Model config does not identify NLI entailment/contradiction classes.')
 model=model.to(device).eval()
 statements=[(d,l,s) for d in bundle['dimensions'] for l,s in bundle['descriptions'][d].items()]
 longest=max(len(tokenizer(s,add_special_tokens=False)['input_ids']) for _,_,s in statements)
 max_length=min(512,int(getattr(model.config,'max_position_embeddings',512)),int(tokenizer.model_max_length))
 budget=min(320,max_length-longest-tokenizer.num_special_tokens_to_add(pair=True)-8)
 results=[]
 for index,p in enumerate(bundle['posts'],1):
  # No assessability claim for emoji-only or ambiguous text: only blank text is skipped deterministically.
  windows=token_windows(p['caption'],tokenizer,budget) if p['caption'].strip() else []
  scores={d:{l:0.0 for l in bundle['descriptions'][d]} for d in bundle['dimensions']}
  pairs=[(w['text'],s,d,l) for w in windows for d,l,s in statements]
  for offset in range(0,len(pairs),batch_size):
   group=pairs[offset:offset+batch_size]
   inputs=tokenizer([x[0] for x in group],[x[1] for x in group],padding=True,truncation=False,return_tensors='pt')
   if inputs['input_ids'].shape[1]>max_length:
    raise ValueError('Token window exceeded model limit. No silent truncation performed.')
   inputs={k:v.to(device) for k,v in inputs.items()}
   with torch.inference_mode():
    logits=model(**inputs).logits
    values=torch.softmax(logits[:,[label_ids['contradiction'],label_ids['entailment']]],dim=1)[:,1].cpu().tolist()
   for (_,_,d,l),v in zip(group,values): scores[d][l]=max(scores[d][l],float(v))
  labels={d:[l for l,v in scores[d].items() if windows and v>=bundle['thresholds'][d]] for d in bundle['dimensions']}
  item={'post_id':p['post_id'],'caption_sha256':p['caption_sha256'],'scores':scores,'labels':labels,
        'status':'predicted' if windows else 'skipped_empty','window_count':len(windows),
        'review_flags':['no_labels:'+d for d in bundle['dimensions'] if windows and not labels[d]],
        'window_spans':[{'start':w['start'],'end':w['end']} for w in windows]}
  results.append(item)
  with (output/'checkpoint.jsonl').open('a',encoding='utf-8') as f: f.write(json.dumps(item,ensure_ascii=False)+'\n')
  progress(f'Caption {index}/{len(bundle["posts"])}: {p["post_id"]}',flush=True)
 result={'inference_run_id':str(uuid.uuid4()),'runtime_code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'format':FORMAT,'run_id':bundle['run_id'],'bundle_hash':bundle['bundle_hash'],'completed_at':now(),
         'model_id':MODEL_ID,'revision_requested':bundle['revision_requested'],'revision_resolved':resolved,
         'device':device,'batch_size':batch_size,'torch_version':torch.__version__,
         'transformers_version':transformers.__version__,'python_version':platform.python_version(),
         'dimensions':bundle['dimensions'],'thresholds':bundle['thresholds'],
         'score_method':'softmax(entailment, contradiction); neutral excluded; maximum across windows',
         'score_warning':'Uncalibrated NLI scores, not established probabilities of policy correctness.',
         'aggregation':'maximum across caption windows','predictions':results}
 validate_results(bundle,result)
 write_json(output/'results.json',result)
 reports(bundle,result,output)
 progress('Completed: '+str(output),flush=True)
 return result


def validate_results(bundle,result):
 check_bundle(bundle)
 try: uuid.UUID(result['inference_run_id'])
 except (KeyError,ValueError,TypeError): raise ValueError('Missing or invalid inference-run ID.')
 if result.get('revision_requested') != bundle['revision_requested']: raise ValueError('Requested model revision differs.')
 for k in ('format','run_id','bundle_hash','model_id','dimensions','thresholds'):
  if result.get(k)!=bundle.get(k): raise ValueError('Returned '+k+' does not match the source bundle.')
 predictions=result.get('predictions')
 if not isinstance(predictions,list) or len(predictions)!=len(bundle['posts']):
  raise ValueError('Returned results must cover every selected caption exactly once.')
 posts={p['post_id']:p for p in bundle['posts']}
 seen=set()
 for r in predictions:
  pid=r.get('post_id')
  if pid not in posts or pid in seen: raise ValueError('Unexpected or duplicate post ID.')
  seen.add(pid)
  if r.get('caption_sha256')!=posts[pid]['caption_sha256']: raise ValueError('Returned caption hash mismatch.')
  if r.get('status') not in ('predicted','skipped_empty'): raise ValueError('Invalid prediction status.')
  if (r['status']=='skipped_empty') != (not posts[pid]['caption'].strip()): raise ValueError('Incorrect empty-caption status.')
  if set(r.get('scores',{}))!=set(bundle['dimensions']) or set(r.get('labels',{}))!=set(bundle['dimensions']):
   raise ValueError('Unexpected dimensions in returned predictions.')
  for d in bundle['dimensions']:
   scores=r['scores'][d]
   if set(scores)!=set(bundle['descriptions'][d]): raise ValueError('Missing or unexpected score labels.')
   if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=1 for v in scores.values()):
    raise ValueError('Scores must be finite values between zero and one.')
   expected=[l for l,v in scores.items() if r['status']=='predicted' and v>=bundle['thresholds'][d]]
   if not isinstance(r['labels'][d],list) or len(set(r['labels'][d]))!=len(r['labels'][d]) or set(r['labels'][d])!=set(expected):
    raise ValueError('Selected labels do not match recorded thresholds and scores.')
 return result


def reports(bundle,result,output):
 output=Path(output)
 rows=[]
 posts={p['post_id']:p for p in bundle['posts']}
 for r in result['predictions']:
  p=posts[r['post_id']]
  for d in bundle['dimensions']:
   for l,v in r['scores'][d].items():
    rows.append([r['post_id'],p['handle'],d,l,v,l in r['labels'][d],r['status'],r['caption_sha256']])
 with (output/'scores.csv').open('w',newline='',encoding='utf-8-sig') as f:
  writer=csv.writer(f);writer.writerow(['post_id','handle','dimension','label','score','selected','status','caption_sha256']);writer.writerows(rows)
 sections=[]
 for r in result['predictions']:
  p=posts[r['post_id']]
  details=''.join('<p><b>'+html.escape(d)+'</b>: '+html.escape('; '.join(r['labels'][d]) or '(none selected; review required)')+'</p>' for d in bundle['dimensions'])
  sections.append('<section><h2>'+html.escape(p['handle']+' | '+r['post_id'])+'</h2><pre>'+html.escape(p['caption'])+'</pre>'+details+'</section>')
 (output/'report.html').write_text('<!doctype html><meta charset="utf-8"><title>Caption predictions</title><style>body{font:16px system-ui;max-width:1000px;margin:30px auto;padding:15px}pre{white-space:pre-wrap}section{border-top:1px solid #ccc;padding:15px}h2{font-size:18px}</style><h1>mDeBERTa predictions — unconfirmed</h1><p>Scores and labels are experimental. No evidence extraction or human annotation is implied. Thresholds are provisional. Empty selections do not mean Unable to determine.</p>'+''.join(sections),encoding='utf-8')


def export_notebook(bundle, output):
 check_bundle(bundle)
 output=Path(output);output.mkdir(parents=True,exist_ok=True)
 write_json(output/'bundle.json',bundle)
 source=Path(__file__).read_text(encoding='utf-8')
 def code(s): return {'cell_type':'code','execution_count':None,'metadata':{},'outputs':[],'source':s.splitlines(keepends=True)}
 cells=[{'cell_type':'markdown','metadata':{},'source':['# BrandBridge mDeBERTa classification\n','Choose **Runtime → Change runtime type → GPU**, then run cells in order.\n','This notebook contains the selected original captions. It sends them to your Colab runtime.\n','No credentials or database connection are included. Predictions remain unconfirmed.\n']},
 code("import subprocess, sys\nprint('Installing model dependencies...', flush=True)\nsubprocess.run([sys.executable, '-m', 'pip', 'install', 'transformers>=4.51,<6', 'sentencepiece>=0.2,<1', 'huggingface-hub>=0.24,<2'], check=True)\nimport torch\nprint('PyTorch:', torch.__version__, 'CUDA:', torch.cuda.is_available())\nif not torch.cuda.is_available():\n    raise RuntimeError('Choose a GPU runtime, reconnect, and run again.')\n"),
 code('from pathlib import Path\nimport json, importlib.util\nPath("classifier_core.py").write_text('+repr(source)+', encoding="utf-8")\nspec = importlib.util.spec_from_file_location("classifier_core", "classifier_core.py")\ncore = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(core)\nbundle = json.loads('+repr(json.dumps(bundle,ensure_ascii=False))+')\ncore.check_bundle(bundle)\nprint("Selected captions:", len(bundle["posts"]), "Dimensions:", bundle["dimensions"])\n'),
 code('BATCH_SIZE = 2  # Reduce to 1 if GPU memory is insufficient.\nresult = core.infer(bundle, "colab_results", device="cuda", batch_size=BATCH_SIZE)\n'),
 code('import zipfile\nfrom google.colab import files\nwith zipfile.ZipFile("classification_results.zip", "w", zipfile.ZIP_DEFLATED) as archive:\n    for name in ("bundle.json", "results.json", "scores.csv", "report.html"):\n        archive.write(Path("colab_results") / name, name)\nfiles.download("classification_results.zip")\nprint("On your Mac: open the classification window, choose the original bundle.json, then Import Colab results ZIP.")\n')]
 notebook={'nbformat':4,'nbformat_minor':5,'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},'colab':{'name':'BrandBridge_mDeBERTa.ipynb'},'accelerator':'GPU'},'cells':cells}
 write_json(output/'BrandBridge_mDeBERTa.ipynb',notebook)
 return output/'BrandBridge_mDeBERTa.ipynb'


def import_returned(bundle_path, archive_path, output):
 bundle=check_bundle(read_json(bundle_path))
 output=Path(output)
 if output.exists(): raise ValueError('Import destination must be new; existing results are never overwritten.')
 with zipfile.ZipFile(archive_path) as z:
  names=z.namelist()
  if names.count('results.json')!=1 or names.count('bundle.json')!=1: raise ValueError('ZIP requires exactly one results.json and bundle.json at its root.')
  if any(z.getinfo(n).file_size>100_000_000 for n in ('results.json','bundle.json')): raise ValueError('Result file exceeds import size limit.')
  returned_bundle=json.loads(z.read('bundle.json'))
  if returned_bundle!=bundle: raise ValueError('Returned source bundle differs from the original export.')
  result=json.loads(z.read('results.json'))
  validate_results(bundle,result)
 # Do not extract arbitrary ZIP paths or trust returned HTML.
 output.mkdir(parents=True)
 write_json(output/'bundle.json',bundle);write_json(output/'results.json',result)
 reports(bundle,result,output)
 write_json(output/'import_receipt.json',{'imported_at':now(),'bundle_hash':bundle['bundle_hash'],'archive_sha256':hashlib.sha256(Path(archive_path).read_bytes()).hexdigest(),'storage':'local prediction run; no database writes'})
 return output
