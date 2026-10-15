"""Validate complete artifacts, then transactionally persist immutable experiment runs."""
import re
import sys
from pathlib import Path
from uuid import UUID
import sqlalchemy as sa
from sqlalchemy.orm import Session
from . import core


def backend_path():
 path=str(Path(__file__).resolve().parents[2]/'backend')
 if path not in sys.path:sys.path.insert(0,path)


def store(engine,bundle,result,operator):
 backend_path()
 from .models import Configuration,Run,Item,Score,Dataset,DatasetItem
 core.validate_results(bundle,result)
 from .split_runs import validate_run_source
 validate_run_source(engine,bundle)
 operator=operator.strip()
 if not operator or len(operator)>160:raise ValueError('Operator must contain 1 to 160 characters.')
 revision=result.get('revision_resolved') or ''
 if not re.fullmatch('[0-9a-f]{40}',revision):raise ValueError('Database storage requires the resolved immutable model revision.')
 inference_id=UUID(result['inference_run_id'])
 specification={
  'model_id':result['model_id'],'model_revision':revision,'policy_version':bundle['policy_version'],
  'description_version':bundle['description_version'],'dimensions':bundle['dimensions'],
  'descriptions':bundle['descriptions'],'thresholds':bundle['thresholds'],
  'score_method':result.get('score_method'),'aggregation':result.get('aggregation'),
  'runtime_code_sha256':result.get('runtime_code_sha256'),
  'device':result.get('device'),'batch_size':result.get('batch_size'),
  'torch_version':result.get('torch_version'),'transformers_version':result.get('transformers_version'),
  'python_version':result.get('python_version')}
 fingerprint=core.digest(specification)
 payload_hash=core.digest({'bundle':bundle,'result':result})
 dataset_hash=core.digest(sorted((p['post_id'],p['caption_sha256']) for p in bundle['posts']))
 with Session(engine) as session, session.begin():
  if engine.dialect.name=='postgresql':
   # Serialize both configuration reuse and duplicate imports.
   key=int.from_bytes(bytes.fromhex(fingerprint)[:8],'big',signed=True)
   session.execute(sa.text('SELECT pg_advisory_xact_lock(:key)'),{'key':key})
  old=session.get(Run,inference_id)
  if old:
   if old.payload_hash!=payload_hash:raise ValueError('This inference-run ID already exists with different results; refusing overwrite.')
   return {'run_id':str(old.id),'configuration_id':str(old.configuration_id),'reused':True,'post_count':old.post_count}
  config=session.scalar(sa.select(Configuration).where(Configuration.fingerprint==fingerprint))
  if config is None:
   config=Configuration(fingerprint=fingerprint,model_id=result['model_id'],model_revision=revision,policy_version=bundle['policy_version'],specification=specification)
   session.add(config);session.flush()
  dataset_id=UUID(bundle['source_dataset_id']) if bundle.get('source_dataset_id') else None
  if dataset_id:
   dataset=session.get(Dataset,dataset_id)
   if dataset is None or dataset.content_hash!=bundle.get('source_dataset_hash'):raise ValueError('Frozen dataset identity differs.')
   frozen={i.post_id:i.caption_hash for i in session.scalars(sa.select(DatasetItem).where(DatasetItem.dataset_id==dataset_id))}
   if any(frozen.get(p['post_id'])!=p['caption_sha256'] for p in bundle['posts']):raise ValueError('Run captions differ from the frozen dataset.')
  metadata={k:v for k,v in result.items() if k!='predictions'}
  metadata['selection']=bundle['selection'];metadata['source_created_at']=bundle['created_at']
  if bundle.get('source_split'):metadata['source_split']=bundle['source_split']
  run=Run(id=inference_id,configuration_id=config.id,dataset_id=dataset_id,source_export_id=bundle['run_id'],bundle_hash=bundle['bundle_hash'],dataset_hash=dataset_hash,payload_hash=payload_hash,post_count=len(bundle['posts']),status='completed',imported_by=operator,metadata_json=metadata)
  session.add(run);session.flush()
  posts={p['post_id']:p for p in bundle['posts']}
  for prediction in result['predictions']:
   post=posts[prediction['post_id']]
   item=Item(run_id=run.id,post_id=post['post_id'],caption_hash=post['caption_sha256'],caption=post['caption'],source_snapshot=post,prediction_metadata={k:v for k,v in prediction.items() if k not in ('scores','post_id','caption_sha256')})
   session.add(item);session.flush()
   session.add_all([Score(item_id=item.id,dimension=d,label=l,score=value,selected=l in prediction['labels'][d]) for d,values in prediction['scores'].items() for l,value in values.items()])
  session.flush()
  return {'run_id':str(run.id),'configuration_id':str(config.id),'reused':False,'post_count':run.post_count}


def configured_engine():
 backend_path()
 from dotenv import load_dotenv
 import os
 from app.core.database_url import normalize_database_url
 repo=Path(__file__).resolve().parents[2]
 load_dotenv(repo/'.env',override=False);load_dotenv(repo/'backend/.env',override=False)
 url=os.getenv('DATABASE_URL','postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge')
 return sa.create_engine(normalize_database_url(url),pool_pre_ping=True)


def save_folder(folder,operator):
 backend_path()
 from dotenv import load_dotenv
 repo=Path(__file__).resolve().parents[2]
 load_dotenv(repo/'.env',override=False);load_dotenv(repo/'backend/.env',override=False)
 # Use the same URL normalization as the application's migration runner,
 # without loading unrelated JWT/OAuth/provider configuration.
 import os
 from app.core.database_url import normalize_database_url
 url=os.getenv('DATABASE_URL','postgresql+psycopg://brandbridge:brandbridge@localhost:5432/brandbridge')
 engine=sa.create_engine(normalize_database_url(url),pool_pre_ping=True)
 try:
  receipt=store(engine,core.read_json(Path(folder)/'bundle.json'),core.read_json(Path(folder)/'results.json'),operator)
  core.write_json(Path(folder)/'database_receipt.json',receipt)
  return receipt
 finally:engine.dispose()
