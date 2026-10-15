"""Immutable caption datasets and dimension-specific, versioned reference snapshots."""
import copy
from uuid import UUID
import sqlalchemy as sa
from sqlalchemy.orm import Session
from . import core
from .storage import backend_path

REVIEW_MODES = {
 'Independent human-reviewed': 'independent_human',
 'AI-assisted, human-reviewed': 'ai_assisted_human',
 'All saved origins (exploratory)': 'all_saved',
}
REVIEW_SCOPES = {
 'All matching annotation tasks': 'all_matching_tasks',
 'Selected annotation task only': 'selected_task',
}


def review_mode(value, independent=True):
 """Keep legacy callers valid while allowing exact provenance selection."""
 mode=value if value is not None else ('independent_human' if independent else 'all_saved')
 if mode not in REVIEW_MODES.values():raise ValueError('Unknown reference review mode.')
 return mode


def person(value):
 value=value.strip()
 if not value or len(value)>160:raise ValueError('Operator must contain 1 to 160 characters.')
 return value


def title(value):
 value=value.strip()
 if not value or len(value)>200:raise ValueError('Name must contain 1 to 200 characters.')
 return value


def normalize_posts(document):
 rows=document.get('posts') if isinstance(document,dict) else document
 if not isinstance(rows,list) or not rows:raise ValueError('Source needs a nonempty posts list.')
 normalized=[];seen=set()
 for raw in rows:
  pid=str(raw.get('post_id') or raw.get('id') or '')
  text=raw.get('caption') or ''
  if not pid or len(pid)>250 or pid in seen or not isinstance(text,str):raise ValueError('Invalid/duplicate post ID or caption.')
  hash_value=core.caption_hash(text)
  supplied=raw.get('caption_sha256') or raw.get('caption_hash')
  if supplied and supplied!=hash_value:raise ValueError('Source caption hash mismatch for '+pid)
  seen.add(pid)
  normalized.append(dict(raw,post_id=pid,caption=text,caption_sha256=hash_value))
 return normalized


def dataset_hash(posts):return core.digest(sorted((p['post_id'],p['caption_sha256']) for p in posts))


def lock(session,value):
 if session.bind.dialect.name=='postgresql':
  key=int.from_bytes(bytes.fromhex(core.digest(value))[:8],'big',signed=True)
  session.execute(sa.text('SELECT pg_advisory_xact_lock(:key)'),{'key':key})


def preserve_shared_creators(session, posts):
 """Snapshot known internal collaborators via shared platform content identity.

 Never turn social handles into invented creator IDs. Only existing database IDs
 with the same platform/post ID are added; JSON-provided associations are retained.
 """
 from app.models import CreatorContentItem,SocialAccount
 keys={(str(p.get('platform')),str(p['external_content_id'])) for p in posts if p.get('platform') and p.get('external_content_id')}
 if not keys:return posts
 query=sa.select(CreatorContentItem.external_content_id,CreatorContentItem.creator_id,SocialAccount.platform).join(SocialAccount,SocialAccount.id==CreatorContentItem.social_account_id).where(CreatorContentItem.external_content_id.in_({key[1] for key in keys}))
 known={}
 for external,cid,platform in session.execute(query):
  known.setdefault((str(platform),str(external)),set()).add(str(cid))
 for post in posts:
  key=(str(post.get('platform')),str(post.get('external_content_id')))
  if key in known:
   post['collaborative_creator_ids']=sorted(known[key]|set(post.get('collaborative_creator_ids',[])))
 return posts


