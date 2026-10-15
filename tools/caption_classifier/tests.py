"""Meaningful portable-contract tests; no expensive model downloads."""
import copy
import json
import tempfile
import unittest
import types
import math
from unittest.mock import patch
import zipfile
from pathlib import Path
from . import core


class PortableTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.source=self.root/'source.json'
  core.write_json(self.source,{'posts':[{'post_id':'a','handle':'one','caption':'मेरा sunscreen अच्छा है 🧴'},{'post_id':'b','handle':'two','caption':''},{'post_id':'c','handle':'one','caption':'A recipe tutorial.'}]})
  self.bundle=core.prepare(self.source)
 def tearDown(self):self.tmp.cleanup()
 def result(self):
  predictions=[]
  for p in self.bundle['posts']:
   scores={d:{l:.1 for l in self.bundle['descriptions'][d]} for d in self.bundle['dimensions']}
   if p['caption']: scores['Topic']['Beauty & personal care']=.9
   predictions.append({'post_id':p['post_id'],'caption_sha256':p['caption_sha256'],'scores':scores,
      'labels':{d:[l for l,v in scores[d].items() if p['caption'] and v>=.5] for d in scores},
      'status':'predicted' if p['caption'] else 'skipped_empty'})
  return {k:self.bundle[k] for k in ('format','run_id','bundle_hash','model_id','dimensions','thresholds')} | {'inference_run_id':'11111111-1111-4111-8111-111111111111','revision_requested':self.bundle['revision_requested'],'revision_resolved':'a'*40,'predictions':predictions}
 def test_selection_and_hashes(self):
  b=core.prepare(self.source,dimensions=['Topic'],handles=['@one'],post_ids=['a','b'])
  self.assertEqual([p['post_id'] for p in b['posts']],['a'])
  self.assertEqual(core.caption_hash('मेरा sunscreen अच्छा है 🧴'),b['posts'][0]['caption_sha256'])
  one=core.prepare(self.source,limit=1,seed=9);two=core.prepare(self.source,limit=1,seed=9)
  self.assertEqual(one['posts'],two['posts'])
 def test_source_tamper_and_invalid_threshold(self):
  b=copy.deepcopy(self.bundle);b['posts'][0]['caption']='changed'
  with self.assertRaises(ValueError):core.check_bundle(b)
  with self.assertRaises(ValueError):core.prepare(self.source,topic_threshold=float('nan'))
 def test_complete_return_and_duplicate_rejection(self):
  r=self.result();core.validate_results(self.bundle,r)
  r['predictions'][1]=copy.deepcopy(r['predictions'][0])
  with self.assertRaises(ValueError):core.validate_results(self.bundle,r)
 def test_score_and_label_integrity(self):
  for mutation in ['score','label','hash','dimension']:
   r=self.result()
   if mutation=='score':r['predictions'][0]['scores']['Topic']['Beauty & personal care']=float('nan')
   elif mutation=='label':r['predictions'][0]['labels']['Topic']=[]
   elif mutation=='hash':r['predictions'][0]['caption_sha256']='bad'
   else:r['predictions'][0]['scores']['Subject']={}
   with self.assertRaises(ValueError):core.validate_results(self.bundle,r)
 def test_import_regenerates_reports_and_does_not_extract_paths(self):
  b=self.root/'bundle.json';core.write_json(b,self.bundle)
  archive=self.root/'return.zip'
  with zipfile.ZipFile(archive,'w') as z:
   z.writestr('bundle.json',json.dumps(self.bundle));z.writestr('results.json',json.dumps(self.result()))
   z.writestr('../escape.txt','bad');z.writestr('report.html','<script>bad</script>')
  out=core.import_returned(b,archive,self.root/'imported')
  self.assertTrue((out/'scores.csv').exists());self.assertFalse((self.root/'escape.txt').exists())
  self.assertNotIn('<script>',(out/'report.html').read_text())
  with self.assertRaises(ValueError):core.import_returned(b,archive,out)
 def test_notebook_has_no_project_dependency_and_code_compiles(self):
  nb=core.read_json(core.export_notebook(self.bundle,self.root/'export'))
  self.assertEqual(nb['nbformat'],4)
  for cell in nb['cells']:
   if cell['cell_type']=='code':compile(''.join(cell['source']),'<notebook>','exec')
  first=''.join(nb['cells'][1]['source'])
  self.assertNotIn('PROJECT',first);self.assertIn('print(',first)
  runtime={}
  code=''.join(nb['cells'][2]['source'])
  # Initialization is self-contained outside Colab, without executing inference.
  import os
  old=os.getcwd()
  try:
   os.chdir(self.root);exec(code,runtime)
   self.assertEqual(runtime['bundle'],self.bundle)
  finally:os.chdir(old)
 def test_windows_keep_unicode_and_long_tail(self):
  calls=[]
  class Tokenizer:
   def __call__(self,text,**kwargs):
    calls.append(kwargs)
    return {'offset_mapping':[(i,i+1) for i in range(len(text))]}
  text='हिन्दी🧴'+('x'*674)
  windows=core.token_windows(text,Tokenizer(),100,20)
  self.assertEqual(windows[-1]['end'],len(text))
  self.assertTrue(all(w['text']==text[w['start']:w['end']] for w in windows))
  self.assertFalse(calls[0]['truncation'])
  self.assertFalse(calls[0]['verbose'])
  self.assertTrue(all(len(w['text'])<=100 for w in windows))
  covered={index for w in windows for index in range(w['start'],w['end'])}
  self.assertEqual(covered,set(range(len(text))))

 def test_inference_plumbing_with_mock_nli_backend(self):
  # Exercise device routing, nonstandard NLI class indices, batching, blank handling,
  # reports and completed-result validation without claiming real model accuracy.
  class Tensor:
   def __init__(self,rows):self.rows=rows;self.shape=(len(rows),len(rows[0]) if rows and isinstance(rows[0],list) else 0)
   def to(self,device):return self
   def cpu(self):return self
   def tolist(self):return self.rows
   def __getitem__(self,key):
    _,cols=key
    if isinstance(cols,list):return Tensor([[row[i] for i in cols] for row in self.rows])
    return Tensor([row[cols] for row in self.rows])
  class Tokenizer:
   model_max_length=512;init_kwargs={'_commit_hash':'a'*40}
   @classmethod
   def from_pretrained(cls,*args,**kwargs):return cls()
   def num_special_tokens_to_add(self,pair=True):return 3
   def __call__(self,text,other=None,**kwargs):
    if isinstance(text,list):return {'input_ids':Tensor([[1,2,3] for t in text])}
    result={'input_ids':list(range(len(text)))}
    if kwargs.get('return_offsets_mapping'):result['offset_mapping']=[(i,i+1) for i in range(len(text))]
    return result
  class Model:
   config=types.SimpleNamespace(_commit_hash='a'*40,id2label={0:'entailment',1:'neutral',2:'contradiction'},max_position_embeddings=512)
   @classmethod
   def from_pretrained(cls,*args,**kwargs):return cls()
   def to(self,device):return self
   def eval(self):return self
   def __call__(self,**kwargs):return types.SimpleNamespace(logits=Tensor([[3.,0.,-3.] for r in kwargs['input_ids'].rows]))
  class Context:
   def __enter__(self):pass
   def __exit__(self,*args):pass
  def softmax(t,dim):
   return Tensor([[math.exp(v)/sum(math.exp(x) for x in row) for v in row] for row in t.rows])
  torch=types.SimpleNamespace(__version__='test-double',inference_mode=Context,softmax=softmax,
     backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda:False)))
  transformers=types.SimpleNamespace(__version__='test-double',AutoTokenizer=Tokenizer,AutoModelForSequenceClassification=Model)
  with patch.dict('sys.modules',{'torch':torch,'transformers':transformers}):
   result=core.infer(self.bundle,self.root/'run',progress=lambda *a,**k:None)
   self.assertEqual(result['predictions'][1]['status'],'skipped_empty')
   self.assertGreater(result['predictions'][0]['scores']['Topic']['Beauty & personal care'],.99)
   self.assertTrue((self.root/'run/results.json').exists())
   with self.assertRaises(ValueError):core.infer(self.bundle,self.root/'mps',device='mps',progress=lambda *a,**k:None)

if __name__=='__main__':unittest.main()
