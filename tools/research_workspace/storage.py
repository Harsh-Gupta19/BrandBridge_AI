"""Research-only schema/version setup and append-only artifact persistence."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from .common import digest, now, plain
from .connections import Connection

SCHEMA_VERSION=1
metadata=sa.MetaData(schema='research')
JSON=sa.JSON().with_variant(JSONB(),'postgresql')
versions=sa.Table('schema_versions',metadata,sa.Column('version',sa.Integer,primary_key=True))
collections=sa.Table('collections',metadata,
    sa.Column('id',sa.String(36),primary_key=True),sa.Column('name',sa.String(200),nullable=False),
    sa.Column('state',sa.String(16),nullable=False),sa.Column('source_identity',sa.String(64),nullable=False),
    sa.Column('source_hash',sa.String(64)),sa.Column('snapshot',JSON,nullable=False),
    sa.Column('report',JSON,nullable=False),sa.Column('operator',sa.String(160),nullable=False),
    sa.Column('created_at',sa.String(40),nullable=False),
    sa.CheckConstraint("state IN ('EXTRACTING','COMPLETED','FAILED')",name='ck_research_collection_state'))
records=sa.Table('records',metadata,
    sa.Column('id',sa.String(36),primary_key=True),
    sa.Column('collection_id',sa.String(36),sa.ForeignKey('research.collections.id'),nullable=False),
    sa.Column('kind',sa.String(40),nullable=False),sa.Column('version',sa.Integer,nullable=False),
    sa.Column('state',sa.String(16),nullable=False),sa.Column('request_hash',sa.String(64),nullable=False,unique=True),
    sa.Column('payload_hash',sa.String(64),nullable=False),sa.Column('payload',JSON,nullable=False),
    sa.Column('created_at',sa.String(40),nullable=False),sa.Column('operator',sa.String(160),nullable=False),
    sa.UniqueConstraint('collection_id','kind','version',name='uq_research_record_version'))


class Store:
    """Keep all research state under independent metadata, never the application's Base."""

    def __init__(self, connection: Connection):
        """Reject a core-bound write target before opening a database connection."""
        if connection.role!='research':
            raise ValueError('Research storage requires an explicit RESEARCH target')
        self._verified_hashes: dict[str,str]={}
        self.connection=connection
        self.engine=connection.engine
        if self.engine.dialect.name!='postgresql' and not connection.test_only:
            raise ValueError('Production research storage requires PostgreSQL')
        if connection.test_only:
            self.engine=self.engine.execution_options(schema_translate_map={'research':None})

    def setup(self) -> None:
        """Explicit, idempotent research setup; never invoked automatically on launch."""
        with self.engine.begin() as c:
            if self.engine.dialect.name=='postgresql':
                c.execute(sa.text('SELECT pg_advisory_xact_lock(734120609)'))
                c.execute(sa.schema.CreateSchema('research',if_not_exists=True))
            metadata.create_all(c)
            if self.engine.dialect.name=='postgresql':
                from .guards import install
                install(c)
            installed=c.execute(sa.select(versions.c.version)).scalars().all()
            if installed and installed!=[SCHEMA_VERSION]:
                raise ValueError('Unsupported research schema version; use matching tooling')
            if not installed:
                c.execute(versions.insert().values(version=SCHEMA_VERSION))

    def start(self,name: str,source_identity: str,operator: str) -> str:
        """Record an extraction attempt before copying; incomplete work is never browsable."""
        if not name.strip() or not operator.strip():
            raise ValueError('Collection name and operator are required')
        identifier=str(uuid4())
        with self.engine.begin() as c:
            c.execute(collections.insert().values(id=identifier,name=name,state='EXTRACTING',
                source_identity=source_identity,snapshot={},report={},operator=operator,created_at=now()))
        return identifier

    def finish(self,identifier: str,snapshot: dict[str,Any],report: dict[str,Any]) -> None:
        """Seal a complete snapshot atomically; an already sealed snapshot cannot be replaced."""
        with self.engine.begin() as c:
            result=c.execute(collections.update().where(collections.c.id==identifier,
                collections.c.state=='EXTRACTING').values(state='COMPLETED',snapshot=plain(snapshot),
                source_hash=digest(snapshot),report=plain(report)))
            if result.rowcount!=1:
                raise ValueError('Extraction is not in an editable state')

    def fail(self,identifier: str,reason: str) -> None:
        """Keep failed attempts visible without storing raw driver errors or credentials."""
        with self.engine.begin() as c:
            c.execute(collections.update().where(collections.c.id==identifier,
                collections.c.state=='EXTRACTING').values(state='FAILED',report={'failure':reason}))

    def list(self) -> list[dict[str,Any]]:
        """List collection metadata, including interrupted attempts, without loading snapshots."""
        with self.engine.connect() as c:
            return [dict(row) for row in c.execute(sa.select(collections.c.id,collections.c.name,
                collections.c.state,collections.c.source_identity,collections.c.created_at)).mappings()]

    def load(self,identifier: str) -> dict[str,Any]:
        """Require a completed, intact source snapshot before any research operation."""
        with self.engine.connect() as c:
            row=c.execute(sa.select(collections).where(collections.c.id==identifier)).mappings().one()
        if row['state']!='COMPLETED' or digest(row['snapshot'])!=row['source_hash']:
            raise ValueError('Collection is incomplete or its source hash is invalid')
        self._verified_hashes[identifier]=row['source_hash']
        return dict(row)

    def add(self,collection: str,kind: str,payload: dict[str,Any],operator: str,
            state: str='COMPLETED',request: Any=None,expected_revision: int|None=None) -> dict[str,Any]:
        """Append a version transactionally; repeated identical requests reuse an artifact."""
        self.require_completed(collection)
        if not operator.strip() or state not in ('DRAFT','COMPLETED','FAILED'):
            raise ValueError('Operator and valid addition state required')
        key=digest({'collection':collection,'kind':kind,'request':request if request is not None else payload})
        with self.engine.begin() as c:
            if self.engine.dialect.name=='postgresql':
                c.execute(sa.text('SELECT pg_advisory_xact_lock(:key)'),
                          {'key':int(digest(collection+kind)[:15],16)})
            old=c.execute(sa.select(records).where(records.c.request_hash==key)).mappings().first()
            if old:
                if old['payload_hash']!=digest(payload):
                    raise ValueError('Request already exists with different artifact content')
                return dict(old)
            if expected_revision is not None:
                if kind!='annotation':raise ValueError('Revision checks apply to annotations only')
                prior=c.execute(sa.select(records.c.payload).where(records.c.collection_id==collection,records.c.kind=='annotation')).scalars().all()
                actual=sum(p['post_id']==payload['post_id'] and p['reviewer'].casefold()==payload['reviewer'].casefold() for p in prior)
                if actual!=expected_revision:raise ValueError('Review changed; reload before saving')
            version=(c.execute(sa.select(sa.func.max(records.c.version)).where(
                records.c.collection_id==collection,records.c.kind==kind)).scalar() or 0)+1
            row=dict(id=str(uuid4()),collection_id=collection,kind=kind,version=version,state=state,
                     request_hash=key,payload_hash=digest(payload),payload=plain(payload),
                     created_at=now(),operator=operator)
            c.execute(records.insert().values(**row))
            return row

    def get(self,identifier: str,kind: str|None=None) -> dict[str,Any]:
        """Validate the full stored addition before exposing it to adapters."""
        with self.engine.connect() as c:
            row=c.execute(sa.select(records).where(records.c.id==identifier)).mappings().one()
        if row['state']!='COMPLETED' or (kind and row['kind']!=kind) or digest(row['payload'])!=row['payload_hash']:
            raise ValueError('Wrong artifact kind or corrupted artifact')
        return dict(row)

    def additions(self,collection: str,kind: str|None=None) -> list[dict[str,Any]]:
        """List append-only versions in creation order; no implicit active-version mutation."""
        query=sa.select(records).where(records.c.collection_id==collection).order_by(records.c.version)
        if kind:
            query=query.where(records.c.kind==kind)
        with self.engine.connect() as c:
            rows=[dict(row) for row in c.execute(query).mappings()]
        if any(digest(row['payload'])!=row['payload_hash'] for row in rows):
            raise ValueError('Corrupted research addition')
        return rows

    def abandon(self,identifier: str,operator: str) -> None:
        """Mark an interrupted extraction failed explicitly; completed snapshots remain sealed."""
        if not operator.strip():raise ValueError('Operator is required')
        with self.engine.begin() as c:
            result=c.execute(collections.update().where(collections.c.id==identifier,
                collections.c.state=='EXTRACTING').values(state='FAILED',
                report={'failure':'operator abandoned interrupted extraction','operator':operator,'recorded_at':now()}))
            if result.rowcount!=1:raise ValueError('Only an extracting attempt can be abandoned')

    def require_completed(self,identifier: str) -> None:
        """Validate once per service operation, then check immutable snapshot identity without reloading vectors.

        PostgreSQL guards prevent ordinary changes to sealed rows. Explicit load()
        always rehashes the full snapshot; this avoids decoding a large vector copy
        once per new embedding checkpoint while still checking state/hash each time.
        """
        with self.engine.connect() as c:
            row=c.execute(sa.select(collections.c.state,collections.c.source_hash).where(collections.c.id==identifier)).mappings().one()
        if row['state']!='COMPLETED':raise ValueError('Dataset copy is incomplete')
        if self._verified_hashes.get(identifier)!=row['source_hash']:self.load(identifier)
