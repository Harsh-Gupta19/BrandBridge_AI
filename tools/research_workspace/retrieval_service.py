"""Research-only text-query retrieval and judgment-based evaluation over exact configurations."""
from __future__ import annotations

import sys
from typing import Any
from uuid import uuid4

from .common import digest
from .storage import Store
from . import models, evaluation, releases, candidates


def search(store: Store, dataset: str, configuration: dict[str,Any], query: str, k: int,
           operator: str, version: str | None = None, partition: str = 'development', loader: Any = None, fields: list[str]|None=None,
           synthetic_ids: list[str]|None=None) -> dict[str,Any]:
    """Encode a user query with the exact cached adapter settings; never mix vector spaces."""
    if not query.strip() or k<1:raise ValueError('Enter a nonempty query and positive k')
    settings=configuration['settings']
    if str(models.ROOT/'backend') not in sys.path:sys.path.insert(0,str(models.ROOT/'backend'))
    if loader is None:
        from app.ml.embedding_models.registry import load_model
        loader=load_model
    encoder=loader(settings['model_key'],revision=settings['revision'],dimensions=settings['dimensions'],
                   chunk_tokens=settings['chunk_tokens'],device='cpu',offline=True)
    if encoder.settings()!=settings:raise ValueError('Query encoder/runtime differs from stored configuration; select a compatible runtime/configuration')
    vector=encoder.encode_exact([encoder.query_input(query)],batch_size=1)[0].tolist()
    texts=models.execution_texts(store,dataset,fields or ['caption'],synthetic_ids,version,partition)
    keys=set(texts)
    if version:
        document=releases.inputs(store,dataset,version,partition)
        keys={f"caption:{p['post_id']}" for p in document['posts']}
        if partition=='test':store.add(dataset,'test_use',{'action':'explicit test retrieval','release':version,'request':uuid4().hex},operator)
    hits=models.retrieve(store,dataset,configuration['fingerprint'],vector,k,source_keys=keys)
    return store.add(dataset,'retrieval_run',{'name':'Retrieval query','query':query,'hits':hits,'top_k':k,
        'configuration':configuration,'release':version,'partition':partition if version else None,
        'source_hash':store.load(dataset)['source_hash'],'input_scope':sorted(keys),'input_hash':digest(texts),
        'input_fields':fields or ['caption'],'candidate_count':len(keys),
        'configuration_fingerprint':configuration['fingerprint']},operator)


def evaluate(store: Store, dataset: str, run_id: str, judgments: dict[str,int], operator: str,
             exhaustive_relevant: int | None = None, exhaustive_grades: dict[str,int] | None = None) -> dict[str,Any]:
    """Save explicit graded judgments and metrics with unjudged coverage and original query scope."""
    run=candidates.owned(store,dataset,run_id,'retrieval_run');p=run['payload']
    metrics=evaluation.retrieval(p['hits'],judgments,p['top_k'],exhaustive_relevant,exhaustive_grades)
    return store.add(dataset,'retrieval_evaluation',{'run':run_id,'query':p['query'],'release':p['release'],
        'partition':p['partition'],'configuration':p['configuration'],'input_hash':p.get('input_hash'),'judgments':judgments,
        'exhaustive_relevant':exhaustive_relevant,'exhaustive_grades':exhaustive_grades,
        'judgment_hash':digest(judgments),'metrics':metrics},operator)
