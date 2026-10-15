"""Exact annotation-task copying using the existing consistent core read adapter."""
from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from sqlalchemy.engine import Connection as SQLConnection

from .common import plain, text_hash
from .connections import Connection, reject_same_database
from .core_read import CoreReader, source_view, extraction_report, preview_fingerprint
from .storage import Store
from .vectors import verify


def read_rows(connection: SQLConnection, name: str) -> list[dict[str, Any]]:
    """Reflect optional annotation tables inside the caller's single source transaction."""
    if name not in sa.inspect(connection).get_table_names():
        return []
    table = sa.Table(name, sa.MetaData(), autoload_with=connection)
    return [plain(dict(row)) for row in connection.execute(sa.select(table)).mappings()]


def tasks(core: Connection) -> list[dict[str, Any]]:
    """List task names, original policies, item counts and saved item review coverage."""
    with source_view(core) as connection:
        items = read_rows(connection, 'annotation_task_items')
        decisions = read_rows(connection, 'annotation_decisions')
        saved = {r['item_id'] for r in decisions if r['status'] == 'Saved'}
        return [dict(id=t['id'], name=t.get('name', t['id']), policy=t['label_schema'].get('version', 'unknown'),
                     items=sum(i['task_id'] == t['id'] for i in items),
                     reviewed=sum(i['task_id'] == t['id'] and i['id'] in saved for i in items),
                     created_at=t.get('created_at', 'unavailable'))
                for t in read_rows(connection, 'annotation_tasks')]


def snapshot(core: Connection, task_id: str, cancel: Event | None = None,
             include_embeddings: bool = True) -> dict[str, Any]:
    """Copy one task's frozen captions and histories, preserving changed/deleted source context."""
    with source_view(core) as connection:
        selected = [t for t in read_rows(connection, 'annotation_tasks') if t['id'] == task_id]
        if len(selected) != 1:
            raise ValueError('Select an existing annotation task')
        all_items=read_rows(connection,'annotation_task_items')
        items = [i for i in all_items if i['task_id'] == task_id]
        if not items:
            raise ValueError('This task has no frozen caption items')
        if len({i['source_id'] for i in items}) != len(items):
            raise ValueError('Task contains duplicate source identities; cannot merge histories')
        result = CoreReader(core).snapshot({'post_ids': [i['source_id'] for i in items]},
            include_embeddings=include_embeddings, cancel=cancel, _connection=connection)
        current = {p['id']: p for p in result['entities']['posts']}
        frozen = []
        changed, missing = [], []
        for item in items:
            if cancel and cancel.is_set():
                raise InterruptedError('Task copy cancelled')
            text = item['caption']
            if text_hash(text) != item['caption_hash']:
                raise ValueError('Task caption hash is invalid; source task must be investigated')
            source = current.get(item['source_id'])
            if source is None:
                missing.append(item['source_id'])
            elif source['caption_sha256'] != item['caption_hash']:
                changed.append(item['source_id'])
            historical = item.get('snapshot') or {}
            # Do not infer historical collaborators/platform identity from current data.
            post = dict(source or {}, id=item['source_id'], post_id=item['source_id'],
                creator_id=item.get('creator_id') or historical.get('creator_id') or (source or {}).get('creator_id'),
                caption=text, observed_caption=text, caption_sha256=item['caption_hash'],
                source_task_id=task_id, source_item_id=item['id'], source_missing=source is None,
                current_caption_sha256=(source or {}).get('caption_sha256'),
                caption_changed=item['source_id'] in changed)
            for field in ('creator_ids', 'collaborative_creator_ids', 'platform', 'external_content_id'):
                if field in historical:
                    post[field] = historical[field]
            post['collaborative_creator_ids'] = sorted(set(post.get('collaborative_creator_ids', []) +
                ([post['creator_id']] if post['creator_id'] else [])))
            frozen.append(post)
        result['entities']['posts'] = frozen
        creator_ids = {p['creator_id'] for p in frozen if p['creator_id']}
        known = {c['id'] for c in result['entities']['creators']}
        result['entities']['creators'].extend({'id': cid, 'display_name': 'Historical task creator',
            'bio': None, 'source_context_unavailable': True} for cid in sorted(creator_ids - known))
        annotation = {'annotation_tasks': selected, 'annotation_task_items': items}
        item_ids = {i['id'] for i in items}
        for name in ('annotation_suggestions', 'annotation_decisions', 'annotation_suggestion_exposures'):
            annotation[name] = [r for r in read_rows(connection, name) if r['item_id'] in item_ids]
        decision_ids = {d['id'] for d in annotation['annotation_decisions']}
        annotation['annotation_decision_history'] = [r for r in read_rows(connection, 'annotation_decision_history')
                                                    if r['decision_id'] in decision_ids]
        result['annotations'] = annotation
        source_hashes={(i['source_id'],i['caption_hash']) for i in items}
        related_items={i['id']:i for i in all_items if (i['source_id'],i['caption_hash']) in source_hashes}
        result['annotation_exposure_context']=[dict(e,source_id=related_items[e['item_id']]['source_id'],
            caption_hash=related_items[e['item_id']]['caption_hash'],origin_task_id=related_items[e['item_id']]['task_id'])
            for e in read_rows(connection,'annotation_suggestion_exposures') if e['item_id'] in related_items]
        version = selected[0]['label_schema'].get('version')
        filename = {'1.0': 'LABEL_GUIDE_v1.txt', '2.0': 'LABEL_GUIDE.txt'}.get(version)
        guide = (Path(__file__).parents[1] / 'annotation_facility' / filename).read_text() if filename else None
        result['guides'] = {task_id: {'text': guide, 'hash': text_hash(guide) if guide else None,
            'limitation': 'Guide available at extraction; original historical guide bytes were not stored by core.'}}
        texts = {f"caption:{p['id']}": p['caption'] for p in frozen}
        texts.update({f"bio:{c['id']}": c.get('bio') or '' for c in result['entities']['creators']})
        for embedding in result['embeddings']:
            errors = verify(embedding['job'], embedding['configuration'] or {}, embedding['chunks'],
                            texts[embedding['job']['source_key']])
            embedding.update(verification=errors, reusable=not errors)
        result['task_import'] = {'task_id': task_id, 'name': selected[0].get('name', task_id),
            'changed_source_ids': changed, 'missing_source_ids': missing,
            'input_origin': 'exact annotation task item captions', 'task_only_history': True}
        result['identity_mappings'] = {kind: {r['id']: str(uuid5(NAMESPACE_URL,
            result['source_identity']['id'] + ':' + kind + ':' + r['id'])) for r in rows}
            for kind, rows in {**result['entities'], **annotation}.items()}
        return result


def extract_task(core: Connection, store: Store, task_id: str, name: str, operator: str,
                 preview_hash: str | None = None, cancel: Event | None = None,
                 include_embeddings: bool = True) -> str:
    """Seal one exact task copy or retain a clearly failed attempt, never touching core rows."""
    reject_same_database(core, store.connection)
    identifier = store.start(name, core.identity()['id'], operator)
    try:
        document = snapshot(core, task_id, cancel, include_embeddings)
        if preview_hash and preview_fingerprint(document) != preview_hash:
            raise ValueError('Task changed since preview; preview again')
        if cancel and cancel.is_set():
            raise InterruptedError('Task copy cancelled')
        report = extraction_report(document)
        report['task_import'] = document['task_import']
        store.finish(identifier, document, report)
        return identifier
    except BaseException as exc:
        store.fail(identifier, type(exc).__name__)
        raise
