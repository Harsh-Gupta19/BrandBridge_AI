"""Adapt the existing caption editor to append-only research decisions, without core."""
from __future__ import annotations

import copy
from typing import Any

from tools.annotation_facility import labels
from tools.caption_classifier.datasets import reference_candidates

from .common import digest,now
from .storage import Store


def posts(store: Store,collection: str,synthetic_ids: list[str]|None=None) -> list[dict[str,Any]]:
    """Return frozen source captions plus explicitly selected synthetic text versions."""
    rows=copy.deepcopy(store.load(collection)['snapshot']['entities']['posts'])
    for identifier in synthetic_ids or []:
        item=store.get(identifier,'synthetic_text')
        if item['collection_id']!=collection:raise ValueError('Synthetic text belongs to another collection')
        rows.append(copy.deepcopy(item['payload']))
    return rows


def copied_reviews(snapshot: dict[str,Any]) -> list[dict[str,Any]]:
    """Preserve exact core annotation identities, policies and origin metadata."""
    items={r['id']:r for r in snapshot['annotations']['annotation_task_items']}
    tasks={r['id']:r for r in snapshot['annotations']['annotation_tasks']}
    return [dict(copy.deepcopy(r['payload']),post_id=items[r['item_id']]['source_id'],
                 caption_sha256=items[r['item_id']]['caption_hash'],task_id=items[r['item_id']]['task_id'],
                 decision_id=r['id'],revision=r['revision'],reviewer=r['reviewer'],
                 status=r['status'],annotation_origin=r['origin'],
                 source_label_schema=tasks[items[r['item_id']]['task_id']]['label_schema'])
            for r in snapshot['annotations']['annotation_decisions']]


def reviews(store: Store,collection: str,annotation_ids: list[str]) -> list[dict[str,Any]]:
    """Select exact research versions; never silently substitute the latest labels."""
    result=copied_reviews(store.load(collection)['snapshot'])
    for identifier in annotation_ids:
        row=store.get(identifier,'annotation')
        if row['collection_id']!=collection:raise ValueError('Annotation belongs to another collection')
        value=row['payload'];key=(value['post_id'],value['reviewer'].casefold())
        result=[r for r in result if (r['post_id'],r['reviewer'].casefold())!=key]
        result.append(copy.deepcopy(value))
    return result


