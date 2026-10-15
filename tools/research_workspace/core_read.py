"""Read-only consistent extraction adapter over existing core tables via reflection."""
from __future__ import annotations

import json
import copy
from datetime import date
from contextlib import contextmanager, nullcontext
from pathlib import Path
from threading import Event
from typing import Any, Iterator
from uuid import uuid5, NAMESPACE_URL

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector as _Vector  # noqa: F401 - registers PostgreSQL vector reflection
from sqlalchemy.engine import Connection as SQLConnection

from .common import digest,now,plain,text_hash
from .connections import Connection, reject_same_database
from .storage import Store
from .vectors import verify

FIELDS={
 'creator_profiles':('id','display_name','bio','location','country_code','city','languages','categories',
                     'content_topics','content_formats','audience_summary','data_provenance','import_key','import_metadata',
                     'headline','profile_image_url','travel_willingness','created_at','updated_at'),
 'social_accounts':('id','creator_id','platform','external_account_id','handle','profile_url','account_type','data_provenance','provisional_key','created_at','last_synced_at','sync_status'),
 'creator_content_items':('id','creator_id','social_account_id','external_content_id','media_type','caption',
                          'transcript','published_at','metrics_json','data_provenance','import_key','source_metadata'),
 'social_metric_snapshots':('id','social_account_id','captured_at','followers','total_content','total_views',
                           'platform_specific','sample_size','average_views','median_views','average_likes','average_comments',
                           'engagement_rate','posts_last_30_days','sample_window_start','sample_window_end','data_provenance'),
}
ANNOTATION_TABLES=('annotation_tasks','annotation_task_items','annotation_suggestions',
                   'annotation_decisions','annotation_decision_history','annotation_suggestion_exposures')


@contextmanager
def source_view(binding: Connection) -> Iterator[SQLConnection]:
    """Hold one repeatable-read, read-only core transaction for all related reads."""
    if binding.role!='core':raise ValueError('Extraction source must be CORE')
    with binding.engine.connect() as raw:
        c=raw.execution_options(isolation_level='REPEATABLE READ') if raw.dialect.name=='postgresql' else raw
        with c.begin():
            if c.dialect.name=='postgresql':c.execute(sa.text('SET TRANSACTION READ ONLY'))
            yield c


