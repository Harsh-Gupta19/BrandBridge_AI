"""Research evaluator registry with explicit coverage, compatibility and final-test use."""
from __future__ import annotations

import math
from typing import Any

from tools.caption_classifier.evaluation import measures
from tools.caption_classifier import core

from .releases import load
from .storage import Store
from .classification_contract import bundle as checked_bundle
from .common import now

EVALUATORS={'classification_v1':{'task':'classification','requires':['reference','predictions'],
    'metrics':['micro precision/recall/F1','supported macro F1','exact set','per label']},
    'retrieval_v1':{'task':'retrieval','requires':['ranked hits','explicit judgments'],
    'metrics':['precision@k','recall@k with exhaustive total','graded nDCG@k']}}


def classification(store: Store,collection: str,release_id: str,prediction_ids: list[str],
                   operator: str,final_test: bool=False) -> dict[str,Any]:
    """Compare compatible runs on one reference intersection, tracking explicit Test use."""
    release=load(store,collection,release_id)['payload'];runs=[store.get(i,'prediction') for i in prediction_ids]
    if not runs:raise ValueError('Select prediction runs')
    parts={r['payload']['partition'] for r in runs}
    if len(parts)!=1:raise ValueError('Cannot compare different partitions')
    partition=next(iter(parts))
    for r in runs:
        if r['collection_id']!=collection or r['payload']['release']!=release_id:raise ValueError('Incompatible release/run comparison')
    if partition=='test':
        if not final_test:raise ValueError('Explicit final Test evaluation approval is required')
        store.add(collection,'test_use',{'release':release_id,'predictions':prediction_ids,
                  'action':'approved final evaluation','recorded_at':now()},operator)
    labels={(r['post_id'],r['caption_sha256'],r['dimension']):r['labels'] for r in release['reference']['labels']
            if release['split']['membership'].get(r['post_id'])==partition}
    predicted=[]
    for r in runs:
        payload=r['payload'];core.validate_results(checked_bundle(payload['bundle']),payload['result'])
        predicted.append({(p['post_id'],p['caption_sha256'],dim):p['labels'][dim]
                          for p in payload['result']['predictions'] if p['status']=='predicted' for dim in p['labels']})
    common=set(labels)
    for pred in predicted:common&=set(pred)
    if not common:raise ValueError('No common available reference/prediction dimensions')
    result={'release':release_id,'reference':release['reference_id'],'partition':partition,
            'review_mode':release['reference']['review_mode'],'evaluated_intersection':[list(key) for key in sorted(common)],
            'reference_unavailable':sum(part==partition for part in release['split']['membership'].values())*len(core.DESCRIPTIONS)-len(labels),
            'prediction_available':{r['id']:len(p) for r,p in zip(runs,predicted)},
            'reference_available':len(labels),'missing_predictions':{r['id']:len(set(labels)-set(p)) for r,p in zip(runs,predicted)},
            'runs':{}}
    for row,pred in zip(runs,predicted):
        metrics={};errors=[]
        for dim in core.DESCRIPTIONS:
            keys=sorted(k for k in common if k[2]==dim)
            metrics[dim]=measures([(labels[k],pred[k]) for k in keys],list(core.DESCRIPTIONS[dim]))
            for key in keys:
                if set(labels[key])!=set(pred[key]):errors.append({'post_id':key[0],'dimension':dim,
                    'missed':sorted(set(labels[key])-set(pred[key])),'extra':sorted(set(pred[key])-set(labels[key]))})
        result['runs'][row['id']]={'configuration':row['payload']['configuration'],'metrics':metrics,'errors':errors}
    return store.add(collection,'evaluation',result,operator)


def retrieval(hits: list[dict[str,Any]],judgments: dict[str,int],k: int=10,
              exhaustive_relevant: int|None=None,exhaustive_grades: dict[str,int]|None=None) -> dict[str,Any]:
    """Evaluate graded relevance; unjudged is unknown, ties use stable source identity.

    nDCG is reported only with exhaustive grades for the candidate universe, not
    an ideal ranking inferred from the retrieved subset. No speculative relevance.
    """
    if k<1 or any(type(v) is not int or v<0 for v in judgments.values()):raise ValueError('Nonnegative integer relevance grades and positive k required')
    ranked=sorted(hits,key=lambda h:(-h['score'],h['source_key']))[:k]
    if len({h['source_key'] for h in ranked})!=len(ranked):raise ValueError('Duplicate ranked source')
    known=[h for h in ranked if h['source_key'] in judgments];complete=len(known)==len(ranked) and bool(ranked)
    positives=sum(judgments[h['source_key']]>0 for h in known)
    if exhaustive_relevant is not None and (exhaustive_relevant<positives or exhaustive_relevant<=0):raise ValueError('Invalid exhaustive relevant total')
    ndcg=None
    if complete and exhaustive_grades is not None:
        if any(type(v) is not int or v<0 for v in exhaustive_grades.values()):raise ValueError('Invalid exhaustive grades')
        if any(exhaustive_grades.get(key)!=value for key,value in judgments.items()):raise ValueError('Judgments differ from exhaustive reference')
        actual=sum((2**judgments[h['source_key']]-1)/math.log2(i+2) for i,h in enumerate(ranked))
        ideal=sum((2**v-1)/math.log2(i+2) for i,v in enumerate(sorted(exhaustive_grades.values(),reverse=True)[:k]))
        ndcg=actual/ideal if ideal else None
    return {'requested_k':k,'effective_k':len(ranked),'judgment_coverage':len(known)/len(ranked) if ranked else 0,
            'precision_at_effective_k':positives/len(ranked) if complete else None,
            'recall_at_effective_k':positives/exhaustive_relevant if complete and exhaustive_relevant else None,
            'ndcg_at_k':ndcg,'ties':'descending score then stable source key','unjudged':'unknown; metrics withheld',
            'zero_gain':'nDCG undefined when exhaustive ideal gain is zero'}
