"""Dataset/reference/evaluation invariants with isolated SQL storage."""
import copy
import sqlalchemy as sa
from sqlalchemy.orm import Session
from . import storage_tests
from . import core
from .datasets import Datasets,reference_candidates
from .evaluation import Evaluations,measures

class WorkspaceTests(storage_tests.StorageTests):
 def setUp(self):
  super().setUp();self.datasets=Datasets(self.engine);self.evaluations=Evaluations(self.engine)
  self.dataset_id=self.datasets.create('Pilot','Tester',core.read_json(self.source),'json',{'file_name':'source.json'})
 def reviews(self):
  return [dict(post_id=p['post_id'],caption_sha256=p['caption_sha256'],status='Saved',annotation_origin='human independent',revision=1,decision_id='review-'+p['post_id'],reviewer='A',labels={'Topic':['Beauty & personal care'],'Purpose':['Review/evaluation']}) for p in self.bundle['posts'] if p['caption']]
 def test_snapshot_export_and_dimension_coverage(self):
  export=self.datasets.export(self.dataset_id)
  self.assertEqual(export['posts'][0]['caption'],self.bundle['posts'][0]['caption'])
  reviews=self.reviews();reviews[0]['labels']['Purpose']=['Unable to determine']
  cov=self.datasets.coverage(self.dataset_id,reviews)
  self.assertEqual(cov['Topic']['included'],2);self.assertEqual(cov['Purpose']['included'],1)
  self.assertEqual(cov['Purpose']['excluded_reasons']['dimension_unresolved'],1)
 def test_reference_versions_freeze_prior_decisions(self):
  from .models import ReferenceLabel,ReferenceSet
  reviews=self.reviews();one=self.datasets.freeze_reference(self.dataset_id,'Reference','Tester',reviews)
  reviews[0]['labels']['Topic']=['Fashion & accessories'];reviews[0]['revision']=2
  two=self.datasets.freeze_reference(self.dataset_id,'Reference','Tester',reviews)
  self.assertEqual((one['version'],two['version']),(1,2))
  with Session(self.engine) as s:
   labels=s.scalars(sa.select(ReferenceLabel).where(ReferenceLabel.reference_id==__import__('uuid').UUID(one['id']))).all()
   self.assertTrue(all(l.labels==['Beauty & personal care'] for l in labels if l.dimension=='Topic'))
   old=s.get(ReferenceSet,__import__('uuid').UUID(one['id']));self.assertEqual(old.source_reviews[0]['revision'],1)
 def test_conflict_independence_status_and_caption_mismatch(self):
  reviews=self.reviews();conflict=copy.deepcopy(reviews[0]);conflict['reviewer']='B';conflict['labels']['Topic']=['Food & beverages']
  coverage=self.datasets.coverage(self.dataset_id,reviews+[conflict]);self.assertEqual(coverage['Topic']['conflicts'],1)
  selected=self.datasets.coverage(self.dataset_id,reviews+[conflict],reviewer='A');self.assertEqual(selected['Topic']['included'],2)
  reviews[0]['annotation_origin']='AI-assisted'
  self.assertEqual(self.datasets.coverage(self.dataset_id,reviews)['Topic']['included'],1)
  self.assertEqual(self.datasets.coverage(self.dataset_id,reviews,independent=False)['Topic']['included'],2)
  reviews[0]['caption_sha256']='wrong'
  self.assertEqual(self.datasets.coverage(self.dataset_id,reviews,independent=False)['Topic']['excluded_reasons']['caption_hash_mismatch'],1)
  reviews[1]['status']='Draft'
  self.assertEqual(self.datasets.coverage(self.dataset_id,reviews)['Topic']['included'],0)
 def test_bundle_dataset_link_and_mismatch_rejection(self):
  from .storage import store
  from .models import Run
  path=self.root/'dataset.json';core.write_json(path,self.datasets.export(self.dataset_id))
  bundle=core.prepare(path);result=self.result()
  for k in ('run_id','bundle_hash'):result[k]=bundle[k]
  receipt=store(self.engine,bundle,result,'Tester')
  with Session(self.engine) as s:self.assertEqual(str(s.get(Run,__import__('uuid').UUID(receipt['run_id'])).dataset_id),self.dataset_id)
  bad=copy.deepcopy(bundle);bad['source_dataset_hash']='changed';bad['bundle_hash']=core.digest({k:v for k,v in bad.items() if k!='bundle_hash'})
  result=copy.deepcopy(result);result['bundle_hash']=bad['bundle_hash'];result['inference_run_id']='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
  with self.assertRaises(ValueError):store(self.engine,bad,result,'Tester')
 def test_comparison_common_subset_and_audit(self):
  from .storage import store
  from .models import Comparison
  reference=self.datasets.freeze_reference(self.dataset_id,'Reference','Tester',self.reviews())
  first=self.result();store(self.engine,self.bundle,first,'Tester')
  second=copy.deepcopy(first);second['inference_run_id']='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
  second['predictions'][0]['scores']['Topic']['Beauty & personal care']=.1
  second['predictions'][0]['labels']['Topic']=[]
  store(self.engine,self.bundle,second,'Tester')
  compared=self.evaluations.compare(reference['id'],[first['inference_run_id'],second['inference_run_id']],['Topic'],'Tester')
  self.assertEqual(compared['runs'][first['inference_run_id']]['metrics']['Topic']['captions'],2)
  self.assertEqual(compared['runs'][first['inference_run_id']]['metrics']['Topic']['micro']['f1'],1.)
  self.assertLess(compared['runs'][second['inference_run_id']]['metrics']['Topic']['micro']['f1'],1.)
  self.assertEqual(len(compared['runs'][second['inference_run_id']]['errors']),1)
  with Session(self.engine) as s:self.assertEqual(s.scalar(sa.select(sa.func.count()).select_from(Comparison)),1)
 def test_reference_schema_mismatch_excluded(self):
  reviews=self.reviews();reviews[0]['source_label_schema']={'topics':['Food & beverages']}
  coverage=self.datasets.coverage(self.dataset_id,reviews)
  self.assertEqual(coverage['Topic']['excluded_reasons']['label_schema_mismatch'],1)
 def test_metrics_hand_calculation(self):
  m=measures([(['a'],['a','b']),(['b'],[])],['a','b'])
  self.assertEqual(m['micro']['tp'],1);self.assertEqual(m['micro']['fp'],1);self.assertEqual(m['micro']['fn'],1)
  self.assertEqual(m['micro']['f1'],.5)

 def test_explicit_human_review_modes_filter_without_relabelling(self):
  reviews=self.reviews()
  reviews[0]['annotation_origin']='AI-assisted'
  reviews[0]['human_confirmed']=True
  independent=self.datasets.coverage(self.dataset_id,reviews,origin_mode='independent_human')
  assisted=self.datasets.coverage(self.dataset_id,reviews,origin_mode='ai_assisted_human')
  self.assertEqual(independent['Topic']['included'],1)
  self.assertEqual(assisted['Topic']['included'],1)
  self.assertEqual(assisted['Topic']['origins']['AI-assisted'],1)
  frozen=self.datasets.freeze_reference(self.dataset_id,'Assisted reviewed','Tester',reviews,origin_mode='ai_assisted_human')
  reference=self.datasets.references(self.dataset_id)[0]
  self.assertEqual(reference['id'],frozen['id'])
  self.assertEqual(reference['options']['review_mode'],'ai_assisted_human')
  self.assertFalse(reference['options']['independent_only'])
  self.assertEqual(reviews[0]['annotation_origin'],'AI-assisted')

 def test_dataset_remembers_reference_review_preference(self):
  did=self.datasets.create('Assisted collection','Tester',core.read_json(self.source),'json',
                           {'reference_review_mode':'ai_assisted_human'})
  self.assertEqual(self.datasets.export(did)['source_info']['reference_review_mode'],'ai_assisted_human')
  row=next(row for row in self.datasets.list() if row['id']==did)
  self.assertEqual(row['reference_review_mode'],'ai_assisted_human')

 def test_review_modes_reject_unconfirmed_and_unknown_origins(self):
  reviews=self.reviews()
  reviews[0].update(annotation_origin='AI-assisted',human_confirmed=False)
  reviews[1]['annotation_origin']='unknown'
  for mode in ('ai_assisted_human','independent_human'):
   self.assertEqual(self.datasets.coverage(self.dataset_id,reviews,origin_mode=mode)['Topic']['included'],0)
  reviews[0]['human_confirmed']=True
  reviews[0]['status']='Needs another look'
  self.assertEqual(self.datasets.coverage(self.dataset_id,reviews,origin_mode='ai_assisted_human')['Topic']['included'],0)
  with self.assertRaises(ValueError):self.datasets.coverage(self.dataset_id,reviews,origin_mode='invalid')

if __name__=='__main__':__import__('unittest').main()