class Datasets:
 def __init__(self,engine):
  backend_path();self.engine=engine
 def create(self,name,operator,document,source_kind,source_info):
  from .models import Dataset,DatasetItem
  name=title(name);operator=person(operator)
  if source_kind not in ('annotation_task','database','json'):raise ValueError('Unsupported source kind.')
  posts=normalize_posts(document)
  schema=document.get('label_schema',{}) if isinstance(document,dict) else {}
  with Session(self.engine) as s,s.begin():
   if source_kind=='annotation_task':posts=preserve_shared_creators(s,posts)
   ds=Dataset(name=name,content_hash=dataset_hash(posts),source_kind=source_kind,source_info=copy.deepcopy(source_info),label_schema=copy.deepcopy(schema),created_by=operator)
   s.add(ds);s.flush()
   s.add_all([DatasetItem(dataset_id=ds.id,post_id=p['post_id'],caption_hash=p['caption_sha256'],caption=p['caption'],ordinal=i,snapshot=p) for i,p in enumerate(posts)])
   return str(ds.id)
 def list(self):
  from .models import Dataset,DatasetItem
  with Session(self.engine) as s:
   return [dict(id=str(d.id),name=d.name,source=d.source_kind,reference_review_mode=d.source_info.get('reference_review_mode'),reference_review_scope=d.source_info.get('reference_review_scope'),content_hash=d.content_hash,created_at=str(d.created_at),posts=s.scalar(sa.select(sa.func.count()).select_from(DatasetItem).where(DatasetItem.dataset_id==d.id))) for d in s.scalars(sa.select(Dataset).order_by(Dataset.created_at.desc()))]
 def export(self,dataset_id):
  from .models import Dataset,DatasetItem
  with Session(self.engine) as s:
   d=s.get(Dataset,UUID(dataset_id))
   if d is None:raise ValueError('Dataset not found.')
   posts=[i.snapshot for i in s.scalars(sa.select(DatasetItem).where(DatasetItem.dataset_id==d.id).order_by(DatasetItem.ordinal))]
   return dict(format='brandbridge-classification-dataset-v1',dataset_id=str(d.id),dataset_hash=d.content_hash,name=d.name,source_kind=d.source_kind,source_info=d.source_info,label_schema=d.label_schema,posts=posts)
 def task_list(self):
  from tools.annotation_facility.service import Service
  from sqlalchemy.orm import sessionmaker
  return Service(sessionmaker(self.engine)).tasks()
 def task_source(self,task_id):
  from tools.annotation_facility.service import Service
  from sqlalchemy.orm import sessionmaker
  return Service(sessionmaker(self.engine)).task_export(task_id)
 def preview_database(self,filters,limit=500):
  # Reuse the annotation facility's eligibility query and snapshot mapping. No task is created.
  from tools.annotation_facility.service import source_query,snapshot
  from app.models import CreatorContentItem
  if not 1<=limit<=10000:raise ValueError('Preview limit must be 1 to 10000; refine filters for larger datasets.')
  with Session(self.engine) as s:
   query=source_query(filters)
   count=s.scalar(sa.select(sa.func.count()).select_from(query.subquery()))
   rows=s.execute(query.order_by(CreatorContentItem.id).limit(limit)).all()
   return {'total':count,'posts':[snapshot(*r) for r in rows]}
 def freeze_database_selection(self,name,operator,filters,selected,source_info=None):
  from tools.annotation_facility.service import source_query,snapshot
  from app.models import CreatorContentItem
  # Revalidate all chosen IDs/eligibility and caption hashes in the same transaction as snapshot insertion.
  from .models import Dataset,DatasetItem
  expected=normalize_posts(selected);ids=[UUID(p['post_id']) for p in expected]
  if not ids:raise ValueError('Select posts first.')
  with Session(self.engine) as s,s.begin():
   query=source_query(filters).where(CreatorContentItem.id.in_(ids)).with_for_update(of=CreatorContentItem)
   current={str(r[0].id):snapshot(*r) for r in s.execute(query).all()}
   if set(current)!=set(p['post_id'] for p in expected):raise ValueError('Selection eligibility changed. Preview again.')
   for p in expected:
    if core.caption_hash(current[p['post_id']]['caption'])!=p['caption_sha256']:raise ValueError('Caption changed since preview. Preview again.')
   posts=normalize_posts([current[p['post_id']] for p in expected])
   posts=preserve_shared_creators(s,posts)
   d=Dataset(name=title(name),content_hash=dataset_hash(posts),source_kind='database',source_info=copy.deepcopy(source_info or {'filters':filters}),label_schema={},created_by=person(operator))
   s.add(d);s.flush()
   s.add_all([DatasetItem(dataset_id=d.id,post_id=p['post_id'],caption_hash=p['caption_sha256'],caption=p['caption'],ordinal=i,snapshot=p) for i,p in enumerate(posts)])
   return str(d.id)
 def current_reviews(self,dataset_id,review_scope=None):
  return self.reviews_for_source(self.export(dataset_id),review_scope)
 def reviews_for_source(self,data,review_scope=None):
  """Read matching source IDs without creating tasks, datasets or references."""
  from tools.annotation_facility.models import Item,Decision,Task
  scope=review_scope or data.get('source_info',{}).get('reference_review_scope','selected_task')
  if scope not in REVIEW_SCOPES.values():raise ValueError('Unknown annotation review scope.')
  ids=[]
  for p in data['posts']:
   try:ids.append(UUID(p['post_id']))
   except ValueError:pass
  if not ids:return []
  task_id=data.get('source_info',{}).get('task_id') if data.get('source_kind')=='annotation_task' and scope=='selected_task' else None
  query=sa.select(Item,Decision,Task).join(Decision,Decision.item_id==Item.id).join(Task,Task.id==Item.task_id).where(Item.source_id.in_(ids))
  if task_id:query=query.where(Task.id==UUID(task_id))
  reviews=[]
  with Session(self.engine) as s:
   for item,decision,task in s.execute(query).all():
    reviews.append(dict(decision.payload,post_id=str(item.source_id),caption_sha256=item.caption_hash,
     decision_id=str(decision.id),revision=decision.revision,reviewer=decision.reviewer,
     annotation_origin=decision.origin,status=decision.status,task_id=str(task.id),
     source_label_schema=task.label_schema,updated_at=str(decision.updated_at)))
  return reviews
 def reviewed_selection(self,document,source_kind,source_info,origin_mode,reviewer='',review_scope='all_matching_tasks',require_both=False):
  data=dict(posts=normalize_posts(document),source_kind=source_kind,source_info=source_info)
  labels,coverage=reference_candidates(data,self.reviews_for_source(data,review_scope),reviewer,origin_mode=origin_mode)
  dimensions={}
  for label in labels:dimensions.setdefault(label['post_id'],set()).add(label['dimension'])
  selected=[p['post_id'] for p in data['posts'] if len(dimensions.get(p['post_id'],set())) >= (2 if require_both else 1)]
  return {'post_ids':selected,'coverage':coverage,'review_scope':review_scope,'review_mode':origin_mode,'require_both':require_both}
 def coverage(self,dataset_id,reviews=None,reviewer='',independent=True,origin_mode=None,review_scope=None):
  data=self.export(dataset_id)
  reviews=self.current_reviews(dataset_id,review_scope) if reviews is None else reviews
  return reference_candidates(data,reviews,reviewer,independent,origin_mode)[1]
 def freeze_reference(self,dataset_id,name,operator,reviews=None,reviewer='',independent=True,source_info=None,origin_mode=None,review_scope=None):
  from .models import ReferenceSet,ReferenceLabel
  data=self.export(dataset_id)
  scope=review_scope or data['source_info'].get('reference_review_scope','selected_task')
  from_database=reviews is None
  reviews=self.current_reviews(dataset_id,scope) if from_database else reviews
  mode=review_mode(origin_mode,independent)
  labels,coverage=reference_candidates(data,reviews,reviewer,independent,mode)
  with Session(self.engine) as s,s.begin():
   lock(s,'reference:'+dataset_id)
   version=(s.scalar(sa.select(sa.func.max(ReferenceSet.version)).where(ReferenceSet.dataset_id==UUID(dataset_id))) or 0)+1
   options={'reviewer':reviewer,'independent_only':mode=='independent_human','source_info':source_info or {'kind':'current database annotation decisions'}}
   if origin_mode is not None:options['review_mode']=mode
   options['review_scope']=scope if from_database else 'external_reviews'
   ref=ReferenceSet(dataset_id=UUID(dataset_id),version=version,name=title(name),options=options,coverage=coverage,source_reviews=copy.deepcopy(reviews),reference_hash=core.digest({'labels':labels,'options':options,'dataset_hash':data['dataset_hash']}),created_by=person(operator))
   s.add(ref);s.flush()
   s.add_all([ReferenceLabel(reference_id=ref.id,post_id=l['post_id'],caption_hash=l['caption_sha256'],dimension=l['dimension'],labels=l['labels'],provenance=l['provenance']) for l in labels])
   return {'id':str(ref.id),'version':version,'coverage':coverage}
 def references(self,dataset_id):
  from .models import ReferenceSet
  with Session(self.engine) as s:return [dict(id=str(r.id),version=r.version,name=r.name,coverage=r.coverage,options=r.options,reference_hash=r.reference_hash) for r in s.scalars(sa.select(ReferenceSet).where(ReferenceSet.dataset_id==UUID(dataset_id)).order_by(ReferenceSet.version.desc()))]


