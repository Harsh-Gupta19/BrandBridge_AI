"""Dataset-centred service facade over existing snapshots, references and immutable releases."""
from __future__ import annotations

from collections import Counter
from typing import Any

from tools.caption_classifier import core
from . import annotations, completeness, enrichment, models, releases, evaluation, candidates
from .common import digest
from .storage import Store


class Datasets:
    """Present existing collections as named datasets without migrating or duplicating their data."""

    def __init__(self, store: Store):
        """Bind all operations to explicit research storage, with no core adapter dependency."""
        self.store = store

    def list(self) -> list[dict[str, Any]]:
        """Return original dataset identities and names, including interrupted attempts."""
        return self.store.list()

    def open(self, dataset: str) -> dict[str, Any]:
        """Load contents/additions; old compatible collections open in place, with original IDs."""
        source = self.store.load(dataset)
        snapshot = source['snapshot']
        if snapshot.get('format') != 'brandbridge-research-snapshot-v1':
            raise ValueError('Legacy dataset format is unsupported; export/inspect using Advanced')
        additions = self.store.additions(dataset)
        return {'id': dataset, 'name': source['name'], 'connection': self.store.connection.name,
                'source_hash': source['source_hash'], 'snapshot': snapshot, 'report': source['report'],
                'additions': additions, 'inspection': completeness.inspect(snapshot),
                'training': 'Not implemented; configurations do not contain newly trained weights'}

    def label(self, dataset: str, identifier: str, name: str, notes: str, operator: str) -> dict[str, Any]:
        """Append a readable label/notes without modifying the underlying immutable run/version."""
        candidates.owned(self.store, dataset, identifier)
        if not name.strip():
            raise ValueError('A readable name is required')
        return self.store.add(dataset, 'display_label', {'target': identifier, 'name': name, 'notes': notes}, operator)

    def version_preview(self, dataset: str, mode: str = 'ai_assisted_human',
                        annotation_ids: list[str] | None = None, enrichment_ids: list[str] | None = None,
                        synthetic_ids: list[str] | None = None, dimensions: list[str] | None = None,
                        require_labels: bool = False, ratios: tuple[float,float,float] = (.7,.15,.15),
                        seed: int = 42, reference_id: str | None = None) -> dict[str, Any]:
        """Prepare labels and split proposal without saving until the user reviews the preview."""
        selected_dimensions = dimensions or ['Topic', 'Purpose']
        if not selected_dimensions or set(selected_dimensions) - set(core.DESCRIPTIONS):
            raise ValueError('Choose Topic and/or Purpose')
        if reference_id:
            reference = candidates.owned(self.store, dataset, reference_id, 'reference')['payload']
        else:
            rows = annotations.posts(self.store, dataset, synthetic_ids)
            reviews = annotations.reviews(self.store, dataset, annotation_ids or [])
            from tools.caption_classifier.datasets import reference_candidates
            from tools.annotation_facility import labels
            eligible, coverage = reference_candidates({'posts': rows}, reviews, origin_mode=mode)
            reference = {'labels': eligible, 'coverage': coverage, 'review_mode': mode,
                'source_reviews': reviews, 'annotation_ids': annotation_ids or [], 'synthetic_ids': synthetic_ids or [],
                'policy': labels.SCHEMA, 'guide': labels.guide_text(labels.SCHEMA)}
        covered = {(r['post_id'], r['dimension']) for r in reference['labels']}
        rows = annotations.posts(self.store, dataset, reference.get('synthetic_ids'))
        ids = [p['post_id'] for p in rows if not require_labels or all((p['post_id'],d) in covered for d in selected_dimensions)]
        # Existing release preview expects a persisted reference. Pure preview delegates
        # its deterministic allocator directly; saving re-runs this same proposal.
        from tools.dataset_preparation import logic
        from tools.caption_classifier.datasets import dataset_hash
        chosen = [p for p in rows if p['post_id'] in set(ids)]
        if not chosen:
            raise ValueError('No records meet the required label coverage; change reference mode or dimensions')
        split = logic.preview({'dataset': {'dataset_id':dataset,'dataset_hash':dataset_hash(chosen),'posts':chosen},
            'labels':[r for r in reference['labels'] if r['post_id'] in set(ids)],
            'reference': {'source_reviews':reference['source_reviews'], 'coverage':reference['coverage'],
                          'options':{'review_mode':reference['review_mode']}}}, ratios, seed)
        for identifier in enrichment_ids or []:
            candidates.owned(self.store, dataset, identifier, 'enrichment')
        return {'dataset':dataset,'source_hash':self.store.load(dataset)['source_hash'], 'reference':reference,
            'reference_id':reference_id, 'dimensions':selected_dimensions,'require_labels':require_labels,
            'selection':ids,'excluded_records':len(rows)-len(chosen),'enrichment_ids':enrichment_ids or [],
            'seed':seed,'ratios':list(ratios),'split':split}

    def freeze(self, dataset: str, proposed: dict[str, Any], name: str, operator: str) -> dict[str, Any]:
        """Revalidate reviewed labels/selection and save a named immutable version with exact membership."""
        if not name.strip():
            raise ValueError('Give this dataset version a readable name')
        p = proposed; ref = p['reference']
        actual = self.version_preview(dataset,ref['review_mode'],ref['annotation_ids'],p['enrichment_ids'],
            ref.get('synthetic_ids'),p['dimensions'],p['require_labels'],tuple(p['ratios']),p['seed'],p['reference_id'])
        if actual != proposed or not p['split']['feasible']:
            raise ValueError('Version proposal changed or split is infeasible; preview again')
        reference = candidates.owned(self.store,dataset,p['reference_id'],'reference') if p['reference_id'] else self.store.add(dataset,'reference',ref,operator)
        draft = releases.preview(self.store,dataset,reference['id'],p['enrichment_ids'],p['seed'],tuple(p['ratios']),p['selection'],required_dimensions=p['dimensions'],require_labels=p['require_labels'])
        row = releases.freeze(self.store,dataset,draft,operator)
        self.label(dataset,row['id'],name,'Required dimensions: '+', '.join(p['dimensions']),operator)
        return row

    def compare(self, dataset: str, run_ids: list[str], operator: str, final_test: bool = False) -> dict[str, Any]:
        """Evaluate compatible runs on the existing explicit common reference intersection."""
        if not run_ids:
            raise ValueError('Select one or more classification runs')
        rows = [candidates.owned(self.store,dataset,i,'prediction') for i in run_ids]
        scopes = {(r['payload']['release'],r['payload']['partition'],digest(r['payload']['bundle']['posts']),
                   digest(r['payload']['bundle']['descriptions'])) for r in rows}
        if len(scopes) != 1:
            raise ValueError('Runs must share dataset version, partition, exact inputs and label meanings')
        return evaluation.classification(self.store,dataset,rows[0]['payload']['release'],run_ids,operator,final_test)

    def compare_retrieval(self, dataset: str, evaluation_ids: list[str], operator: str) -> dict[str,Any]:
        """Compare only identical query/input/judgment scopes and surface per-ranking judgment coverage."""
        if not evaluation_ids:raise ValueError('Select retrieval evaluations')
        evaluations=[candidates.owned(self.store,dataset,i,'retrieval_evaluation') for i in evaluation_ids]
        runs=[candidates.owned(self.store,dataset,e['payload']['run'],'retrieval_run') for e in evaluations]
        scopes={(r['payload']['query'],r['payload']['release'],r['payload']['partition'],digest(r['payload']['input_scope']),
                 r['payload']['source_hash'],e['payload']['judgment_hash'],e['payload']['metrics']['requested_k']) for r,e in zip(runs,evaluations)}
        if len(scopes)!=1:raise ValueError('Retrieval comparisons require the same query, data scope, judgments and k')
        return self.store.add(dataset,'retrieval_comparison',{'evaluations':evaluation_ids,
            'judged_items':sorted(evaluations[0]['payload']['judgments']),
            'runs':{r['id']:{'configuration':r['payload']['configuration'],'metrics':e['payload']['metrics']} for r,e in zip(runs,evaluations)},
            'unjudged':'Unknown; each ranking reports its own judgment coverage; incomplete metrics are withheld'},operator)
