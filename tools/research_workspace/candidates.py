"""Named inference configurations and evidence-backed candidates, without invented training."""
from __future__ import annotations

import copy
import json
import re
import hashlib
from pathlib import Path
from typing import Any

from tools.caption_classifier import core
from .common import digest, write_json
from .storage import Store
from . import releases
from .classification_contract import bundle as checked_bundle


def owned(store: Store, dataset: str, identifier: str, kind: str | None = None) -> dict[str, Any]:
    """Reject artifacts owned by another dataset before using their configuration or evidence."""
    row = store.get(identifier, kind)
    if row['collection_id'] != dataset:
        raise ValueError('Selected item belongs to another research dataset')
    return row


def describe_run(store: Store, dataset: str, run_id: str) -> dict[str, Any]:
    """Capture exact pretrained configuration, input scope and original runtime provenance."""
    row = owned(store, dataset, run_id)
    p = row['payload']
    if row['kind'] == 'prediction':
        version = releases.load(store, dataset, p['release'])
        config = copy.deepcopy(p['configuration'])
        return {'model_id': config['model'], 'revision': config['revision'], 'configuration': config,
            'input_fields': version['payload']['input_fields'], 'dataset_version': p['release'],
            'reference': version['payload']['reference_id'], 'partition': p['partition'],
            'policy': version['payload']['reference']['policy'],
            'runtime': {k: v for k, v in p['result'].items() if k not in ('predictions',)},
            'input_hash': digest(p['bundle']['posts'])}
    if row['kind'] == 'model_run' and p.get('state') == 'COMPLETED' and p.get('configuration'):
        config = copy.deepcopy(p['configuration'])
        return {'model_id': config.get('model_id',config['settings'].get('model_id')), 'revision': config['revision'], 'configuration': config,
            'input_fields': p.get('fields', ['caption']), 'dataset_version': p.get('release'),
            'reference': None, 'partition': p.get('partition'), 'policy': None,
            'runtime': config['settings'].get('packages', {}), 'input_hash': p.get('input_hash'),
            'legacy_scope_warning': None if p.get('input_hash') else 'Legacy run did not retain exact selected input scope'}
    if row['kind'] == 'configuration':
        config = copy.deepcopy(p.get('configuration', p))
        return {'model_id': config.get('model_id', config.get('model')), 'revision': config.get('revision'),
            'configuration': config, 'input_fields': p.get('fields', ['caption']), 'dataset_version': None,
            'reference': None, 'partition': None, 'policy': None, 'runtime': config.get('settings', {}).get('packages', {}),
            'input_hash': None, 'legacy_scope_warning': 'Configuration only; no run input scope or evaluation'}
    raise ValueError('Select a completed embedding run, classification run or configuration')