class ResearchEditorStore:
    """Implement the existing editor contract with an explicit RESEARCH write target."""

    def __init__(self,store: Store,collection: str,reviewer: str,policy: dict[str,Any]|None=None,
                 synthetic_ids: list[str]|None=None):
        """Choose the editing policy explicitly; historical copies are never revalidated in place."""
        self.store,self.collection,self.reviewer=store,collection,reviewer
        self.schema=labels.supported_schema(policy or labels.SCHEMA)
        self.guide=labels.guide_text(self.schema);self.preferences={};self.loaded_versions={};self.db=self
        self.rows=posts(store,collection,synthetic_ids)
        self._decision_rows=store.additions(collection,'annotation')
        self.task_id=collection
        self.workspace_label=f'RESEARCH · {store.connection.name} · {collection} · writes research.records only'

    def close(self) -> None:
        """No session is shared with the editor or retained after a write."""

    def setting(self,key: str,default: str='') -> str:
        """Return reviewer identity or an editor-local display preference."""
        return self.reviewer if key=='reviewer' else self.preferences.get(key,default)

    def set_setting(self,key: str,value: str) -> None:
        """Keep UI preferences out of source snapshots."""
        self.preferences[key]=value

    def _decisions(self,pid: str) -> list[dict[str,Any]]:
        """Read only this reviewer's versions for the exact selected post."""
        return [r for r in self._decision_rows
                if r['payload']['post_id']==pid and r['payload']['reviewer'].casefold()==self.reviewer.casefold()]

    def review(self,pid: str) -> dict[str,Any]:
        """Return the latest research decision or a blank draft; copied reviews stay separate."""
        decisions=self._decisions(pid);value=copy.deepcopy(decisions[-1]['payload']) if decisions else labels.blank()
        self.loaded_versions[pid]=len(decisions)
        return value

    def posts(self) -> list[dict[str,Any]]:
        """Populate editor status from research decisions; expose copied reviews separately."""
        result=[]
        for p in self.rows:
            r=self.review(p['post_id'])
            result.append(dict(p,handle=p.get('handle',p.get('creator_id','')),format=p.get('media_type',''),
                status=r['status'],annotation_origin=r.get('annotation_origin','human independent'),
                suggestion_assessability='',differs_from_ai=False,history=[]))
        return result

    def suggestion(self,pid: str) -> dict[str,Any]|None:
        """Load only explicit research suggestions; copying a review never makes it a suggestion."""
        rows=[r for r in self.store.additions(self.collection,'suggestion') if r['payload']['post_id']==pid]
        return copy.deepcopy(rows[-1]['payload']) if rows else None

    def mark_exposed(self,pid: str) -> None:
        """Record suggestion exposure before allowing an assisted save."""
        suggestion=self.suggestion(pid)
        if not suggestion:raise ValueError('No research AI suggestion')
        self.store.add(self.collection,'exposure',{'post_id':pid,'reviewer':self.reviewer,
            'caption_hash':next(p['caption_sha256'] for p in self.rows if p['post_id']==pid),
            'suggestion_hash':digest(suggestion)},self.reviewer)

    def was_exposed(self,pid: str) -> bool:
        """Include copied core exposure for the same reviewer and exact caption."""
        p=next(p for p in self.rows if p['post_id']==pid)
        if any(r['payload']['post_id']==pid and r['payload']['reviewer'].casefold()==self.reviewer.casefold()
               for r in self.store.additions(self.collection,'exposure')):return True
        snapshot=self.store.load(self.collection)['snapshot']
        if any(e['source_id']==pid and e['caption_hash']==p['caption_sha256'] and e['reviewer_key']==self.reviewer.strip().casefold()
               for e in snapshot.get('annotation_exposure_context',[])):return True
        if any(r['post_id']==pid and r['caption_sha256']==p['caption_sha256'] and r['reviewer'].strip().casefold()==self.reviewer.strip().casefold()
               and r['annotation_origin']=='AI-assisted' for r in copied_reviews(snapshot)):return True
        items={i['id'] for i in snapshot['annotations']['annotation_task_items']
               if i['source_id']==pid and i['caption_hash']==p['caption_sha256']}
        return any(r['item_id'] in items and r['reviewer_key']==self.reviewer.strip().casefold()
                   for r in snapshot['annotations']['annotation_suggestion_exposures'])

    def save(self,pid: str,payload: dict[str,Any]) -> None:
        """Validate new research labels and append with optimistic conflict protection."""
        self._decision_rows=self.store.additions(self.collection,'annotation')
        if len(self._decisions(pid))!=self.loaded_versions.get(pid,0):raise ValueError('Review changed; reload first')
        p=next(p for p in self.rows if p['post_id']==pid)
        value=labels.check_payload(p['caption'],payload,schema=self.schema)
        value.update(post_id=pid,caption_sha256=p['caption_sha256'],reviewer=self.reviewer,
            revision=self.loaded_versions.get(pid,0)+1,source_label_schema=self.schema,
            schema_version=self.schema['version'],human_confirmed=value['status']=='Saved',
            annotation_origin='AI-assisted' if self.was_exposed(pid) else 'human independent',updated_at=now())
        saved=self.store.add(self.collection,'annotation',value,self.reviewer,expected_revision=self.loaded_versions.get(pid,0))
        self._decision_rows.append(saved)
        self.loaded_versions[pid]=value['revision']

    def export(self,base: str) -> str:
        """Export research annotation additions without pretending to restore core history."""
        from pathlib import Path
        from .common import write_json
        destination=Path(base)/('research_annotations_'+digest(now())[:10]);destination.mkdir(parents=True)
        write_json(destination/'annotations.json',{'collection':self.collection,'workspace':'research',
            'policy':self.schema,'records':self.store.additions(self.collection,'annotation')})
        return str(destination)


def reference(store: Store,collection: str,operator: str,annotation_ids: list[str],
              mode: str='independent_human',synthetic_ids: list[str]|None=None) -> dict[str,Any]:
    """Freeze dimension-specific labels and masks using existing eligibility rules."""
    source_posts=posts(store,collection,synthetic_ids)
    source_reviews=reviews(store,collection,annotation_ids)
    eligible,coverage=reference_candidates({'posts':source_posts},source_reviews,origin_mode=mode)
    return store.add(collection,'reference',{'labels':eligible,'coverage':coverage,'review_mode':mode,
        'source_reviews':source_reviews,'annotation_ids':annotation_ids,'synthetic_ids':synthetic_ids or [],
        'policy':copy.deepcopy(labels.SCHEMA),'guide':labels.guide_text(labels.SCHEMA)},operator)