def reference_candidates(dataset,reviews,reviewer='',independent=True,origin_mode=None):
 """Select one agreed label set per post/dimension; keep every exclusion explicit."""
 mode=review_mode(origin_mode,independent)
 posts=normalize_posts(dataset);references=[];coverage={}
 grouped={}
 for r in reviews:
  if not isinstance(r,dict):raise ValueError('Each human review must be an object.')
  grouped.setdefault(str(r.get('post_id')),[]).append(r)
 for dimension in core.DESCRIPTIONS:
  allowed=set(core.DESCRIPTIONS[dimension])
  reasons={};origins={'human independent':0,'AI-assisted':0,'unknown':0};included=0;conflicts=0
  for post in posts:
   matches=[r for r in grouped.get(post['post_id'],[]) if (not reviewer or str(r.get('reviewer','')).casefold()==reviewer.strip().casefold())]
   reason='no_review';candidates=[]
   for r in matches:
    hash_value=r.get('caption_sha256') or r.get('caption_hash')
    if hash_value!=post['caption_sha256']:reason='caption_hash_mismatch';continue
    if r.get('status')!='Saved':reason='not_completed';continue
    labels=r.get('labels',{}).get(dimension,[])
    if not isinstance(labels,list) or not labels:reason='dimension_unanswered';continue
    if 'Unable to determine' in labels:reason='dimension_unresolved';continue
    if len(set(labels))!=len(labels) or any(l not in allowed for l in labels):reason='unsupported_label_schema';continue
    schema=r.get('source_label_schema') or {}
    known=schema.get('topics' if dimension=='Topic' else 'purposes')
    if known and set(known)!=allowed:reason='label_schema_mismatch';continue
    origin=r.get('annotation_origin') or 'unknown'
    if mode=='independent_human' and origin!='human independent':reason='not_independent';continue
    if mode=='ai_assisted_human' and origin!='AI-assisted':reason='not_ai_assisted_human_reviewed';continue
    if mode!='all_saved' and r.get('human_confirmed') is False:reason='not_human_confirmed';continue
    candidates.append(r)
   if candidates:
    sets={tuple(sorted(r['labels'][dimension])) for r in candidates}
    if len(sets)>1:reason='reviewer_conflict';conflicts+=1
    else:
     included+=1
     origin='human independent' if all(r.get('annotation_origin')=='human independent' for r in candidates) else 'AI-assisted' if any(r.get('annotation_origin')=='AI-assisted' for r in candidates) else 'unknown'
     origins[origin]+=1
     references.append({'post_id':post['post_id'],'caption_sha256':post['caption_sha256'],'dimension':dimension,'labels':list(next(iter(sets))),
       'provenance':[{'decision_id':r.get('decision_id'),'revision':r.get('revision'),'reviewer':r.get('reviewer'),'origin':r.get('annotation_origin','unknown'),'task_id':r.get('task_id'),'source_label_schema':r.get('source_label_schema'),'status':r.get('status'),'updated_at':r.get('updated_at')} for r in candidates]})
     continue
   reasons[reason]=reasons.get(reason,0)+1
  coverage[dimension]={'total':len(posts),'included':included,'excluded':len(posts)-included,'conflicts':conflicts,'origins':origins,'excluded_reasons':reasons}
 return references,coverage
