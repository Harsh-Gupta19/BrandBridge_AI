"""Dataset-first regression tests on new disposable fixtures; never configured study databases."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from threading import Event

import pytest
import sqlalchemy as sa

from tools.research_workspace.tests.test_workspace import workspace
from tools.research_workspace import task_import, models, candidates, evaluation
from tools.research_workspace.common import digest, text_hash
from tools.research_workspace.core_read import extract, CoreReader
from tools.research_workspace.datasets import Datasets
from tools.research_workspace.fixtures import inference


def prepare_task(core):
    """Add realistic optional history/provenance and a second unrelated task to a fixture."""
    with core.engine.begin() as c:
        c.execute(sa.text('ALTER TABLE annotation_tasks ADD COLUMN name TEXT'))
        c.execute(sa.text('ALTER TABLE annotation_tasks ADD COLUMN created_at TEXT'))
        c.execute(sa.text('ALTER TABLE annotation_task_items ADD COLUMN creator_id TEXT'))
        c.execute(sa.text('ALTER TABLE annotation_task_items ADD COLUMN snapshot JSON'))
        c.execute(sa.text("UPDATE annotation_tasks SET name='Frozen Beauty Task', created_at='2026-01-01'"))
        c.execute(sa.text("UPDATE annotation_task_items SET creator_id=replace(source_id,'post','creator')"))
        c.execute(sa.text("INSERT INTO annotation_tasks(id,label_schema,name) SELECT 'other',label_schema,'Other task' FROM annotation_tasks WHERE id='task'"))
        c.execute(sa.text("INSERT INTO annotation_task_items(id,task_id,source_id,caption,caption_hash) SELECT 'other-item','other',source_id,caption,caption_hash FROM annotation_task_items WHERE id='item-0'"))
        c.execute(sa.text("UPDATE creator_content_items SET caption='Changed current caption' WHERE id='post-0'"))
        c.execute(sa.text("DELETE FROM creator_content_items WHERE id='post-1'"))
    metadata=sa.MetaData()
    suggestions=sa.Table('annotation_suggestions',metadata,sa.Column('id',sa.String,primary_key=True),sa.Column('item_id',sa.String),sa.Column('payload',sa.JSON))
    exposures=sa.Table('annotation_suggestion_exposures',metadata,sa.Column('id',sa.String,primary_key=True),sa.Column('item_id',sa.String),sa.Column('reviewer_key',sa.String),sa.Column('suggestion_id',sa.String))
    history=sa.Table('annotation_decision_history',metadata,sa.Column('id',sa.String,primary_key=True),sa.Column('decision_id',sa.String),sa.Column('revision',sa.Integer),sa.Column('payload',sa.JSON))
    metadata.create_all(core.engine)
    with core.engine.begin() as c:
        c.execute(suggestions.insert(),{'id':'suggestion','item_id':'item-0','payload':{'labels':{'Topic':['Beauty & personal care']},'human_confirmed':False}})
        c.execute(exposures.insert(),{'id':'exposure','item_id':'item-0','reviewer_key':'fixture human','suggestion_id':'suggestion'})
        c.execute(history.insert(),{'id':'history','decision_id':'decision-0','revision':1,'payload':{'origin':'AI-assisted','notes':'historical evidence'}})


def test_task_copy_exact_text_missing_sources_and_history(workspace):
    """Copy only selected task history; original captions survive current edits and deletions."""
    core,store=workspace;prepare_task(core)
    listing=task_import.tasks(core)
    assert next(t for t in listing if t['id']=='task')['reviewed']==9
    statements=[]
    sa.event.listen(core.engine,'before_cursor_execute',lambda c,u,s,p,x,m:statements.append(s))
    preview=task_import.snapshot(core,'task')
    row=task_import.extract_task(core,store,'task','Named research dataset','Tester')
    doc=store.load(row)['snapshot']
    assert len(doc['entities']['posts'])==9
    assert doc['task_import']['changed_source_ids']==['post-0']
    assert doc['task_import']['missing_source_ids']==['post-1']
    assert next(p for p in doc['entities']['posts'] if p['id']=='post-0')['caption']=='Beauty review number 0.'
    assert next(p for p in doc['entities']['posts'] if p['id']=='post-1')['creator_id']=='creator-1'
    assert [t['id'] for t in doc['annotations']['annotation_tasks']]==['task']
    assert len(doc['annotations']['annotation_task_items'])==9
    assert doc['annotations']['annotation_decision_history'][0]['payload']['notes']=='historical evidence'
    assert doc['annotations']['annotation_suggestions'][0]['payload']['human_confirmed'] is False
    assert doc['annotations']['annotation_suggestion_exposures'][0]['id']=='exposure'
    assert next(v for v in doc['embeddings'] if v['job']['source_key']=='caption:post-0')['reusable'] is True
    assert 'annotation_task_items' in doc['identity_mappings']
    assert not any(s.lstrip().upper().startswith(('INSERT ','UPDATE ','DELETE ','CREATE ','ALTER ')) for s in statements)
    core.engine.dispose()
    assert Datasets(store).open(row)['name']=='Named research dataset'


def test_stale_embedding_for_frozen_caption_is_explicit(workspace):
    """Current-caption vectors cannot be reused for a task's different frozen caption."""
    core,store=workspace;prepare_task(core)
    with core.engine.begin() as c:
        c.execute(sa.text("UPDATE embedding_jobs SET source_hash=:value WHERE source_key='caption:post-0'"),{'value':text_hash('Changed current caption')})
    snapshot=task_import.snapshot(core,'task')
    vector=next(r for r in snapshot['embeddings'] if r['job']['source_key']=='caption:post-0')
    assert 'stale_source_text' in vector['verification'] and not vector['reusable']