class CoreReader:
    """Whitelist observed entities; never copy users, authentication or provider tokens."""

    def __init__(self,binding: Connection):
        """Retain only a core-role binding, not an application session factory."""
        if binding.role!='core':raise ValueError('A CORE binding is required')
        self.binding=binding

    def snapshot(self,filters: dict[str,Any],embedding_configs: list[str]|None=None,
                 include_embeddings: bool=True,cancel: Event|None=None,_connection: SQLConnection|None=None) -> dict[str,Any]:
        """Read all source data from one MVCC snapshot; cancellation discards the result."""
        allowed={'post_ids','creator_ids','account_ids','creator','account','platform','media_type','date_from','date_to','nonempty','caption_availability'}
        if set(filters)-allowed:raise ValueError('Unsupported source filter')
        for key in ('date_from','date_to'):
            if filters.get(key):date.fromisoformat(filters[key])
        identity=self.binding.identity()
        with (nullcontext(_connection) if _connection is not None else source_view(self.binding)) as c:
            metadata=sa.MetaData();available=set(sa.inspect(c).get_table_names())
            tables={}
            def table(name: str) -> sa.Table:
                """Reflect only explicitly requested known tables inside the same view."""
                if name not in tables:tables[name]=sa.Table(name,metadata,autoload_with=c)
                return tables[name]
            def rows(name: str,condition: Any=None,fields: tuple[str,...]|None=None) -> list[dict[str,Any]]:
                """Materialize sanitized mappings; optional related tables are reported absent."""
                if cancel and cancel.is_set():raise InterruptedError('Extraction cancelled')
                if name not in available:return []
                t=table(name);columns=[t.c[f] for f in fields if f in t.c] if fields else list(t.c)
                query=sa.select(*columns)
                if condition is not None:query=query.where(condition(t))
                result=[plain(dict(r)) for r in c.execute(query).mappings()]
                return sorted(result,key=lambda r:str(r.get('id','')))
            if 'creator_content_items' not in available:raise ValueError('Core content table is unavailable')
            posts=rows('creator_content_items',fields=FIELDS['creator_content_items'])
            creators=rows('creator_profiles',fields=FIELDS['creator_profiles'])
            accounts=rows('social_accounts',fields=FIELDS['social_accounts'])
            by_creator={r['id']:r for r in creators};by_account={r['id']:r for r in accounts}
            def eligible(post: dict[str,Any]) -> bool:
                """Apply explicit identity and observed-data filters without guessing values."""
                account=by_account.get(post.get('social_account_id'),{});creator=by_creator.get(post['creator_id'],{})
                if filters.get('post_ids') and post['id'] not in filters['post_ids']:return False
                if filters.get('account_ids') and post.get('social_account_id') not in filters['account_ids']:return False
                if filters.get('caption_availability')=='missing' and (post.get('caption') or '').strip():return False
                if filters.get('creator_ids') and post['creator_id'] not in filters['creator_ids']:return False
                account_term=str(filters.get('account','')).casefold()
                if account_term and account_term not in str(account.get('handle') or '').casefold():return False
                term=str(filters.get('creator','')).casefold()
                if term and term not in str(creator.get('display_name','')).casefold() and term not in str(account.get('handle','')).casefold():return False
                if filters.get('platform') and account.get('platform')!=filters['platform']:return False
                if filters.get('media_type') and post.get('media_type')!=filters['media_type']:return False
                if filters.get('date_from') and (not post.get('published_at') or str(post['published_at'])[:10]<filters['date_from']):return False
                if filters.get('date_to') and (not post.get('published_at') or str(post['published_at'])[:10]>filters['date_to']):return False
                return not filters.get('nonempty',False) or bool((post.get('caption') or '').strip())
            for row in creators:
                if 'import_metadata' in row:
                    row['import_metadata']={k:v for k,v in (row['import_metadata'] or {}).items()
                        if k in ('source_file','batch_sha256','field_evidence','profile_source_evidence',
                                 'missing_source_fields','display_name_is_fallback','observed_at')}
            for row in posts:
                if 'source_metadata' in row:
                    row['source_metadata']={k:v for k,v in (row['source_metadata'] or {}).items()
                        if k in ('source_file','batch_sha256','external_id_kind','observed_at','source_evidence','missing_source_fields')}
            chosen=[p for p in posts if eligible(p)];ids={p['id'] for p in chosen}
            # Known shared post owners are retained even if their own caption row
            # wasn't selected. Handles never become surrogate creator identities.
            shared={}
            for post in posts:
                account=by_account.get(post.get('social_account_id'),{})
                if post.get('external_content_id'):
                    shared.setdefault((account.get('platform'),post['external_content_id']),set()).add(post['creator_id'])
            for post in chosen:
                account=by_account.get(post.get('social_account_id'),{})
                post['collaborative_creator_ids']=sorted(shared.get((account.get('platform'),post.get('external_content_id')),{post['creator_id']}))
                post['platform']=account.get('platform');post['post_id']=post['id']
                post['creator_name']=by_creator.get(post['creator_id'],{}).get('display_name',post['creator_id'])
                post['observed_caption']=post.get('caption')
                post['caption']=post.get('caption') or '';post['caption_sha256']=text_hash(post['caption'])
            owner_ids={cid for p in chosen for cid in p['collaborative_creator_ids']}
            account_rows=[a for a in accounts if a['creator_id'] in owner_ids]
            account_ids={a['id'] for a in account_rows}
            entities={'creators':[r for r in creators if r['id'] in owner_ids],'accounts':account_rows,'posts':chosen,
                      'metrics':rows('social_metric_snapshots',lambda t:t.c.social_account_id.in_(account_ids),FIELDS['social_metric_snapshots'])}
            annotation={}
            annotation['annotation_task_items']=rows('annotation_task_items',lambda t:sa.cast(t.c.source_id,sa.String).in_(ids))
            item_ids={r['id'] for r in annotation['annotation_task_items']};task_ids={r['task_id'] for r in annotation['annotation_task_items']}
            annotation['annotation_tasks']=rows('annotation_tasks',lambda t:sa.cast(t.c.id,sa.String).in_(task_ids))
            for name in ('annotation_suggestions','annotation_decisions','annotation_suggestion_exposures'):
                annotation[name]=rows(name,lambda t:sa.cast(t.c.item_id,sa.String).in_(item_ids))
            decision_ids={r['id'] for r in annotation['annotation_decisions']}
            annotation['annotation_decision_history']=rows('annotation_decision_history',lambda t:sa.cast(t.c.decision_id,sa.String).in_(decision_ids))
            guides={}
            for task in annotation['annotation_tasks']:
                version=task['label_schema'].get('version')
                filename='LABEL_GUIDE_v1.txt' if version=='1.0' else 'LABEL_GUIDE.txt' if version=='2.0' else None
                guide=(Path(__file__).parents[1]/'annotation_facility'/filename).read_text() if filename else None
                guides[task['id']]={'text':guide,'hash':text_hash(guide) if guide else None,
                    'limitation':'Guide available at extraction; original historical guide bytes were not stored by core.'}
            copied=[];omissions=[]
            if include_embeddings and 'embedding_jobs' in available:
                source_text={f"caption:{p['id']}":p['caption'] for p in chosen}
                source_text.update({f"bio:{r['id']}":r.get('bio') or '' for r in entities['creators']})
                jobs=rows('embedding_jobs',lambda t:t.c.source_key.in_(source_text))
                wanted={j['configuration_id'] for j in jobs}
                configs={r['id']:r for r in rows('embedding_configurations',lambda t:sa.cast(t.c.id,sa.String).in_(wanted))}
                all_chunks=rows('text_embeddings',lambda t:sa.cast(t.c.job_id,sa.String).in_({j['id'] for j in jobs}))
                chunks_by_job={}
                for chunk in all_chunks:chunks_by_job.setdefault(chunk['job_id'],[]).append(chunk)
                runs={r['id']:r for r in rows('embedding_runs',lambda t:sa.cast(t.c.id,sa.String).in_({j['run_id'] for j in jobs}))}
                for job in jobs:
                    if embedding_configs is not None and job['configuration_id'] not in embedding_configs:continue
                    config=configs.get(job['configuration_id'])
                    chunks=chunks_by_job.get(job['id'],[])
                    for chunk in chunks:
                        if isinstance(chunk.get('embedding'),str):chunk['embedding']=json.loads(chunk['embedding'])
                    errors=verify(job,config or {},chunks,source_text[job['source_key']])
                    run=[runs[job['run_id']]] if job['run_id'] in runs else []
                    copied.append({'job':job,'configuration':config,'chunks':chunks,'original_run':run,
                                   'run_scope':'Original totals may include sources outside this copied subset.',
                                   'reusable':not errors,'verification':errors,'copy_time':now()})
            elif include_embeddings:omissions.append('embedding_tables_unavailable')
            mappings={kind:{r['id']:str(uuid5(NAMESPACE_URL,identity['id']+':'+kind+':'+r['id'])) for r in items}
                      for kind,items in entities.items()}
            return {'format':'brandbridge-research-snapshot-v1','source_identity':identity,'extracted_at':now(),
                    'filters':filters,'entities':entities,'identity_mappings':mappings,'annotations':annotation,
                    'guides':guides,'embeddings':copied,'omissions':omissions,
                    'absent_related_tables':sorted((set(FIELDS)|set(ANNOTATION_TABLES))-available)}


