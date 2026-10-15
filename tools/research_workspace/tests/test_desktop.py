"""Optional native Tk smoke checks using disposable fixtures, with no configured database access."""
from __future__ import annotations

import os
import pytest

from tools.research_workspace.tests.test_workspace import workspace

pytestmark=pytest.mark.skipif(os.getenv('BRANDBRIDGE_GUI_TEST')!='1',reason='Explicit native desktop smoke test not enabled')


def test_two_workspaces_research_sections_and_dataset_tabs(workspace,tmp_path,monkeypatch):
    """Construct both workspace entrances and all named-dataset tabs from an isolated fixture."""
    import tkinter as tk
    from tools.research_workspace.desktop import Desktop
    from tools.research_workspace.datasets import Datasets
    from tools.research_workspace.core_read import extract
    from tools.research_workspace import models
    from tools.research_workspace.fixtures import inference
    core,store=workspace
    dataset=extract(core,store,'GUI fixture','Tester',{})
    service=Datasets(store)
    version=service.freeze(dataset,service.version_preview(dataset,'independent_human'),'Baseline version','Tester')
    run=models.classify(store,dataset,version['id'],'development','Tester',tmp_path/'mock',inference=inference)
    result=service.compare(dataset,[run['id']],'Tester')
    from tools.research_workspace import candidates
    candidates.save(store,dataset,run['id'],'GUI Candidate','','Tester',result['id'],True)
    # Only a mock inference ran; widget construction never loads encoder weights.
    root=tk.Tk();root.withdraw()
    try:
        app=Desktop(root)
        assert [app.workspaces.tab(tab,'text') for tab in app.workspaces.tabs()]==[
            'CORE — Data & Facilities','RESEARCH — Datasets & Experiments']
        launches=[]
        monkeypatch.setattr('tools.research_workspace.desktop.subprocess.Popen',
                            lambda command,cwd:launches.append((command,cwd)))
        app.open_core_console()
        assert launches[0][0][-1]=='--core'
        assert [app.sections.tab(tab,'text') for tab in app.sections.tabs()]==['Create Research Dataset','My Research Datasets','Models & Results']
        app.fill_datasets(service.list());app.opened(service.open(dataset));root.update_idletasks()
        assert len(app.views.tabs.tabs())==7
        assert app.dataset['id']==dataset
        assert app.views.models.version.get()=='Working dataset'
        assert app.views.models.partition.get()=='development'
        assert len(app.views.models.runs.get_children())==1
        assert len(app.views.models.saved.get_children())==1
        app.views.models.compared(result)
        assert 'Micro precision' in app.views.models.metrics.get('1.0','end')
        assert 'common dimensions=' in app.views.models.runs.set(run['id'],'Metrics / coverage')
        assert 'GUI fixture' in app.context.cget('text')
        app.fill_tasks([{'id':'task','name':'Fixture task','policy':'2.0','items':9,'reviewed':9,'created_at':'today'}])
        app.tasks.selection_set('0');root.update()
        assert app.source_request()[1]['task_id']=='task'
    finally:root.destroy()
