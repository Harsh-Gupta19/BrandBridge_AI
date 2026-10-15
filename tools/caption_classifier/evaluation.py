"""Compare saved runs on the same reference-version and caption intersection."""
from uuid import UUID
import sqlalchemy as sa
from sqlalchemy.orm import Session
from . import core
from .storage import backend_path
from .datasets import person


def measures(pairs,labels):
 counts={l:{'tp':0,'fp':0,'fn':0} for l in labels};exact=0
 for truth,predicted in pairs:
  truth=set(truth);predicted=set(predicted);exact+=truth==predicted
  for label,c in counts.items():
   c['tp']+=label in truth and label in predicted
   c['fp']+=label not in truth and label in predicted
   c['fn']+=label in truth and label not in predicted
 def metrics(tp,fp,fn):
  precision=tp/(tp+fp) if tp+fp else 0.
  recall=tp/(tp+fn) if tp+fn else 0.
  return {'tp':tp,'fp':fp,'fn':fn,'precision':precision,'recall':recall,'f1':2*precision*recall/(precision+recall) if precision+recall else 0.}
 per_label={label:metrics(**c)|{'support':c['tp']+c['fn']} for label,c in counts.items()}
 tp=sum(c['tp'] for c in counts.values());fp=sum(c['fp'] for c in counts.values());fn=sum(c['fn'] for c in counts.values())
 supported=[m for m in per_label.values() if m['support']]
 return {'captions':len(pairs),'micro':metrics(tp,fp,fn),
         'macro_f1_supported_labels':sum(m['f1'] for m in supported)/len(supported) if supported else None,
         'exact_set_accuracy':exact/len(pairs) if pairs else None,'per_label':per_label,
         'zero_division':'precision/recall/F1 use 0 when denominator is zero; absent labels are omitted from supported macro F1'}