def test_task_failed_interrupted_copy_and_retry(workspace):
    """Interrupted attempts stay invalid; retry creates another complete dataset identity."""
    core,store=workspace;cancel=Event();cancel.set()
    with pytest.raises(InterruptedError):task_import.extract_task(core,store,'task','Cancelled','Tester',cancel=cancel)
    assert store.list()[0]['state']=='FAILED'
    with pytest.raises(ValueError):store.load(store.list()[0]['id'])
    identifier=task_import.extract_task(core,store,'task','Retry','Tester')
    assert store.load(identifier)['state']=='COMPLETED'


def test_filter_import_and_existing_dataset_preserved(workspace):
    """Dataset listing reuses old IDs and exact contents rather than cloning/migrating them."""
    core,store=workspace
    old=extract(core,store,'Existing research collection','Tester',{})
    before=store.load(old)
    selected=extract(core,store,'One account','Tester',{'account':'creator-3','nonempty':True})
    assert [p['id'] for p in store.load(selected)['snapshot']['entities']['posts']]==['post-3']
    assert old in {r['id'] for r in Datasets(store).list()}
    assert store.load(old)==before


def test_named_version_roundtrip_masks_and_required_dimensions(workspace):
    """Pure previews do not save references and immutable named versions retain masks/groups."""
    core,store=workspace;dataset=extract(core,store,'Versions','Tester',{})
    service=Datasets(store)
    p=service.version_preview(dataset,'independent_human',dimensions=['Topic'],require_labels=True)
    assert store.additions(dataset,'reference')==[]
    version=service.freeze(dataset,p,'Baseline version','Tester')
    before=copy.deepcopy(version)
    assert version['payload']['split']['validation']['creator_overlap']==0
    assert len(store.additions(dataset,'display_label'))==1
    other=service.version_preview(dataset,'independent_human',seed=99)
    service.freeze(dataset,other,'New version','Tester')
    assert store.get(version['id'])==before
    assert len(store.additions(dataset,'release'))==2


def test_saved_candidate_derived_thresholds_and_manifest_roundtrip(workspace,tmp_path):
    """Derived scores leave baseline immutable; candidates retain truthful model/evaluation lineage."""
    core,store=workspace;dataset=extract(core,store,'Candidates','Tester',{})
    service=Datasets(store);version=service.freeze(dataset,service.version_preview(dataset,'independent_human'),'Version 1','Tester')
    baseline=models.classify(store,dataset,version['id'],'development','Tester',tmp_path/'run',inference=inference)
    before=digest(baseline)
    derived=candidates.rethreshold(store,dataset,baseline['id'],{'Topic':.7,'Purpose':.8},'Threshold experiment','Tester')
    assert digest(store.get(baseline['id']))==before
    assert derived['payload']['derived_from']==baseline['id']
    result=service.compare(dataset,[baseline['id'],derived['id']],'Tester')
    assert len(result['payload']['runs'])==2
    assert result['payload']['evaluated_intersection']
    with pytest.raises(ValueError):candidates.save(store,dataset,baseline['id'],'Invalid candidate','','Tester',candidate=True)
    saved=candidates.save(store,dataset,derived['id'],'Candidate','Development experiment','Tester',result['id'],True)
    assert saved['payload']['trained_weights'] is False and saved['payload']['self_contained'] is False
    assert saved['payload']['configuration']['thresholds']=={'Topic':.7,'Purpose':.8}
    exported=tmp_path/'candidate.json';candidates.export(store,dataset,saved['id'],str(exported))
    imported=candidates.import_manifest(store,dataset,str(exported),'Tester')
    assert imported['kind']=='saved_configuration'
    assert imported['payload']['configuration']==saved['payload']['configuration']
    candidates.export(store,dataset,imported['id'],str(tmp_path/'roundtrip.json'))
    tampered=json.loads(exported.read_text());tampered['artifact']['payload']['trained_weights']=True;exported.write_text(json.dumps(tampered))
    with pytest.raises(ValueError):candidates.import_manifest(store,dataset,str(exported),'Tester')


