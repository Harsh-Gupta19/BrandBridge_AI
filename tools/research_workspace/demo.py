"""Offline fixture demonstration; creates fresh files and uses no configured connection."""
from __future__ import annotations

import argparse
from pathlib import Path

import sqlalchemy as sa

from . import annotations, completeness, enrichment, evaluation, models, releases
from .common import write_json
from .connections import Connection
from .core_read import extract
from .fixtures import fixture, inference
from .storage import Store


def demonstrate(directory: Path) -> dict:
    """Exercise the zero-enrichment and optional simulation paths on disposable fixtures."""
    directory.mkdir(parents=True, exist_ok=False)
    core = fixture(directory / 'fixture-core.sqlite')
    research = Connection('Disposable RESEARCH', 'research', sa.create_engine('sqlite:///' + str(directory / 'research.sqlite')), True)
    store = Store(research); store.setup()
    collection = extract(core, store, 'Fixture study', 'Demo', {})
    core.engine.dispose()  # All subsequent work is independent of CORE.
    inspection = completeness.inspect(store.load(collection)['snapshot'])
    reference = annotations.reference(store, collection, 'Demo', [])
    zero = releases.freeze(store, collection, releases.preview(store, collection, reference['id']), 'Demo')
    simulated = enrichment.save(store, collection, enrichment.preview(store.load(collection)['snapshot']), 'Demo')
    enriched = releases.freeze(store, collection, releases.preview(store, collection, reference['id'], [simulated['id']]), 'Demo')
    editor = annotations.ResearchEditorStore(store, collection, 'Research reviewer')
    editor.review('post-0')
    draft = __import__('tools.annotation_facility.labels', fromlist=['blank']).blank()
    draft['status'] = 'Draft'
    editor.save('post-0', draft)
    prediction = models.classify(store, collection, zero['id'], 'development', 'Demo', directory / 'mock-inference', inference=inference)
    metrics = evaluation.classification(store, collection, zero['id'], [prediction['id']], 'Demo')
    releases.export(store, collection, zero['id'], directory / 'release')
    result = {'collection': collection, 'inspection': inspection, 'zero_enrichment_release': zero['id'],
        'simulated_release': enriched['id'], 'research_annotation': store.additions(collection, 'annotation'),
        'embedding_retrieval': models.retrieve(store, collection, store.load(collection)['snapshot']['embeddings'][0]['configuration']['fingerprint'], [1., 0.]),
        'evaluation': metrics, 'runtime': 'SQLite fixtures and mocked inference; no PostgreSQL or model quality validation'}
    write_json(directory / 'demo-report.json', result)
    research.engine.dispose()
    return result


def main() -> None:
    """Require a new output directory so demonstrations never replace existing artifacts."""
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('directory', type=Path)
    result = demonstrate(parser.parse_args().directory)
    print('Completed fixture workflow:', result['collection'])


if __name__ == '__main__':
    main()
