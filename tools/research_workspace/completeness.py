"""Distinguish observed missingness from synthetic alternatives and absent outputs."""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .common import write_json
from .storage import Store


def state(value: Any) -> str:
    """Preserve NULL, blank, zero and empty collection distinctions."""
    if value is None:return 'null'
    if isinstance(value,str) and not value.strip():return 'blank'
    if isinstance(value,(list,dict)) and not value:return 'empty_collection'
    if isinstance(value,(float,int)) and not isinstance(value,bool) and value==0:return 'observed_zero'
    return 'observed'


def inspect(snapshot: dict[str,Any],enrichment: dict[str,Any]|None=None) -> dict[str,Any]:
    """Report field/relationship coverage without inferring applicability or engagement."""
    fields={};entities=snapshot['entities']
    for kind,rows in entities.items():
        keys=sorted({key for row in rows for key in row})
        fields[kind]={key:dict(Counter(state(row[key]) if key in row else 'absent_field' for row in rows)) for key in keys}
    annotation=Counter();items={r['id']:r for r in snapshot['annotations']['annotation_task_items']}
    tasks={r['id']:r for r in snapshot['annotations']['annotation_tasks']}
    for record in snapshot['annotations']['annotation_decisions']:
        item=items[record['item_id']];version=tasks[item['task_id']]['label_schema'].get('version','unknown')
        for dim,labels in record['payload'].get('labels',{}).items():
            status='reviewed' if record['status']=='Saved' and labels else 'missing'
            if labels==['Unable to determine']:status='unresolved'
            annotation[f'{version}|{dim}|{status}|{record["origin"]}']+=1
    return {'counts':{key:len(rows) for key,rows in entities.items()},'fields':fields,
            'missing_related':{'accounts':sum(not any(a['creator_id']==r['id'] for a in entities['accounts']) for r in entities['creators']),
                               'metrics':sum(not any(m['social_account_id']==a['id'] for m in entities['metrics']) for a in entities['accounts'])},
            'annotation_coverage':annotation_coverage(snapshot),'annotation_states':dict(annotation),'ai_suggestion_records':len(snapshot['annotations']['annotation_suggestions']),
            'embeddings':[{'configuration':r['job']['configuration_id'],'source':r['job']['source_key'],
                           'reusable':r['reusable'],'reasons':r['verification']} for r in snapshot['embeddings']],
            'synthetic_alternatives':enrichment.get('values',[]) if enrichment else [],
            'not_applicable':'Not assigned without an explicit applicability rule',
            'model_outputs':'Inspect research additions; absent predictions mean not yet generated, not negative.'}


def report(store: Store,collection: str,directory: str|Path,enrichment_id: str|None=None) -> str:
    """Export a JSON report and a field-state CSV from an intact completed collection."""
    selected=store.get(enrichment_id,'enrichment') if enrichment_id else None
    if selected and selected['collection_id']!=collection:raise ValueError('Enrichment belongs to another collection')
    result=inspect(store.load(collection)['snapshot'],selected['payload'] if selected else None)
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    write_json(directory/'completeness.json',result)
    with (directory/'completeness.csv').open('w',newline='',encoding='utf-8') as handle:
        writer=csv.writer(handle);writer.writerow(['entity','field','state','count'])
        for kind,fields in result['fields'].items():
            for field,states in fields.items():
                for key,count in states.items():writer.writerow([kind,field,key,count])
    return str(directory)


def annotation_coverage(snapshot: dict[str,Any]) -> dict[str,Any]:
    """Report copied decision states per historical policy and dimension, without relabeling."""
    from tools.annotation_facility.labels import DIMENSIONS
    source={p['id']:p['caption_sha256'] for p in snapshot['entities']['posts']}
    annotation=snapshot['annotations'];tasks={t['id']:t for t in annotation['annotation_tasks']}
    policies={str(t['label_schema'].get('version','unknown')) for t in tasks.values()}
    result={}
    for policy in sorted(policies):
        scoped=[i for i in annotation['annotation_task_items']
                if str(tasks[i['task_id']]['label_schema'].get('version','unknown'))==policy]
        result[policy]={}
        for dimension in DIMENSIONS:
            states=Counter()
            for pid,caption_hash in source.items():
                items=[i for i in scoped if i['source_id']==pid]
                matching={i['id'] for i in items if i['caption_hash']==caption_hash}
                decisions=[d for d in annotation['annotation_decisions'] if d['item_id'] in matching]
                sets={tuple(sorted(d['payload'].get('labels',{}).get(dimension,[]))) for d in decisions
                      if d['status']=='Saved' and d['payload'].get('labels',{}).get(dimension)
                      and 'Unable to determine' not in d['payload']['labels'][dimension]}
                suggestions=[s for s in annotation['annotation_suggestions'] if s['item_id'] in matching
                             and s['payload'].get('labels',{}).get(dimension)]
                state='conflicting' if len(sets)>1 else 'reviewed' if sets else 'ai_only' if suggestions else 'incompatible' if items and not matching else 'missing'
                states[state]+=1
            result[policy][dimension]=dict(states)
    return result
