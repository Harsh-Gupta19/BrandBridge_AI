"""Deterministic, research-only numeric simulation; no claims about real performance."""
from __future__ import annotations

import random
import math
from datetime import date
from typing import Any
from uuid import uuid4

from .common import digest,now,text_hash
from .storage import Store

GENERATORS={'post_engagement_v1':{'fields':['metrics_json.like_count','metrics_json.comments_count'],
    'entity':'posts','types':['integer'],'fit_scope':'fixed-prior; no dataset fitting',
    'constraints':'nonnegative integers; comments <= likes; observed values retained'}}
AI_PROVIDER=None  # No provider configured; never manufacture a remote response.


def preview(snapshot: dict[str,Any],seed: int=42,generator: str='post_engagement_v1',
            simulated_date: str|None=None,parameters: dict[str,Any]|None=None) -> dict[str,Any]:
    """Generate related missing counts jointly from a fixed lognormal prior.

    No fitting uses held-out records. Existing observed values, including zero,
    are never changed, and synthetic values remain alternatives to original NULLs.
    """
    if generator not in GENERATORS:raise ValueError('Unsupported deterministic generator')
    params=parameters or {'log_mean':5,'log_sigma':1,'comment_fraction':[0,.1]}
    if set(params)!={'log_mean','log_sigma','comment_fraction'}:raise ValueError('Unsupported generator parameters')
    mean,sigma=params['log_mean'],params['log_sigma'];fraction=params['comment_fraction']
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (mean,sigma)) or not 0<=mean<=20 or not 0<=sigma<=4:
        raise ValueError('Use finite log mean 0–20 and log sigma 0–4')
    if not isinstance(fraction,list) or len(fraction)!=2 or fraction[0]!=0 or type(fraction[1]) not in (int,float) or not 0<=fraction[1]<=1:
        raise ValueError('Comment fraction must be [0, maximum] with maximum between zero and one')
    if simulated_date:date.fromisoformat(simulated_date)
    rng=random.Random(seed);values=[];invalid=[]
    for post in sorted(snapshot['entities']['posts'],key=lambda r:r['id']):
        observed=post.get('metrics_json') or {};likes=observed.get('like_count');comments=observed.get('comments_count')
        if any(v is not None and (type(v) not in (int,float) or v<0 or int(v)!=v) for v in (likes,comments)):
            invalid.append(post['id']);continue
        if likes is not None and comments is not None and comments>likes:
            invalid.append(post['id']);continue
        generated={}
        if likes is None:
            likes=max(int(comments or 0),int(rng.lognormvariate(mean,sigma)));generated['like_count']=likes
        if comments is None:
            comments=min(likes,int(likes*rng.uniform(0,fraction[1])));generated['comments_count']=comments
        for field,value in generated.items():
            values.append({'entity':'posts','entity_id':post['id'],'field':'metrics_json.'+field,
                           'value':value,'data_type':'integer','synthetic':True,'simulated_observation_date':simulated_date})
    return {'generator':generator,'configuration_version':1,'seed':seed,'assumptions':GENERATORS[generator],
            'parameters':params,'fitting_scope':'fixed_prior_no_fit',
            'source_hash':digest(snapshot),'values':values,'validation':{'observed_values_overwritten':0,'nonnegative':True,'skipped_invalid_observations':invalid}}


def save(store: Store,collection: str,proposed: dict[str,Any],operator: str) -> dict[str,Any]:
    """Recompute the reviewed preview and append a new enrichment version."""
    snapshot=store.load(collection)['snapshot']
    dates={v.get('simulated_observation_date') for v in proposed['values']}
    actual=preview(snapshot,proposed['seed'],proposed['generator'],next(iter(dates),None),proposed['parameters'])
    if actual!=proposed:raise ValueError('Stale or modified enrichment preview')
    return store.add(collection,'enrichment',dict(proposed,generation_time=now()),operator,
                     request={'preview':digest(proposed),'generation_request':str(uuid4())})


def synthetic_text(store: Store,collection: str,caption: str,creator_id: str,operator: str,
                   assumptions: str) -> dict[str,Any]:
    """Create a new text identity requiring its own annotation; never inherit old labels."""
    if not caption.strip() or not creator_id.strip() or not assumptions.strip():
        raise ValueError('Caption, real research creator identity and assumptions are required')
    if creator_id not in {p['id'] for p in store.load(collection)['snapshot']['entities']['creators']}:
        raise ValueError('Synthetic text requires a known research creator identity')
    return store.add(collection,'synthetic_text',{'post_id':'research:'+str(uuid4()),'creator_id':creator_id,
        'caption':caption,'caption_sha256':text_hash(caption),'data_provenance':'SYNTHETIC',
        'assumptions':assumptions,'created_at':now()},operator)
