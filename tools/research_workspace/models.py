"""Capability catalogue and research-local execution adapters for existing models."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from threading import Event
from typing import Any
from uuid import uuid4

import numpy as np

from tools.caption_classifier import core as classifier

from .common import digest,now,text_hash,write_json
from .storage import Store
from .classification_contract import descriptions as ordered_descriptions
from .vectors import verify,configuration_hash

ROOT=Path(__file__).resolve().parents[2]
FIELDS={'caption':{'type':'text','entity':'posts','target_leakage':False},
        'bio':{'type':'text','entity':'creators','target_leakage':False}}
CATALOGUE={
 'bge':{'id':'BAAI/bge-small-en-v1.5','task':'embedding','inputs':['caption','bio'],'dimensions':384,'max_tokens':512,'code':'backend/app/ml/embedding_models/bge_small_en.py'},
 'e5':{'id':'intfloat/multilingual-e5-small','task':'embedding','inputs':['caption','bio'],'dimensions':384,'max_tokens':512,'code':'backend/app/ml/embedding_models/multilingual_e5_small.py'},
 'qwen':{'id':'Qwen/Qwen3-Embedding-0.6B','task':'embedding','inputs':['caption','bio'],'dimensions':1024,'max_tokens':32768,'code':'backend/app/ml/embedding_models/qwen3_embedding_0_6b.py'},
 'mdeberta':{'id':classifier.MODEL_ID,'task':'classification','inputs':['caption'],'outputs':['Topic','Purpose'],'code':'tools/caption_classifier/core.py'},
}


def catalogue(store: Store|None=None,collection: str|None=None) -> dict[str,Any]:
    """Expose adapter capabilities and saved settings without downloading/loading weights."""
    cache=Path.home()/'.cache/huggingface/hub'
    import os
    cache=Path(os.getenv('HF_HUB_CACHE') or str(Path(os.getenv('HF_HOME',str(cache.parent)))/'hub'))
    models={}
    for key,spec in CATALOGUE.items():
        spec=dict(spec,documentation='docs/text-embeddings.md' if spec['task']=='embedding' else 'tools/caption_classifier/README.md')
        if spec['task']=='embedding':
            if str(ROOT/'backend') not in sys.path:sys.path.insert(0,str(ROOT/'backend'))
            from app.ml.embedding_models.registry import MODELS
            installed=MODELS[key].spec
            spec.update(document_prefix=installed.document_prefix,query_prefix=installed.query_prefix,
                        normalized=True,chunk_overlap=0,default_chunk_tokens=480,
                        revision='Resolved immutable revision is recorded by each saved configuration')
        else:
            spec.update(thresholds={'Topic':.5,'Purpose':.5},label_descriptions=classifier.DESCRIPTIONS,
                        windowing='max320 tokens, overlap64; bounded by pair/model limit')
        snapshots=cache/('models--'+spec['id'].replace('/','--'))/'snapshots'
        models[key]=dict(spec,runtimes=['cpu','mps','cuda'],cached_revisions=sorted(
            p.name for p in snapshots.iterdir() if p.is_dir()) if snapshots.exists() else [],
            cache_note='Snapshot directories do not prove complete weights',
            dependencies={name:importlib.util.find_spec(name) is not None for name in
                          ('torch','transformers','sentence_transformers')})
    return {'models':models,'supported_fields':FIELDS,
            'saved_configurations':store.additions(collection,'configuration') if store and collection else [],
            'runs':store.additions(collection,'model_run') if store and collection else []}


def source_texts(snapshot: dict[str,Any],fields: list[str]) -> dict[str,str]:
    """Whitelist text inputs; annotations and target-derived fields are never serialized."""
    if not fields or any(field not in FIELDS for field in fields):raise ValueError('Unsupported model input field')
    result={}
    if 'caption' in fields:result.update({f"caption:{p.get('id',p.get('post_id'))}":p['caption'] for p in snapshot['entities']['posts'] if p['caption'].strip()})
    if 'bio' in fields:result.update({f"bio:{p['id']}":p['bio'] for p in snapshot['entities']['creators'] if p.get('bio') and p['bio'].strip()})
    return result


def embeddings(store: Store,collection: str) -> list[dict[str,Any]]:
    """Combine immutable copied results and versioned research outputs without core access."""
    snapshot=store.load(collection)['snapshot'];result=list(snapshot['embeddings'])
    for row in store.additions(collection,'embedding'):
        result.append(row['payload'])
    for row in store.additions(collection,'portable_embeddings'):
        result.extend(row['payload']['outputs'])
    return result


def reusable(store: Store,collection: str,settings: dict[str,Any],source_key: str,text: str) -> dict[str,Any]|None:
    """Reuse only complete exact-source/configuration results, not just a model-name match."""
    for row in embeddings(store,collection):
        if row['job']['source_key']!=source_key or not row.get('configuration'):continue
        if row['configuration'].get('settings')!=settings:continue
        if not verify(row['job'],row['configuration'],row['chunks'],text):return row
    return None


def generate_embeddings(store: Store,collection: str,model: str,fields: list[str],operator: str,
                        revision: str,device: str='cpu',offline: bool=True,dimensions: int|None=None,
                        cancel: Event|None=None,loader: Any=None,synthetic_ids: list[str]|None=None,progress: Any=None,release_id: str|None=None,
                        partition: str|None=None,chunk_tokens: int=480,expected_settings: dict[str,Any]|None=None) -> dict[str,Any]:
    """Checkpoint each complete source as an addition; reruns skip exact compatible results."""
    if model not in CATALOGUE or CATALOGUE[model]['task']!='embedding':raise ValueError('Choose an embedding adapter')
    if any(field not in CATALOGUE[model]['inputs'] for field in fields):raise ValueError('Unsupported input field')
    if str(ROOT/'backend') not in sys.path:sys.path.insert(0,str(ROOT/'backend'))
    from app.ml.embedding_worker.chunking import make_chunks
    if loader is None:
        from app.ml.embedding_models.registry import load_model
        loader=load_model
    texts=execution_texts(store,collection,fields,synthetic_ids,release_id,partition)
    if not texts:raise ValueError('No nonempty supported inputs in this dataset selection')
    run=store.add(collection,'model_run',{'model':model,'state':'RUNNING','started_at':now()},operator,state='DRAFT')
    done=skipped=0
    try:
        if expected_settings is not None:
            if expected_settings.get('model_id')!=CATALOGUE[model]['id'] or expected_settings.get('revision')!=revision:
                raise ValueError('Saved configuration model/revision differs from requested adapter')
            existing={}
            for row in embeddings(store,collection):
                if row.get('configuration') and row['configuration'].get('settings')==expected_settings:
                    existing.setdefault(row['job']['source_key'],[]).append(row)
            if all(any(not verify(r['job'],r['configuration'],r['chunks'],text) for r in existing.get(key,[])) for key,text in texts.items()):
                config={'id':configuration_hash(expected_settings),'fingerprint':configuration_hash(expected_settings),
                    'settings':expected_settings,'model_id':expected_settings['model_id'],
                    'revision':expected_settings['revision'],'dimensions':expected_settings['dimensions']}
                return store.add(collection,'model_run',{'parent':run['id'],'model':model,'state':'COMPLETED',
                    'generated':0,'reused':len(texts),'configuration':config,'completed_at':now(),
                    'fields':fields,'release':release_id,'partition':partition,'input_hash':digest(texts),
                    'encoder_loaded':False},operator)
        encoder=loader(model,revision=revision,device=device,offline=offline,dimensions=dimensions,chunk_tokens=chunk_tokens)
        settings=encoder.settings()
        if expected_settings is not None and settings!=expected_settings:
            raise ValueError('Resolved configuration differs from selected saved settings; choose a new configuration explicitly')
        config={'id':configuration_hash(settings),'fingerprint':configuration_hash(settings),
            'settings':settings,'model_id':settings['model_id'],'revision':settings['revision'],'dimensions':settings['dimensions']}
        store.add(collection,'configuration',{'model':model,'configuration':config},operator)
        available={}
        for cached in embeddings(store,collection):
            if cached.get('configuration') and cached['configuration'].get('settings')==settings:
                available.setdefault(cached['job']['source_key'],[]).append(cached)
        for key,text in sorted(texts.items()):
            if cancel and cancel.is_set():raise InterruptedError('Embedding run cancelled; completed source checkpoints retained')
            if any(not verify(r['job'],r['configuration'],r['chunks'],text) for r in available.get(key,[])):
                skipped+=1
                if progress:progress(f'Reused {key}; generated={done}, reused={skipped}')
                continue
            chunks=make_chunks(text,encoder.tokenizer,settings['document_prefix'],settings['chunk_tokens'])
            vectors=encoder.encode_exact([c['embedded_text'] for c in chunks],batch_size=2)
            for chunk,vector in zip(chunks,vectors,strict=True):chunk['embedding']=np.asarray(vector).tolist()
            job={'id':str(uuid4()),'source_key':key,'source_hash':text_hash(text),'status':'READY',
                 'chunk_count':len(chunks),'configuration_id':config['id'],'run_id':run['id']}
            errors=verify(job,config,chunks,text)
            if errors:raise ValueError('Generated vectors failed verification: '+','.join(errors))
            payload={'job':job,'configuration':config,'chunks':chunks,'reusable':True,'verification':[],
                     'generation':{'workspace':'research','run_id':run['id'],'created_at':now()}}
            store.add(collection,'embedding',payload,operator,request={'config':config['fingerprint'],
                'source_key':key,'source_hash':text_hash(text)})
            done+=1
            if progress:progress(f'Checkpoint saved {key}; generated={done}, reused={skipped}')
        return store.add(collection,'model_run',{'parent':run['id'],'model':model,'state':'COMPLETED',
            'generated':done,'reused':skipped,'configuration':config,'completed_at':now(),
            'fields':fields,'release':release_id,'partition':partition,'input_hash':digest(texts)},operator)
    except BaseException as exc:
        store.add(collection,'model_run',{'parent':run['id'],'state':'FAILED','error':type(exc).__name__,
            'completed_sources':done},operator,state='FAILED')
        raise


def retrieve(store: Store,collection: str,configuration: str,query_vector: list[float],top_k: int=10,source_keys: set[str]|None=None) -> list[dict[str,Any]]:
    """Search copied/generated vectors without encoder weights; ties use stable source keys."""
    if top_k<1:raise ValueError('top_k must be positive')
    query=np.asarray(query_vector,dtype=float)
    if query.ndim!=1 or not np.isfinite(query).all() or not np.isclose(np.linalg.norm(query),1,atol=1e-4):raise ValueError('Query must be a finite unit vector')
    texts=workspace_texts(store,collection,['caption','bio'],[r['id'] for r in store.additions(collection,'synthetic_text')]);best={}
    for row in embeddings(store,collection):
        if not row.get('configuration') or row['configuration']['fingerprint']!=configuration:continue
        key=row['job']['source_key']
        if source_keys is not None and key not in source_keys:continue
        text=texts.get(key)
        if text is None or verify(row['job'],row['configuration'],row['chunks'],text):continue
        for chunk in row['chunks']:
            vector=np.asarray(chunk['embedding'])
            if vector.shape!=query.shape:raise ValueError('Query dimensions differ from corpus')
            score=float(np.dot(vector,query))
            if key not in best or score>best[key]['score']:best[key]={'source_key':key,'score':score,'text':chunk['chunk_text']}
    return sorted(best.values(),key=lambda r:(-r['score'],r['source_key']))[:top_k]


def classify(store: Store,collection: str,release_id: str,partition: str,operator: str,directory: str|Path,
             device: str='cpu',revision: str='main',thresholds: tuple[float,float]=(.5,.5),
             inference: Any=None,cancel: Event|None=None,progress: Any=None) -> dict[str,Any]:
    """Invoke the existing classifier with caption-only release inputs; never its core saver."""
    from .releases import inputs, load
    document=inputs(store,collection,release_id,partition)
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=False)
    path=directory/'inputs.json';write_json(path,document)
    bundle=classifier.prepare(path,revision=revision,topic_threshold=thresholds[0],purpose_threshold=thresholds[1],
        descriptions=ordered_descriptions(load(store,collection,release_id)['payload']['label_descriptions']))
    run=store.add(collection,'model_run',{'state':'RUNNING','model':'mdeberta','release':release_id,
        'partition':partition,'directory_id':directory.name},operator,state='DRAFT')
    def checkpoint(message: str,**kwargs: Any) -> None:
        """Cancel at classifier progress boundaries after its disk checkpoint writes."""
        if cancel and cancel.is_set():raise InterruptedError('Classification cancelled; retry in a fresh directory')
        if progress:progress(message)
    try:
        result=(inference or classifier.infer)(bundle,directory,device=device,offline=True,progress=checkpoint)
        classifier.validate_results(bundle,result)
        if not re.fullmatch('[0-9a-f]{40}',str(result.get('revision_resolved',''))):
            raise ValueError('Classifier did not resolve an immutable model revision')
        config={'model':classifier.MODEL_ID,'revision':result['revision_resolved'],
                'thresholds':bundle['thresholds'],'descriptions':bundle['descriptions'],
                'windowing':'overlap64-max320-pairlimit512','score_method':result.get('score_method')}
        store.add(collection,'configuration',config,operator)
        store.add(collection,'model_run',{'parent':run['id'],'state':'COMPLETED','model':'mdeberta'},operator)
        return store.add(collection,'prediction',{'release':release_id,'partition':partition,
            'bundle':bundle,'result':result,'parent_run':run['id'],'configuration':config,
            'artifact_directory':str(directory.resolve())},operator)
    except BaseException as exc:
        store.add(collection,'model_run',{'parent':run['id'],'state':'FAILED','error':type(exc).__name__},operator,state='FAILED')
        raise


def workspace_texts(store: Store,collection: str,fields: list[str],synthetic_ids: list[str]|None=None) -> dict[str,str]:
    """Select explicit synthetic text versions without replacing any original caption."""
    from .annotations import posts
    snapshot=dict(store.load(collection)['snapshot'])
    snapshot['entities']=dict(snapshot['entities'],posts=posts(store,collection,synthetic_ids))
    return source_texts(snapshot,fields)


def preview(store: Store,collection: str,model: str,fields: list[str],synthetic_ids: list[str]|None=None) -> dict[str,Any]:
    """Preview whitelisted inputs and compatible results without loading model weights."""
    if model not in CATALOGUE or any(f not in CATALOGUE[model]['inputs'] for f in fields):
        raise ValueError('Unsupported model or input field')
    texts=workspace_texts(store,collection,fields,synthetic_ids)
    return {'workspace':'research','connection':store.connection.name,'collection':collection,
            'source_hash':store.load(collection)['source_hash'],'state':'working additions over immutable snapshot',
            'model':catalogue()['models'][model],'input_fields':fields,'nonempty_sources':len(texts),
            'source_hashes':{key:text_hash(text) for key,text in texts.items()},
            'available_embedding_results':[{'source':r['job']['source_key'],'configuration':r['configuration'],
                'verification':verify(r['job'],r['configuration'] or {},r['chunks'],texts[r['job']['source_key']])}
                for r in embeddings(store,collection) if r['job']['source_key'] in texts],
            'reuse_rule':'Exact resolved settings and source hash with complete verified chunks required at execution',
            'reads':'RESEARCH inputs; local dependency/cache metadata','writes':'none'}


def execution_texts(store: Store,collection: str,fields: list[str],synthetic_ids: list[str]|None=None,
                    release_id: str|None=None,partition: str|None=None) -> dict[str,str]:
    """Resolve working text or exact version/partition inputs without silently expanding scope."""
    if release_id:
        if fields!=['caption']:raise ValueError('Fixed classification versions contain caption inputs only')
        from .releases import inputs
        document=inputs(store,collection,release_id,partition or 'development')
        return {f"caption:{p['post_id']}":p['caption'] for p in document['posts'] if p['caption'].strip()}
    return workspace_texts(store,collection,fields,synthetic_ids)
