"""Freeze exact research input/reference versions with existing creator-separated allocation."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from tools.caption_classifier import core
from tools.caption_classifier.datasets import dataset_hash
from tools.dataset_preparation import logic

from .annotations import posts
from .common import digest,write_json
from .storage import Store


def preview(store: Store,collection: str,reference_id: str,enrichment_ids: list[str]|None=None,
            seed: int=42,ratios: tuple[float,float,float]=(.7,.15,.15),
            selected_ids: list[str]|None=None,input_fields: list[str]|None=None,
            required_dimensions: list[str]|None=None,require_labels: bool=False) -> dict[str,Any]:
    """Build an exact draft with optional enrichment; zero additions are always supported."""
    reference=store.get(reference_id,'reference')
    if reference['collection_id']!=collection:raise ValueError('Reference belongs to another collection')
    dimensions=required_dimensions or ['Topic','Purpose']
    if set(dimensions)-set(core.DESCRIPTIONS):raise ValueError('Unsupported required annotation dimension')
    fields=input_fields or ['caption']
    if fields!=['caption']:raise ValueError('Classification releases currently support only the caption text field')
    rows=posts(store,collection,reference['payload'].get('synthetic_ids'))
    if selected_ids is not None:
        if not set(selected_ids)<=set(p['post_id'] for p in rows):raise ValueError('Unknown selected source identities')
        rows=[p for p in rows if p['post_id'] in selected_ids]
    enrichment=[]
    for identifier in enrichment_ids or []:
        item=store.get(identifier,'enrichment')
        if item['collection_id']!=collection:raise ValueError('Enrichment belongs to another collection')
        enrichment.append(item)
    ids={p['post_id'] for p in rows}
    labels=[r for r in reference['payload']['labels'] if r['post_id'] in ids]
    source_reviews=[r for r in reference['payload']['source_reviews'] if r['post_id'] in ids]
    data={'dataset':{'dataset_id':collection,'dataset_hash':dataset_hash(rows),'posts':rows,'name':store.load(collection)['name']},
          'labels':labels,'reference':{'id':reference_id,'coverage':reference['payload']['coverage'],
            'options':{'review_mode':reference['payload']['review_mode']},'source_reviews':source_reviews}}
    proposed=logic.preview(data,ratios,seed)
    return {'source_hash':store.load(collection)['source_hash'],'reference_id':reference_id,
            'reference_hash':reference['payload_hash'],'reference':copy.deepcopy(reference['payload']),
            'posts':copy.deepcopy(rows),'enrichment':enrichment,'input_fields':fields,
            'label_descriptions':copy.deepcopy(core.DESCRIPTIONS),'split':proposed,
            'selection':selected_ids,'seed':seed,'ratios':list(ratios),
            'required_dimensions':dimensions,'require_labels':require_labels}


def freeze(store: Store,collection: str,proposed: dict[str,Any],operator: str) -> dict[str,Any]:
    """Recompute the draft from selected immutable versions; append, never replace, a release."""
    actual=preview(store,collection,proposed['reference_id'],[e['id'] for e in proposed['enrichment']],
                   proposed['seed'],tuple(proposed['ratios']),proposed['selection'],proposed['input_fields'],proposed.get('required_dimensions'),proposed.get('require_labels',False))
    if actual!=proposed:raise ValueError('Release preview is stale or modified')
    if not proposed['split']['feasible']:raise ValueError('; '.join(proposed['split']['warnings']))
    return store.add(collection,'release',proposed,operator)


def load(store: Store,collection: str,identifier: str) -> dict[str,Any]:
    """Require exact release ownership and intact source snapshot."""
    source=store.load(collection);release=store.get(identifier,'release')
    if release['collection_id']!=collection or release['payload']['source_hash']!=source['source_hash']:
        raise ValueError('Release/source identity mismatch')
    return release


def inputs(store: Store,collection: str,identifier: str,partition: str) -> dict[str,Any]:
    """Hide answer keys and derived target information using a strict input whitelist."""
    if partition not in logic.PARTITIONS:raise ValueError('Unknown partition')
    release=load(store,collection,identifier)['payload']
    return {'workspace':'research','collection_id':collection,'release_id':identifier,'partition':partition,
            'posts':[{key:p[key] for key in ('post_id','caption','caption_sha256')}
                     for p in release['posts'] if release['split']['membership'][p['post_id']]==partition]}


def export(store: Store,collection: str,identifier: str,directory: str|Path) -> str:
    """Write a self-contained release with separated answers and availability masks."""
    release=load(store,collection,identifier);payload=release['payload'];directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=False)
    write_json(directory/'manifest.json',release)
    names=[r for r in store.additions(collection,'display_label') if r['payload']['target']==identifier]
    if names:write_json(directory/'display_name.json',names[-1])
    write_json(directory/'source_snapshot.json',store.load(collection))
    lookup={(r['post_id'],r['dimension']):r for r in payload['reference']['labels']}
    train=[]
    for partition in logic.PARTITIONS:
        document=inputs(store,collection,identifier,partition);answers=[]
        write_json(directory/'model_inputs'/f'{partition}.json',document)
        for p in document['posts']:
            mask={dim:(p['post_id'],dim) in lookup for dim in core.DESCRIPTIONS}
            answer={'post_id':p['post_id'],'caption_sha256':p['caption_sha256'],
                    'labels':{dim:lookup[(p['post_id'],dim)]['labels'] if mask[dim] else None for dim in mask},
                    'dimension_available':mask}
            answers.append(answer)
            if partition=='train':train.append(dict(answer,caption=p['caption']))
        write_json(directory/'references'/f'{partition}.json',{'release':identifier,'posts':answers})
    write_json(directory/'training/train_supervised.json',{'release':identifier,'posts':train})
    (directory/'README.txt').write_text('Only model_inputs/ goes to inference. references/ contains answers. '
        'False masks mean unavailable, not negative. Train labels are for training; Development for selection; '
        'Test for final evaluation. This release export is not a full database backup.\n')
    return str(directory)
