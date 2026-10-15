"""Declarative console/CLI operations with explicit database routing and review stages."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from . import annotations, completeness, enrichment, evaluation, models, releases, portable, task_import, candidates, classification_portable, retrieval_service
from .datasets import Datasets
from .common import digest
from .connections import Connections
from .core_read import CoreReader, extract, extraction_report, preview_fingerprint
from .storage import Store


@dataclass(frozen=True)
class Operation:
    """Describe the exact routing and editable JSON input for a workspace action."""
    section: str
    reads: str
    writes: str
    example: dict[str, Any]


OPERATIONS = {
    'classification_portable_export': Operation('Models & Results','RESEARCH fixed inputs','local bound notebook + RESEARCH export',{'collection':'','version':'','partition':'development','revision':'main','thresholds':[.5,.5],'directory':'','operator':'Researcher'}),
    'classification_portable_import': Operation('Models & Results','local bound ZIP + RESEARCH export','RESEARCH predictions',{'collection':'','binding_file':'','archive':'','directory':'','name':'Portable run','operator':'Researcher'}),
    'retrieval_query': Operation('Models & Results','RESEARCH vectors and compatible local query encoder','RESEARCH retrieval run',{'collection':'','configuration':{},'query':'','k':10,'operator':'Researcher'}),
    'retrieval_judgments': Operation('Models & Results','RESEARCH ranking and explicit judgments','RESEARCH retrieval evaluation',{'collection':'','run_id':'','judgments':{},'operator':'Researcher'}),
    'tasks': Operation('Create Research Dataset', 'CORE annotation task metadata', 'none', {}),
    'task_preview': Operation('Create Research Dataset', 'CORE frozen annotation task', 'none', {'task_id':''}),
    'task_extract': Operation('Create Research Dataset', 'CORE frozen annotation task', 'RESEARCH named dataset', {'task_id':'','name':'Study','operator':'Researcher'}),
    'dataset_open': Operation('My Research Datasets', 'RESEARCH', 'none', {'collection':''}),
    'version_preview': Operation('My Research Datasets', 'RESEARCH', 'none', {'collection':''}),
    'version_save': Operation('My Research Datasets', 'RESEARCH reviewed proposal', 'RESEARCH immutable version', {'collection':'','proposed':{},'name':'Version 1','operator':'Researcher'}),
    'compare_runs': Operation('Models & Results', 'RESEARCH compatible runs', 'RESEARCH evaluation', {'collection':'','run_ids':[],'operator':'Researcher'}),
    'save_configuration': Operation('Models & Results', 'RESEARCH completed run', 'RESEARCH named configuration', {'collection':'','run_id':'','name':'Baseline','notes':'','operator':'Researcher'}),
    'candidate_export': Operation('Models & Results', 'RESEARCH candidate', 'local manifest', {'collection':'','identifier':'','path':''}),
    'candidate_import': Operation('Models & Results', 'local manifest', 'RESEARCH configuration', {'collection':'','path':'','operator':'Researcher'}),
    'rethreshold': Operation('Models & Results', 'RESEARCH saved development scores', 'RESEARCH derived run', {'collection':'','run_id':'','thresholds':{'Topic':.5,'Purpose':.5},'name':'Threshold experiment','operator':'Researcher'}),
    'connections': Operation('Connections and workspaces', 'named role identities', 'none', {}),
    'setup': Operation('Connections and workspaces', 'CORE identity + RESEARCH version', 'RESEARCH schema only', {}),
    'core_preview': Operation('Core data', 'CORE read-only snapshot', 'none', {'filters': {}}),
    'core_detail': Operation('Core data', 'CORE read-only selected source entities', 'none', {'filters': {'post_ids': []}, 'include_embeddings': False}),
    'extract': Operation('Research extraction and collections', 'CORE read-only snapshot', 'RESEARCH collection', {'name': 'Study', 'filters': {}, 'operator': 'Researcher'}),
    'extraction_abandon': Operation('Backup/export and recovery', 'RESEARCH interrupted attempt', 'RESEARCH failure status only', {'identifier': '', 'operator': 'Researcher'}),
    'collections': Operation('Research extraction and collections', 'RESEARCH', 'none', {}),
    'inspect': Operation('Completeness and enrichment', 'RESEARCH snapshot + selected enrichment', 'none', {'collection': '', 'enrichment_id': None}),
    'detail': Operation('Completeness and enrichment', 'RESEARCH original entities', 'none', {'collection': '', 'entity': 'posts', 'id': ''}),
    'completeness_export': Operation('Completeness and enrichment', 'RESEARCH', 'local CSV/JSON', {'collection': '', 'directory': '.local/research/reports'}),
    'enrichment_preview': Operation('Completeness and enrichment', 'RESEARCH', 'none', {'collection': '', 'seed': 42}),
    'enrichment_save': Operation('Completeness and enrichment', 'RESEARCH + reviewed preview', 'RESEARCH addition', {'collection': '', 'proposed': {}, 'operator': 'Researcher'}),
    'synthetic_text': Operation('Completeness and enrichment', 'RESEARCH', 'RESEARCH new text identity', {'collection': '', 'caption': '', 'creator_id': '', 'assumptions': '', 'operator': 'Researcher'}),
    'reference': Operation('Annotation and policies', 'RESEARCH exact annotation versions', 'RESEARCH reference', {'collection': '', 'annotation_ids': [], 'mode': 'independent_human', 'operator': 'Researcher'}),
    'release_preview': Operation('Datasets, references and splits', 'RESEARCH exact versions', 'none', {'collection': '', 'reference_id': '', 'enrichment_ids': [], 'seed': 42}),
    'release_freeze': Operation('Datasets, references and splits', 'RESEARCH + reviewed preview', 'RESEARCH immutable release', {'collection': '', 'proposed': {}, 'operator': 'Researcher'}),
    'release_export': Operation('Backup/export and recovery', 'RESEARCH release', 'new local directory', {'collection': '', 'identifier': '', 'directory': '.local/research/release'}),
    'catalogue': Operation('Models and inference', 'local capabilities + RESEARCH configurations', 'none', {'collection': ''}),
    'model_preview': Operation('Models and inference', 'RESEARCH inputs and local capabilities', 'none', {'collection': '', 'model': 'bge', 'fields': ['caption']}),
    'embeddings': Operation('Models and inference', 'RESEARCH inputs; locally cached weights', 'RESEARCH checkpoints', {'collection': '', 'model': 'bge', 'fields': ['caption'], 'revision': '', 'operator': 'Researcher'}),
    'retrieve': Operation('Models and inference', 'RESEARCH vectors only; no encoder', 'none', {'collection': '', 'configuration': '', 'query_vector': [], 'top_k': 10}),
    'classify': Operation('Models and inference', 'RESEARCH release; cached mDeBERTa', 'RESEARCH predictions + local files', {'collection': '', 'release_id': '', 'partition': 'development', 'directory': '.local/research/inference', 'operator': 'Researcher'}),
    'classification_evaluate': Operation('Evaluation and comparisons', 'RESEARCH release + compatible predictions', 'RESEARCH evaluation/test-use audit', {'collection': '', 'release_id': '', 'prediction_ids': [], 'final_test': False, 'operator': 'Researcher'}),
    'retrieval_evaluate': Operation('Evaluation and comparisons', 'supplied explicit relevance judgments', 'none', {'hits': [], 'judgments': {}, 'k': 10}),
    'portable_export': Operation('Models and inference', 'RESEARCH snapshot', 'local source bundle + RESEARCH binding', {'collection': '', 'path': '.local/research/sources.json', 'operator': 'Researcher', 'fields': ['caption']}),
    'portable_import': Operation('Models and inference', 'local returned results + RESEARCH binding', 'RESEARCH only when commit=true', {'collection': '', 'bundle_path': '', 'directory': '', 'operator': 'Researcher', 'commit': False}),
    'artifacts': Operation('Runs and artifacts', 'RESEARCH', 'none', {'collection': ''}),
}


def execute(action: str, values: dict[str, Any], connections: Connections,
            cancel: Event | None = None, progress: Any = None) -> Any:
    """Run one declared action; research-only actions never resolve a CORE engine."""
    if action not in OPERATIONS:
        raise ValueError('Unknown workspace operation')
    args = dict(values)
    if progress:progress(f'{action}: reads {OPERATIONS[action].reads}; writes {OPERATIONS[action].writes}')
    if action in ('connections', 'setup', 'extract','task_extract'):
        core, research = connections.pair()
        try:
            if action == 'connections':
                return {c.role: {'name': c.name, **c.identity()} for c in (core, research)}
            store = Store(research)
            if action == 'setup':
                store.setup()
                return {'schema': 'research', 'status': 'ready'}
            if action=='task_extract':
                return {'collection':task_import.extract_task(core,store,cancel=cancel,**args)}
            return {'collection': extract(core, store, cancel=cancel, **args)}
        finally:
            core.engine.dispose()
            research.engine.dispose()
    if action in ('core_preview','core_detail','tasks','task_preview'):
        core = connections.get('core')
        try:
            if action=='tasks':return task_import.tasks(core)
            snapshot = task_import.snapshot(core,cancel=cancel,**args) if action=='task_preview' else CoreReader(core).snapshot(cancel=cancel, **args)
            if action=='core_detail':
                return {'entities':snapshot['entities'],'source_identity':snapshot['source_identity']}
            return {'report': extraction_report(snapshot), 'completeness': completeness.inspect(snapshot),
                    'preview_hash': preview_fingerprint(snapshot),
                    'task_import':snapshot.get('task_import'),
                    'posts':snapshot['entities']['posts'],
                    'embedding_configurations': list({r['configuration']['id']:r['configuration'] for r in snapshot['embeddings'] if r.get('configuration')}.values())}
        finally:
            core.engine.dispose()
    if action == 'retrieval_evaluate':
        return evaluation.retrieval(**args)
    research = connections.get('research')
    try:
        store = Store(research)
        collection = args.pop('collection', None)
        if action == 'extraction_abandon':
            store.abandon(**args)
            return {'status': 'failed attempt retained; retry extraction into a new collection'}
        if action=='classification_portable_export':return classification_portable.export(store,collection,**args)
        if action=='classification_portable_import':return classification_portable.import_results(store,collection,**args)
        if action=='retrieval_query':return retrieval_service.search(store,collection,**args)
        if action=='retrieval_judgments':return retrieval_service.evaluate(store,collection,**args)
        if action=='dataset_open':return Datasets(store).open(collection)
        if action=='version_preview':return Datasets(store).version_preview(collection,**args)
        if action=='version_save':return Datasets(store).freeze(collection,**args)
        if action=='compare_runs':return Datasets(store).compare(collection,**args)
        if action=='save_configuration':return candidates.save(store,collection,**args)
        if action=='candidate_export':return candidates.export(store,collection,**args)
        if action=='candidate_import':return candidates.import_manifest(store,collection,**args)
        if action=='rethreshold':return candidates.rethreshold(store,collection,**args)
        if action == 'collections':
            return store.list()
        if action == 'artifacts':
            return store.additions(collection, **args)
        if action == 'detail':
            rows = store.load(collection)['snapshot']['entities'][args['entity']]
            return [row for row in rows if row['id'] == args['id']]
        if action == 'inspect':
            selected = store.get(args['enrichment_id'], 'enrichment') if args.get('enrichment_id') else None
            if selected and selected['collection_id'] != collection:
                raise ValueError('Enrichment belongs to another collection')
            return completeness.inspect(store.load(collection)['snapshot'], selected['payload'] if selected else None)
        if action == 'enrichment_preview':
            return enrichment.preview(store.load(collection)['snapshot'], **args)
        handlers = {'portable_export': portable.export, 'portable_import': portable.import_results, 'completeness_export': completeness.report, 'enrichment_save': enrichment.save,
                    'synthetic_text': enrichment.synthetic_text, 'reference': annotations.reference,
                    'release_preview': releases.preview, 'release_freeze': releases.freeze,
                    'release_export': releases.export, 'catalogue': models.catalogue,
                    'model_preview': models.preview, 'embeddings': models.generate_embeddings, 'retrieve': models.retrieve,
                    'classify': models.classify, 'classification_evaluate': evaluation.classification}
        if action in ('embeddings','classify'):
            args['cancel'] = cancel
            args['progress'] = progress
        return handlers[action](store, collection, **args)
    finally:
        research.engine.dispose()