class Evaluations:
 def __init__(self,engine):backend_path();self.engine=engine
 def runs(self):
  from .models import Run,Configuration
  with Session(self.engine) as s:
   return [dict(id=str(r.id),dataset_id=str(r.dataset_id) if r.dataset_id else None,posts=r.post_count,model=c.model_id,revision=c.model_revision,configuration_id=str(c.id),dimensions=c.specification['dimensions'],thresholds=c.specification['thresholds'],imported_at=str(r.imported_at)) for r,c in s.execute(sa.select(Run,Configuration).join(Configuration,Run.configuration_id==Configuration.id).order_by(Run.imported_at.desc()))]
 def compare(self,reference_id,run_ids,dimensions,operator,split_id=None,partition=None):
  from .models import ReferenceSet,ReferenceLabel,Run,Configuration,Item,Comparison
  run_ids=list(dict.fromkeys(run_ids));dimensions=list(dict.fromkeys(dimensions))
  if not run_ids or not dimensions or any(d not in core.DESCRIPTIONS for d in dimensions):raise ValueError('Choose saved runs and Topic/Purpose dimensions.')
  scope=None
  if split_id is not None:
   from tools.dataset_preparation.service import Preparation
   from tools.dataset_preparation.logic import PARTITIONS
   if partition not in PARTITIONS:raise ValueError('Choose a valid split partition.')
   data,frozen=Preparation(self.engine).load(split_id)
   if data['reference']['id']!=reference_id:raise ValueError('Split/reference mismatch.')
   scope={pid for pid,value in frozen['membership'].items() if value==partition}
  with Session(self.engine) as s,s.begin():
   ref=s.get(ReferenceSet,UUID(reference_id))
   if ref is None:raise ValueError('Reference version not found.')
   refs=list(s.scalars(sa.select(ReferenceLabel).where(ReferenceLabel.reference_id==ref.id)))
   truths={(r.post_id,r.caption_hash,r.dimension):r for r in refs if r.dimension in dimensions and (scope is None or r.post_id in scope)}
   predictions={};configurations={};missing={}
   for rid in run_ids:
    run=s.get(Run,UUID(rid))
    if run is None:raise ValueError('Run not found: '+rid)
    if scope is not None:
     provenance=run.metadata_json.get('source_split',{})
     if provenance.get('split_id')!=split_id or provenance.get('partition')!=partition or str(run.dataset_id)!=str(ref.dataset_id):raise ValueError('Run does not belong to the selected split/partition.')
    config=s.get(Configuration,run.configuration_id)
    if config.policy_version!='2.0':raise ValueError('Incompatible policy version for run '+rid)
    for d in dimensions:
     if d not in config.specification['dimensions'] or set(config.specification['descriptions'][d])!=set(core.DESCRIPTIONS[d]):
      raise ValueError('Selected run has a different dimension/label catalogue: '+rid)
    rows=s.scalars(sa.select(Item).where(Item.run_id==run.id)).all()
    if scope is not None and any(item.post_id not in scope for item in rows):raise ValueError('Prediction items fall outside the selected partition.')
    predictions[rid]={(i.post_id,i.caption_hash,d):i.prediction_metadata.get('labels',{}).get(d,[]) for i in rows for d in dimensions if i.prediction_metadata.get('status')=='predicted' and d in i.prediction_metadata.get('labels',{})}
    configurations[rid]={'model_id':config.model_id,'model_revision':config.model_revision,'fingerprint':config.fingerprint,'configuration':config.specification,'payload_hash':run.payload_hash}
    missing[rid]={d:sum(key not in predictions[rid] for key in truths if key[2]==d) for d in dimensions}
   common=set(truths)
   for predicted in predictions.values():common &= set(predicted)
   per_dimension={d:sorted(k for k in common if k[2]==d) for d in dimensions}
   if not any(per_dimension.values()):raise ValueError('No common, exact-caption, completed reference/prediction pairs. Check coverage, captions and dimensions.')
   result={'reference_id':str(ref.id),'reference_version':ref.version,'reference_hash':ref.reference_hash,'reference_options':ref.options,
           'dataset_id':str(ref.dataset_id),'dimensions':dimensions,'reference_coverage':ref.coverage,
           'evaluation_rule':'same post_id + caption_hash + dimension, intersection across all selected runs',
           'missing_reference_matches_by_run':missing,'common_keys':{d:[list(k) for k in keys] for d,keys in per_dimension.items()},'runs':{}}
   if scope is not None:
    result['split']={'id':split_id,'partition':partition,'captions':len(scope),'eligible_reference_counts':{d:sum(k[2]==d for k in truths) for d in dimensions}}
   for rid in run_ids:
    metrics={};errors=[]
    for d,keys in per_dimension.items():
     pairs=[(truths[k].labels,predictions[rid][k]) for k in keys]
     metrics[d]=measures(pairs,list(core.DESCRIPTIONS[d]))
     for k in keys:
      truth=set(truths[k].labels);pred=set(predictions[rid][k])
      if truth!=pred:errors.append({'post_id':k[0],'caption_hash':k[1],'dimension':d,'reference':sorted(truth),'prediction':sorted(pred),'missed_labels':sorted(truth-pred),'extra_labels':sorted(pred-truth)})
    result['runs'][rid]={'identity':configurations[rid],'metrics':metrics,'errors':errors}
   specification={'dimensions':dimensions,'rule':result['evaluation_rule'],'reference_hash':ref.reference_hash}
   if scope is not None:specification['split']=result['split']
   comparison=Comparison(dataset_id=ref.dataset_id,reference_id=ref.id,run_ids=run_ids,specification=specification,results=result,created_by=person(operator))
   s.add(comparison);s.flush();result['comparison_id']=str(comparison.id)
   comparison.results=dict(result)
   from sqlalchemy.orm.attributes import flag_modified
   flag_modified(comparison,'results')
   return result
 def history(self,dataset_id):
  from .models import Comparison
  with Session(self.engine) as s:return [dict(id=str(c.id),reference_id=str(c.reference_id),run_ids=c.run_ids,created_at=str(c.created_at)) for c in s.scalars(sa.select(Comparison).where(Comparison.dataset_id==UUID(dataset_id)).order_by(Comparison.created_at.desc()))]
