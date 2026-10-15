"""Beginner workflow replay on new disposable fixtures: tasks, versions, Development comparisons and candidates."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import sqlalchemy as sa

from . import task_import, models, candidates, enrichment, releases
from .common import write_json
from .connections import Connection
from .core_read import extract
from .datasets import Datasets
from .fixtures import fixture, inference
from .storage import Store


def demonstrate(directory: Path) -> dict[str,Any]:
    """Create only new fixture files and execute named services without any configured database."""
    directory.mkdir(parents=True,exist_ok=False)
    core=fixture(directory/'core.sqlite')
    research=Connection('Demo RESEARCH','research',sa.create_engine('sqlite:///'+str(directory/'research.sqlite')),True)
    store=Store(research);store.setup()
    with core.engine.begin() as c:
        c.execute(sa.text("UPDATE creator_content_items SET caption='New current text' WHERE id='post-0'"))
    dataset=task_import.extract_task(core,store,'task','Frozen annotation task study','Demo')
    filtered=extract(core,store,'Selected account study','Demo',{'account':'creator-3'})
    core.engine.dispose()
    service=Datasets(store);opened=service.open(dataset)
    version=service.freeze(dataset,service.version_preview(dataset,'independent_human'),'Baseline version · 70/15/15','Demo')
    simulation=enrichment.save(store,dataset,enrichment.preview(opened['snapshot'],seed=42),'Demo')
    service.label(dataset,simulation['id'],'Optional synthetic engagement','Fixed prior; not observed performance','Demo')
    baseline=models.classify(store,dataset,version['id'],'development','Demo',directory/'mock-baseline',inference=inference)
    service.label(dataset,baseline['id'],'Baseline','Mock inference only','Demo')
    changed=candidates.rethreshold(store,dataset,baseline['id'],{'Topic':.6,'Purpose':.6},'Threshold experiment','Demo')
    evaluated=service.compare(dataset,[baseline['id'],changed['id']],'Demo')
    candidate=candidates.save(store,dataset,changed['id'],'Candidate configuration','Fixture evidence; no model quality claim','Demo',evaluated['id'],True)
    candidates.export(store,dataset,candidate['id'],str(directory/'candidate.json'))
    imported=candidates.import_manifest(store,dataset,str(directory/'candidate.json'),'Demo')
    releases.export(store,dataset,version['id'],directory/'fixed-version')
    result={'dataset':{'id':dataset,'name':opened['name']},'filtered_dataset':filtered,
        'verification':opened['report'],'fixed_version':version['id'],'optional_enrichment':simulation['id'],
        'baseline':baseline['id'],'threshold_experiment':changed['id'],'comparison':evaluated,
        'candidate':candidate['id'],'imported_configuration':imported['id'],
        'trained_weights':False,'runtime':'SQLite fixtures and mocked classifier; no core access after import and no real model-quality validation'}
    write_json(directory/'workflow-report.json',result);research.engine.dispose()
    return result


def main() -> None:
    """Require a new directory so reruns cannot overwrite another study or demonstration."""
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    result=demonstrate(parser.parse_args().directory)
    print('Completed named dataset workflow:',result['dataset']['name'])


if __name__=='__main__':main()
