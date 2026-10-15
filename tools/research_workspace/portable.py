"""Workspace-bound portable embeddings using the existing offline runtime format."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from .common import digest, now, write_json
from .models import source_texts
from .storage import Store
from .vectors import configuration_hash, verify


def runtime() -> Any:
    """Import validation only; never load encoder weights or application sessions."""
    backend = str(Path(__file__).resolve().parents[2] / 'backend')
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from app.ml.embedding_portable import bundle
    return bundle


def export(store: Store, collection: str, path: str, operator: str,
           fields: list[str] | None = None) -> dict[str, Any]:
    """Bind an existing portable source bundle to an immutable research export artifact.

    Real source UUIDs remain intact. The original portable runtime requires UUIDs;
    research synthetic text is deliberately excluded rather than inventing mappings.
    """
    api = runtime(); source = store.load(collection); snapshot = source['snapshot']
    posts = {p['id']: p for p in snapshot['entities']['posts']}
    creators = {p['id']: p for p in snapshot['entities']['creators']}
    rows = []
    for key, text in sorted(source_texts(snapshot, fields or ['caption']).items()):
        kind, identifier = key.split(':', 1)
        entity = posts[identifier] if kind == 'caption' else creators[identifier]
        row = {'key': key, 'kind': kind, 'creator_id': entity['creator_id'] if kind == 'caption' else identifier,
            'content_id': identifier if kind == 'caption' else None, 'text': text,
            'provenance': entity.get('data_provenance'), 'digest': api.digest(text)}
        api.validate_source(row); rows.append(row)
    document = {'format': api.FORMAT, 'sources': rows, 'bundle_hash': api.seal(rows), 'created_at': now()}
    binding = store.add(collection, 'portable_export', {'source_hash': source['source_hash'], 'bundle': document}, operator)
    document['research_binding'] = {'collection': collection, 'export_id': binding['id'], 'artifact_hash': binding['payload_hash']}
    write_json(path, document)
    return document


def import_results(store: Store, collection: str, bundle_path: str, directory: str,
                   operator: str, commit: bool = False) -> dict[str, Any]:
    """Validate all returned vectors before one atomic research addition; no core import."""
    api = runtime(); bundle = api.load_bundle(bundle_path)
    binding = bundle.get('research_binding', {})
    record = store.get(binding.get('export_id', ''), 'portable_export')
    if record['collection_id'] != collection or binding.get('collection') != collection:
        raise ValueError('Portable target collection mismatch')
    if binding.get('artifact_hash') != record['payload_hash'] or record['payload']['source_hash'] != store.load(collection)['source_hash']:
        raise ValueError('Portable target/source binding mismatch')
    original = {k: v for k, v in bundle.items() if k != 'research_binding'}
    if original != record['payload']['bundle']:
        raise ValueError('Portable source export was modified')
    folder = Path(directory); manifest = json.loads((folder / 'manifest.json').read_text())
    returned = [json.loads(line) for line in (folder / 'results.jsonl').read_text().splitlines()]
    if manifest.get('status') != 'COMPLETED' or manifest.get('format') != api.FORMAT:
        raise ValueError('Portable execution is incomplete')
    if manifest['bundle_hash'] != bundle['bundle_hash'] or manifest['results_hash'] != api.seal(returned):
        raise ValueError('Portable result manifest mismatch')
    settings = manifest['configuration']; api.validate_settings(settings)
    if manifest['configuration_hash'] != api.seal(settings):
        raise ValueError('Portable configuration hash mismatch')
    by_key = {r['source_key']: r for r in returned}
    if len(by_key) != len(returned) or set(by_key) != {s['key'] for s in bundle['sources']} or len(returned) != manifest['sources']:
        raise ValueError('Portable result membership mismatch')
    config = {'id': configuration_hash(settings), 'fingerprint': configuration_hash(settings),
        'settings': settings, 'revision': settings['revision'], 'model_id': settings['model_id'], 'dimensions': settings['dimensions']}
    outputs = []
    for source in bundle['sources']:
        chunks, vectors = api.validate_result(source, by_key[source['key']], settings)
        chunks = copy.deepcopy(chunks)
        for chunk, vector in zip(chunks, vectors, strict=True):
            chunk['embedding'] = vector.tolist()
        job = {'source_key': source['key'], 'source_hash': source['digest'], 'status': 'READY',
            'configuration_id': config['id'], 'chunk_count': len(chunks)}
        errors = verify(job, config, chunks, source['text'])
        if errors:
            raise ValueError('Portable vectors failed research verification')
        outputs.append({'job': job, 'configuration': config, 'chunks': chunks, 'reusable': True,
            'verification': [], 'generation': {'portable_export': record['id'], 'manifest': manifest}})
    if sum(len(o['chunks']) for o in outputs) != manifest['chunks']:
        raise ValueError('Portable chunk total mismatch')
    report = {'verified_sources': len(outputs), 'configuration': config, 'committed': commit}
    if commit:
        report['artifact'] = store.add(collection, 'portable_embeddings', {'outputs': outputs, 'manifest': manifest,
            'export_id': record['id']}, operator, request={'export': record['id'], 'results_hash': manifest['results_hash']})['id']
    return report
