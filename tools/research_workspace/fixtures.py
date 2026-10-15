"""Disposable core-like fixture and mocked model for the documented offline demo."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import sqlalchemy as sa

from tools.annotation_facility import labels
from .connections import Connection
from .common import text_hash
from .vectors import configuration_hash


def fixture(path: Path, engine: sa.Engine | None = None) -> Connection:
    """Create only new SQLite fixture tables; never resolve configured databases."""
    engine = engine or sa.create_engine('sqlite:///' + str(path))
    metadata = sa.MetaData()
    definitions = {
        'creator_profiles': {'id': sa.String, 'display_name': sa.String, 'bio': sa.String},
        'social_accounts': {'id': sa.String, 'creator_id': sa.String, 'platform': sa.String, 'handle': sa.String},
        'creator_content_items': {'id': sa.String, 'creator_id': sa.String, 'social_account_id': sa.String,
            'caption': sa.String, 'external_content_id': sa.String, 'metrics_json': sa.JSON},
        'annotation_tasks': {'id': sa.String, 'label_schema': sa.JSON},
        'annotation_task_items': {'id': sa.String, 'task_id': sa.String, 'source_id': sa.String, 'caption': sa.String, 'caption_hash': sa.String},
        'annotation_decisions': {'id': sa.String, 'item_id': sa.String, 'payload': sa.JSON, 'revision': sa.Integer,
            'reviewer': sa.String, 'status': sa.String, 'origin': sa.String},
        'embedding_configurations': {'id': sa.String, 'fingerprint': sa.String, 'settings': sa.JSON, 'revision': sa.String, 'dimensions': sa.Integer},
        'embedding_jobs': {'id': sa.String, 'source_key': sa.String, 'source_hash': sa.String, 'configuration_id': sa.String, 'run_id': sa.String, 'status': sa.String, 'chunk_count': sa.Integer},
        'embedding_runs': {'id': sa.String, 'counts': sa.JSON},
        'text_embeddings': {'id': sa.String, 'job_id': sa.String, 'chunk_index': sa.Integer, 'start_offset': sa.Integer,
            'end_offset': sa.Integer, 'chunk_text': sa.String, 'embedded_text': sa.String, 'token_count': sa.Integer, 'embedding': sa.JSON},
    }
    tables = {name: sa.Table(name, metadata, *(sa.Column(k, v, primary_key=k == 'id') for k, v in fields.items()))
              for name, fields in definitions.items()}
    metadata.create_all(engine)
    settings = {'revision': 'a' * 40, 'dimensions': 2, 'processing_version': 'fixture-v1', 'chunk_tokens': 480,
        'document_prefix': '', 'normalized': True, 'model_id': 'fixture/encoder', 'chunk_overlap': 0}
    with engine.begin() as c:
        c.execute(tables['annotation_tasks'].insert(), {'id': 'task', 'label_schema': labels.SCHEMA})
        c.execute(tables['embedding_configurations'].insert(), {'id': 'config', 'fingerprint': configuration_hash(settings),
            'settings': settings, 'revision': settings['revision'], 'dimensions': 2})
        c.execute(tables['embedding_runs'].insert(), {'id': 'run', 'counts': {'original_total': 100}})
        for i in range(9):
            cid, aid, pid, item = f'creator-{i}', f'account-{i}', f'post-{i}', f'item-{i}'
            caption = f'Beauty review number {i}.'
            c.execute(tables['creator_profiles'].insert(), {'id': cid, 'display_name': cid, 'bio': None})
            c.execute(tables['social_accounts'].insert(), {'id': aid, 'creator_id': cid, 'platform': 'INSTAGRAM', 'handle': cid})
            c.execute(tables['creator_content_items'].insert(), {'id': pid, 'creator_id': cid, 'social_account_id': aid,
                'caption': caption, 'external_content_id': f'external-{i}', 'metrics_json': {'like_count': 0} if i == 0 else {}})
            c.execute(tables['annotation_task_items'].insert(), {'id': item, 'task_id': 'task', 'source_id': pid, 'caption': caption, 'caption_hash': text_hash(caption)})
            c.execute(tables['annotation_decisions'].insert(), {'id': f'decision-{i}', 'item_id': item, 'revision': 1,
                'reviewer': 'Fixture human', 'status': 'Saved', 'origin': 'human independent',
                'payload': {'labels': {'Topic': ['Beauty & personal care'], 'Purpose': ['Review/evaluation']}, 'human_confirmed': True}})
            c.execute(tables['embedding_jobs'].insert(), {'id': f'job-{i}', 'source_key': f'caption:{pid}', 'source_hash': text_hash(caption),
                'configuration_id': 'config', 'run_id': 'run', 'status': 'READY', 'chunk_count': 1})
            c.execute(tables['text_embeddings'].insert(), {'id': f'vector-{i}', 'job_id': f'job-{i}', 'chunk_index': 0,
                'start_offset': 0, 'end_offset': len(caption), 'chunk_text': caption, 'embedded_text': caption,
                'token_count': len(caption), 'embedding': [1., 0.]})
    return Connection('Disposable fixture CORE', 'core', engine, test_only=True)


def inference(bundle: dict[str, Any], directory: Path, **kwargs: Any) -> dict[str, Any]:
    """Return contract-valid deterministic predictions; this tests no real model quality."""
    result = {k: bundle[k] for k in ('format', 'run_id', 'bundle_hash', 'model_id', 'dimensions', 'thresholds')}
    result.update(inference_run_id=str(uuid4()), revision_requested=bundle['revision_requested'], revision_resolved='a'*40,
                  predictions=[])
    for p in bundle['posts']:
        scores = {dim: {label: float(label == ('Beauty & personal care' if dim == 'Topic' else 'Review/evaluation'))
                       for label in bundle['descriptions'][dim]} for dim in bundle['dimensions']}
        result['predictions'].append({'post_id': p['post_id'], 'caption_sha256': p['caption_sha256'], 'status': 'predicted',
            'scores': scores, 'labels': {dim: [label for label, value in values.items() if value >= bundle['thresholds'][dim]] for dim, values in scores.items()}})
    return result
