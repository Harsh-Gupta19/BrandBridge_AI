"""Reuse existing Colab classifier export/import with immutable research dataset bindings."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from tools.caption_classifier import core
from . import releases,candidates
from .common import write_json
from .storage import Store
from .classification_contract import descriptions, bundle as checked_bundle


def export(store: Store, dataset: str, version: str, partition: str, revision: str,
           thresholds: tuple[float,float], directory: str, operator: str) -> dict[str,Any]:
    """Export caption-only inputs/notebook; retain its binding server-side without including answer keys."""
    document=releases.inputs(store,dataset,version,partition)
    folder=Path(directory);folder.mkdir(parents=True,exist_ok=False)
    write_json(folder/'inputs.json',document)
    bundle=core.prepare(folder/'inputs.json',revision=revision,topic_threshold=thresholds[0],purpose_threshold=thresholds[1],
                        descriptions=descriptions(releases.load(store,dataset,version)['payload']['label_descriptions']))
    row=store.add(dataset,'classification_export',{'version':version,'partition':partition,'bundle':bundle,
        'source_hash':store.load(dataset)['source_hash']},operator)
    core.export_notebook(bundle,folder)
    write_json(folder/'research_binding.json',{'dataset':dataset,'export_id':row['id'],'payload_hash':row['payload_hash']})
    if partition=='test':store.add(dataset,'test_use',{'action':'explicit test portable export','release':version,'request':uuid4().hex},operator)
    return {'directory':str(folder),'binding':row['id'],
        'notice':'Manual transfer to Colab sends selected captions to your chosen runtime. Run notebook only when authorized. Weights are external.'}


def import_results(store: Store, dataset: str, binding_file: str, archive: str,
                   directory: str, name: str, operator: str) -> dict[str,Any]:
    """Validate original exported bundle and result ZIP, then append research predictions only."""
    import json
    binding=json.loads(Path(binding_file).read_text())
    row=candidates.owned(store,dataset,binding['export_id'],'classification_export')
    if binding['dataset']!=dataset or binding['payload_hash']!=row['payload_hash']:
        raise ValueError('Portable classification target binding mismatch')
    p=row['payload'];releases.load(store,dataset,p['version'])
    if p['source_hash']!=store.load(dataset)['source_hash']:raise ValueError('Portable source snapshot mismatch')
    folder=Path(directory);folder.mkdir(parents=True,exist_ok=False)
    write_json(folder/'original_bundle.json',checked_bundle(p['bundle']))
    core.import_returned(folder/'original_bundle.json',archive,folder/'validated')
    result=core.read_json(folder/'validated/results.json')
    if not re.fullmatch('[0-9a-f]{40}',str(result.get('revision_resolved',''))):raise ValueError('Returned model revision is not immutable')
    config={'model':core.MODEL_ID,'revision':result['revision_resolved'],'thresholds':p['bundle']['thresholds'],
            'descriptions':p['bundle']['descriptions'],'windowing':'overlap64-max320-pairlimit512','score_method':result.get('score_method')}
    prediction=store.add(dataset,'prediction',{'name':name,'release':p['version'],'partition':p['partition'],
        'bundle':p['bundle'],'result':result,'configuration':config,'portable_export':row['id'],
        'artifact_directory':str((folder/'validated').resolve())},operator,
        request={'export':row['id'],'inference_run':result['inference_run_id']})
    return prediction