def test_comparison_scope_block_and_test_threshold_block(workspace,tmp_path):
    """Different versions cannot be compared, and Test scores cannot tune thresholds."""
    core,store=workspace;dataset=extract(core,store,'Scopes','Tester',{})
    service=Datasets(store)
    first=service.freeze(dataset,service.version_preview(dataset,'independent_human'),'One','Tester')
    second=service.freeze(dataset,service.version_preview(dataset,'independent_human',seed=12),'Two','Tester')
    a=models.classify(store,dataset,first['id'],'development','Tester',tmp_path/'a',inference=inference)
    b=models.classify(store,dataset,second['id'],'development','Tester',tmp_path/'b',inference=inference)
    with pytest.raises(ValueError):service.compare(dataset,[a['id'],b['id']],'Tester')
    test=models.classify(store,dataset,first['id'],'test','Tester',tmp_path/'test',inference=inference)
    with pytest.raises(ValueError):candidates.rethreshold(store,dataset,test['id'],{'Topic':.4,'Purpose':.4},'Bad','Tester')


def test_portable_classification_binding(workspace,tmp_path):
    """Existing Colab format imports into only its bound dataset and retains score provenance."""
    import zipfile
    from tools.research_workspace.classification_portable import export, import_results
    core,store=workspace;dataset=extract(core,store,'Portable classifier','Tester',{})
    service=Datasets(store);version=service.freeze(dataset,service.version_preview(dataset,'independent_human'),'Version','Tester')
    exported=tmp_path/'export'
    export(store,dataset,version['id'],'development','a'*40,(.5,.5),str(exported),'Tester')
    bundle=json.loads((exported/'bundle.json').read_text())
    result=inference(bundle,tmp_path)
    archive=tmp_path/'results.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('bundle.json',json.dumps(bundle));z.writestr('results.json',json.dumps(result))
    imported=import_results(store,dataset,str(exported/'research_binding.json'),str(archive),str(tmp_path/'validated'),'Portable baseline','Tester')
    assert imported['payload']['release']==version['id']
    assert Datasets(store).compare(dataset,[imported['id']],'Tester')['payload']['evaluated_intersection']
    other=extract(core,store,'Other dataset','Tester',{})
    with pytest.raises(ValueError):import_results(store,other,str(exported/'research_binding.json'),str(archive),str(tmp_path/'bad'),'Bad','Tester')


def test_query_retrieval_requires_exact_encoder_and_tracks_unknowns(workspace):
    """Use a mocked query encoder and judge only selected hits without inventing ground truth."""
    import numpy as np
    from tools.research_workspace.retrieval_service import search, evaluate
    from tools.research_workspace.vectors import configuration_hash
    core,store=workspace;dataset=extract(core,store,'Retrieval','Tester',{})
    row=copy.deepcopy(store.load(dataset)['snapshot']['embeddings'][0])
    row['configuration']['settings']['model_key']='bge'
    row['configuration']['fingerprint']=configuration_hash(row['configuration']['settings'])
    row['configuration']['settings']['chunk_tokens']=480
    settings=row['configuration']['settings']
    store.add(dataset,'embedding',row,'Tester')
    class Encoder:
        """Provide exact compatible query vectors without weights or network."""
        def settings(self):
            """Return the selected immutable fixture settings."""
            return settings
        def query_input(self,query):
            """Expose query preprocessing to the existing adapter call path."""
            return query
        def encode_exact(self,texts,**kwargs):
            """Return one unit vector for the query."""
            return np.array([[1.,0.]])
    run=search(store,dataset,row['configuration'],'beauty',3,'Tester',loader=lambda *a,**k:Encoder())
    assert run['payload']['hits']
    result=evaluate(store,dataset,run['id'],{},'Tester')
    assert result['payload']['metrics']['precision_at_effective_k'] is None
    assert result['payload']['metrics']['judgment_coverage']==0