def save(store: Store, dataset: str, run_id: str, name: str, notes: str, operator: str,
         evaluation_id: str | None = None, candidate: bool = False) -> dict[str, Any]:
    """Save immutable settings; a candidate additionally requires matching evaluation evidence."""
    if not name.strip():
        raise ValueError('Give the configuration a readable name')
    description = describe_run(store, dataset, run_id)
    if not description['model_id'] or not re.fullmatch('[0-9a-f]{40}', str(description['revision'])):
        raise ValueError('An exact model identifier and immutable revision are required')
    evidence = owned(store, dataset, evaluation_id) if evaluation_id else None
    if evidence:
        if evidence['kind']=='evaluation':
            if run_id not in evidence['payload'].get('runs',{}):raise ValueError('Evaluation evidence does not evaluate the selected run')
        elif evidence['kind']=='retrieval_evaluation':
            ep=evidence['payload']
            if (ep['configuration'].get('fingerprint')!=description['configuration'].get('fingerprint')
                or ep['release']!=description['dataset_version'] or ep['partition']!=description['partition']
                or ep.get('input_hash')!=description['input_hash']):
                raise ValueError('Retrieval evidence must match the exact embedding configuration and input version/partition')
            if ep['metrics']['precision_at_effective_k'] is None:raise ValueError('Candidate retrieval evidence needs judged hits and defined metrics')
        else:raise ValueError('Select predictive/retrieval evaluation evidence, not execution success')
    if candidate and (not evidence or not description.get('input_hash') or description.get('legacy_scope_warning')):
        raise ValueError('A candidate requires complete input scope and evaluation of this exact run')
    from .models import catalogue, ROOT
    availability=next((m for m in catalogue()['models'].values() if m['id']==description['model_id']),None)
    files=[]
    run=owned(store,dataset,run_id)
    directory=run['payload'].get('artifact_directory')
    if directory:
        for filename in ('inputs.json','bundle.json','results.json','scores.csv','report.html'):
            path=Path(directory)/filename
            if path.is_file():files.append({'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    if availability:
        code=ROOT/availability['code']
        files.append({'path':availability['code'],'sha256':hashlib.sha256(code.read_bytes()).hexdigest()})
    payload = dict(description, name=name.strip(), notes=notes, source_run=run_id,
        configuration_fingerprint=digest(description['configuration']),
        evaluation=evidence, trained_weights=False, artifact_kind='pretrained_inference_configuration',
        self_contained=False, external_dependencies=['Exact model/tokenizer weights must be cached or acquired separately',
                                                    'Compatible runtime packages and adapter code'],
        artifact_files=files, local_availability=availability, training_status='No training/fine-tuning workflow implemented')
    payload['manifest_hash'] = digest(payload)
    return store.add(dataset, 'candidate' if candidate else 'saved_configuration', payload, operator)


def export(store: Store, dataset: str, identifier: str, path: str) -> str:
    """Export a validated portable manifest, explicitly excluding pretrained weights."""
    row = owned(store, dataset, identifier)
    if row['kind'] not in ('candidate', 'saved_configuration'):
        raise ValueError('Select a saved configuration or candidate')
    payload = row['payload']
    if digest({k: v for k, v in payload.items() if k != 'manifest_hash'}) != payload['manifest_hash']:
        raise ValueError('Candidate manifest checksum mismatch')
    target = Path(path)
    if target.exists():
        raise ValueError('Choose a new manifest file')
    write_json(target, {'format': 'brandbridge-candidate-v1', 'artifact': row})
    return str(target)


def import_manifest(store: Store, dataset: str, path: str, operator: str) -> dict[str, Any]:
    """Reuse an exported configuration without copying benchmark identity or claiming new training."""
    document = json.loads(Path(path).read_text())
    if document.get('format') != 'brandbridge-candidate-v1':
        raise ValueError('Unsupported configuration manifest')
    payload = document['artifact']['payload']
    if digest({k: v for k, v in payload.items() if k != 'manifest_hash'}) != payload['manifest_hash']:
        raise ValueError('Configuration manifest checksum mismatch')
    if payload.get('trained_weights') is not False or payload.get('self_contained') is not False:
        raise ValueError('Only pretrained configuration manifests are supported')
    return store.add(dataset, 'saved_configuration', dict(payload, imported_from_dataset=document['artifact']['collection_id'],
        imported_manifest_hash=payload['manifest_hash'], manifest_hash=digest({k: v for k,v in dict(payload,
            imported_from_dataset=document['artifact']['collection_id'], imported_manifest_hash=payload['manifest_hash']).items()
            if k!='manifest_hash'})), operator)


def rethreshold(store: Store, dataset: str, run_id: str, thresholds: dict[str, float],
                name: str, operator: str) -> dict[str, Any]:
    """Create a derived prediction/configuration from saved scores, without retraining or inference."""
    source = owned(store, dataset, run_id, 'prediction'); p = copy.deepcopy(source['payload'])
    if p['partition'] != 'development':
        raise ValueError('Threshold experiments use Development; do not tune on Test')
    if set(thresholds) != set(p['bundle']['thresholds']) or any(not 0 <= v <= 1 for v in thresholds.values()):
        raise ValueError('Provide a threshold between zero and one for each model dimension')
    p['bundle']=checked_bundle(p['bundle'])
    p['bundle']['thresholds'] = thresholds
    p['bundle']['bundle_hash'] = core.digest({k: v for k, v in p['bundle'].items() if k != 'bundle_hash'})
    p['result'].update(thresholds=thresholds, bundle_hash=p['bundle']['bundle_hash'])
    for prediction in p['result']['predictions']:
        prediction['labels'] = {dim: [label for label, score in values.items()
            if prediction['status'] == 'predicted' and score >= thresholds[dim]]
            for dim, values in prediction['scores'].items()}
    core.validate_results(p['bundle'], p['result'])
    p.update(derived_from=run_id, name=name)
    p['configuration']['thresholds'] = thresholds
    store.add(dataset, 'configuration', p['configuration'], operator)
    return store.add(dataset, 'prediction', p, operator)