def extraction_report(snapshot: dict[str,Any]) -> dict[str,Any]:
    """Summarize copied subset coverage without claiming original run totals apply."""
    return {'counts':{k:len(v) for k,v in snapshot['entities'].items()},
            'annotations':{k:len(v) for k,v in snapshot['annotations'].items()},
            'embedding_jobs':len(snapshot['embeddings']),
            'reusable_jobs':sum(v['reusable'] for v in snapshot['embeddings']),
            'omissions':snapshot['omissions'],'snapshot_hash':digest(snapshot)}


def extract(core: Connection,store: Store,name: str,operator: str,filters: dict[str,Any],
            preview_hash: str|None=None,cancel: Event|None=None,**options: Any) -> str:
    """Copy consistently, reject stale previews, and leave failed attempts explicitly failed."""
    reject_same_database(core,store.connection)
    identifier=store.start(name,core.identity()['id'],operator)
    try:
        snapshot=CoreReader(core).snapshot(filters,cancel=cancel,**options)
        if preview_hash and preview_fingerprint(snapshot)!=preview_hash:raise ValueError('Source changed since preview')
        if not snapshot['entities']['posts']:raise ValueError('Selection contains no posts')
        if cancel and cancel.is_set():raise InterruptedError('Extraction cancelled')
        store.finish(identifier,snapshot,extraction_report(snapshot))
        return identifier
    except BaseException as exc:
        store.fail(identifier,type(exc).__name__)
        raise


def preview_fingerprint(snapshot: dict[str,Any]) -> str:
    """Include vectors/configurations in preview freshness checks, excluding copy-clock fields."""
    stable=copy.deepcopy(snapshot)
    stable.pop('extracted_at',None)
    for row in stable['embeddings']:
        row.pop('copy_time',None)
    return digest(stable)
