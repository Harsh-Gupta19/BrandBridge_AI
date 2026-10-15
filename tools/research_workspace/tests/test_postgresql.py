"""Opt-in PostgreSQL checks against explicitly disposable databases only.

RESEARCH_TEST_ADMIN_URL must point to the freshly created verification container,
never to a configured CORE database. No configured workspace file is read here.
"""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa

from tools.research_workspace.connections import Connection, reject_same_database
from tools.research_workspace.core_read import CoreReader, extract, source_view
from tools.research_workspace.fixtures import fixture
from tools.research_workspace.storage import Store, collections, records

URL = os.getenv('RESEARCH_TEST_ADMIN_URL')
pytestmark = pytest.mark.skipif(not URL, reason='Explicit disposable PostgreSQL URL not supplied')


def test_postgresql_snapshot_readonly_immutability_and_rollback():
    """Check actual MVCC, DB write rejection, independent schema and immutable guards."""
    admin = sa.create_engine(URL, isolation_level='AUTOCOMMIT')
    assert admin.url.database == 'research_test', 'Only the documented disposable database is accepted'
    database='core_fixture_'+uuid4().hex
    with admin.connect() as c:
        c.execute(sa.text('CREATE DATABASE '+database))
    core_engine = sa.create_engine(admin.url.set(database=database))
    research_engine = sa.create_engine(admin.url)
    core = fixture(Path('unused'), engine=core_engine)
    research = Connection('Disposable PostgreSQL RESEARCH', 'research', research_engine)
    store = Store(research); store.setup(); store.setup()
    reject_same_database(core, research)
    with pytest.raises(ValueError):
        reject_same_database(core, Connection('alias', 'research', core_engine))
    alias_engine=sa.create_engine(core_engine.url.set(host='localhost'))
    try:
        with pytest.raises(ValueError):
            reject_same_database(core,Connection('DNS alias','research',alias_engine))
    finally:
        alias_engine.dispose()
    with source_view(core) as c:
        assert c.execute(sa.text('SHOW transaction_read_only')).scalar_one() == 'on'
        before = c.execute(sa.text('SELECT caption FROM creator_content_items WHERE id=\'post-0\'')).scalar_one()
        with core_engine.begin() as writer:
            writer.execute(sa.text("UPDATE creator_content_items SET caption='Changed after snapshot' WHERE id='post-0'"))
        assert c.execute(sa.text('SELECT caption FROM creator_content_items WHERE id=\'post-0\'')).scalar_one() == before
    with pytest.raises(sa.exc.DBAPIError), source_view(core) as c:
        c.execute(sa.text("UPDATE creator_content_items SET caption='Forbidden' WHERE id='post-0'"))
    identifier = extract(core, store, 'PG study', 'Tester', {})
    assert store.load(identifier)['report']['counts']['posts'] == 9
    with pytest.raises(sa.exc.DBAPIError), store.engine.begin() as c:
        c.execute(collections.update().where(collections.c.id == identifier).values(snapshot={}))
    payload={'post_id':'post-0','reviewer':'Tester','revision':1}
    store.add(identifier,'annotation',payload,'Tester',expected_revision=0)
    with pytest.raises(ValueError):
        store.add(identifier,'annotation',dict(payload,revision=2),'Tester',expected_revision=0)
    row = store.add(identifier, 'fixture', {'value': 1}, 'Tester')
    with pytest.raises(sa.exc.DBAPIError), store.engine.begin() as c:
        c.execute(records.update().where(records.c.id == row['id']).values(payload={}))
    with research_engine.connect() as c:
        names = sa.inspect(c).get_table_names(schema='public')
        assert names == []  # No second application schema created by research setup.
    # Exercise pgvector's dimension constraint directly, avoiding ORM NumPy equality.
    with research_engine.begin() as c:
        c.execute(sa.text('CREATE EXTENSION IF NOT EXISTS vector'))
        c.execute(sa.text('CREATE TEMP TABLE fixture_vector (v vector, dimensions int CHECK(vector_dims(v)=dimensions))'))
        c.execute(sa.text("INSERT INTO fixture_vector VALUES ('[1,0,0]',3)"))
        with pytest.raises(sa.exc.IntegrityError), c.begin_nested():
            c.execute(sa.text("INSERT INTO fixture_vector VALUES ('[1,0]',3)"))
        assert c.execute(sa.text('SELECT count(*) FROM fixture_vector')).scalar_one() == 1
    core_engine.dispose(); research_engine.dispose(); admin.dispose()


def test_postgresql_task_dataset_and_candidate(tmp_path):
    """Exercise task-frozen input, named immutable versions and candidate manifests on PostgreSQL."""
    from tools.research_workspace.tests.test_datasets import prepare_task
    from tools.research_workspace.task_import import extract_task
    from tools.research_workspace.datasets import Datasets
    from tools.research_workspace import models,candidates
    from tools.research_workspace.fixtures import inference
    admin=sa.create_engine(URL,isolation_level='AUTOCOMMIT')
    assert admin.url.database=='research_test'
    database='core_task_fixture_'+uuid4().hex
    with admin.connect() as c:c.execute(sa.text('CREATE DATABASE '+database))
    core_engine=sa.create_engine(admin.url.set(database=database));core=fixture(Path('unused'),engine=core_engine)
    prepare_task(core)
    connection=Connection('Disposable task RESEARCH','research',sa.create_engine(admin.url))
    store=Store(connection);store.setup()
    dataset=extract_task(core,store,'task','Exact task dataset','Tester')
    service=Datasets(store);doc=service.open(dataset)
    assert doc['snapshot']['task_import']['missing_source_ids']==['post-1']
    proposal=service.version_preview(dataset,'independent_human')
    version=service.freeze(dataset,proposal,'Baseline version','Tester')
    run=models.classify(store,dataset,version['id'],'development','Tester',tmp_path/'pg-inference',inference=inference)
    report=service.compare(dataset,[run['id']],'Tester')
    saved=candidates.save(store,dataset,run['id'],'Candidate','Disposable evidence','Tester',report['id'],True)
    path=tmp_path/'pg-candidate.json';candidates.export(store,dataset,saved['id'],str(path))
    assert candidates.import_manifest(store,dataset,str(path),'Tester')['payload']['trained_weights'] is False
    core_engine.dispose();connection.engine.dispose();admin.dispose()