def test_generator_parameters_nonoverwrite(workspace):
    """Configurable fixed-prior parameters remain deterministic, validated and separate from observations."""
    from tools.research_workspace import enrichment
    core,store=workspace;dataset=extract(core,store,'Simulation','Tester',{})
    snapshot=store.load(dataset)['snapshot'];before=digest(snapshot)
    parameters={'log_mean':3.,'log_sigma':.5,'comment_fraction':[0,.2]}
    proposed=enrichment.preview(snapshot,parameters=parameters)
    assert proposed==enrichment.preview(snapshot,parameters=parameters)
    enrichment.save(store,dataset,proposed,'Tester')
    assert digest(store.load(dataset)['snapshot'])==before
    with pytest.raises(ValueError):enrichment.preview(snapshot,parameters=dict(parameters,log_sigma=-1))


def test_jsonb_object_order_does_not_change_frozen_label_meanings(workspace,tmp_path):
    """Reordered JSON objects remain compatible while altered vocabularies are rejected."""
    from tools.research_workspace.classification_contract import bundle,descriptions
    core,store=workspace;dataset=extract(core,store,'JSONB order','Tester',{})
    service=Datasets(store);version=service.freeze(dataset,service.version_preview(dataset,'independent_human'),'Version','Tester')
    run=models.classify(store,dataset,version['id'],'development','Tester',tmp_path/'run',inference=inference)
    value=copy.deepcopy(run['payload']['bundle'])
    value['descriptions']={d:dict(reversed(list(labels.items()))) for d,labels in value['descriptions'].items()}
    ordered=bundle(value)
    assert ordered['bundle_hash']==value['bundle_hash']
    assert ordered['descriptions']==value['descriptions']
    with pytest.raises(ValueError):descriptions({'Topic':{'Invented label':'Wrong vocabulary'}})


def test_embedding_candidate_requires_matching_judged_evidence(workspace):
    """Embedding candidates retain compatible judged retrieval evidence, not mere execution success."""
    core,store=workspace;dataset=extract(core,store,'Embedding candidate','Tester',{})
    config=store.load(dataset)['snapshot']['embeddings'][0]['configuration']
    run=store.add(dataset,'model_run',{'state':'COMPLETED','configuration':config,'input_hash':'exact-fixture-inputs','fields':['caption']},'Tester')
    report=store.add(dataset,'retrieval_evaluation',{'release':None,'partition':None,'configuration':config,
        'input_hash':'exact-fixture-inputs','metrics':{'precision_at_effective_k':1,'judgment_coverage':1}},'Tester')
    saved=candidates.save(store,dataset,run['id'],'Embedding candidate','','Tester',report['id'],True)
    assert saved['payload']['configuration']['dimensions']==2
    assert saved['payload']['trained_weights'] is False
    bad=store.add(dataset,'retrieval_evaluation',dict(report['payload'],metrics={'precision_at_effective_k':None}),'Tester')
    with pytest.raises(ValueError):candidates.save(store,dataset,run['id'],'Bad candidate','','Tester',bad['id'],True)


def test_complete_copied_configuration_reuses_without_encoder_weights(workspace):
    """Selecting exact complete copied vectors can succeed even when encoder weights are unavailable."""
    from tools.research_workspace.vectors import configuration_hash
    core,store=workspace;dataset=extract(core,store,'Copied configurations','Tester',{})
    snapshot=store.load(dataset)['snapshot']
    for source in snapshot['embeddings']:
        row=copy.deepcopy(source)
        settings=dict(row['configuration']['settings'],model_id='BAAI/bge-small-en-v1.5',model_key='bge',dimensions=384)
        fingerprint=configuration_hash(settings)
        row['configuration'].update(settings=settings,model_id=settings['model_id'],dimensions=384,fingerprint=fingerprint,id=fingerprint)
        row['job']['configuration_id']=fingerprint;row['chunks'][0]['embedding']=[1.]+[0.]*383
        store.add(dataset,'embedding',row,'Tester')
    def unavailable(*args,**kwargs):
        """Fail if exact vector reuse tries loading an encoder unnecessarily."""
        raise AssertionError('No model should load for complete exact copied coverage')
    run=models.generate_embeddings(store,dataset,'bge',['caption'],'Tester','a'*40,dimensions=384,
                                   expected_settings=settings,loader=unavailable)
    assert run['payload']['encoder_loaded'] is False
    assert run['payload']['reused']==9 and run['payload']['generated']==0
