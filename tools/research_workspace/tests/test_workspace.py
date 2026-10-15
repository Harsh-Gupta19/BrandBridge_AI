"""Research contracts on disposable fixtures; no configured application database access."""
from __future__ import annotations

import copy
import json
from threading import Event

import pytest
import sqlalchemy as sa

from tools.research_workspace import annotations, completeness, enrichment, evaluation, models, releases
from tools.research_workspace.common import digest
from tools.research_workspace.connections import Connection, Connections, reject_same_database
from tools.research_workspace.core_read import CoreReader, extract
from tools.research_workspace.demo import demonstrate
from tools.research_workspace.fixtures import fixture
from tools.research_workspace.operations import execute
from tools.research_workspace.storage import Store, collections
from tools.research_workspace.vectors import verify


@pytest.fixture
def workspace(tmp_path):
    """Provision independent test files, then close every test-owned engine."""
    core = fixture(tmp_path / 'core.sqlite')
    research = Connection('Research test', 'research', sa.create_engine('sqlite:///' + str(tmp_path / 'research.sqlite')), True)
    store = Store(research); store.setup()
    yield core, store
    core.engine.dispose(); research.engine.dispose()


def test_pgvector_type_is_registered_for_core_reflection():
    """Reflecting mixed-width embedding rows must recognize pgvector without an SAWarning."""
    from sqlalchemy.dialects.postgresql.base import ischema_names

    reflected = ischema_names.get('vector')
    assert reflected is not None
    assert reflected.__module__.startswith('pgvector.sqlalchemy')


def test_explicit_routing_and_no_fallback(workspace, tmp_path, monkeypatch):
    """Research-only operations must not even request a core binding."""
    core, store = workspace
    with pytest.raises(ValueError):
        Store(core)
    with pytest.raises(ValueError):
        reject_same_database(core, Connection('alias', 'research', core.engine, True))
    config = tmp_path / 'connections.json'; config.write_text(json.dumps({'core': {'name': 'Core', 'url_env': 'TEST_MISSING'}}))
    monkeypatch.setenv('DATABASE_URL', 'postgresql://unused/production')
    with pytest.raises(ValueError):
        Connections(config).get('research')
    class OnlyResearch:
        """Reject any accidental CORE connection resolution."""
        def get(self, role):
            """Provide the isolated research engine only."""
            assert role == 'research'
            return store.connection
    assert execute('collections', {}, OnlyResearch()) == []


def test_core_read_only_and_provenance(workspace):
    """Observe SQL and preserve decisions, guides, original run scope and vector integrity."""
    core, store = workspace
    statements = []
    sa.event.listen(core.engine, 'before_cursor_execute', lambda conn, cursor, statement, params, context, many: statements.append(statement))
    identifier = extract(core, store, 'Study', 'Tester', {})
    assert not any(s.lstrip().upper().startswith(('INSERT ', 'UPDATE ', 'DELETE ', 'CREATE ', 'DROP ', 'ALTER ')) for s in statements)
    snapshot = store.load(identifier)['snapshot']
    assert len(snapshot['annotations']['annotation_decisions']) == 9
    assert snapshot['guides']['task']['hash']
    assert all(r['reusable'] for r in snapshot['embeddings'])
    assert snapshot['embeddings'][0]['original_run'][0]['counts']['original_total'] == 100
    assert snapshot['identity_mappings']['posts']['post-0'] != 'post-0'
    assert annotations.copied_reviews(snapshot)[0]['annotation_origin'] == 'human independent'
    core.engine.dispose()
    assert len(models.retrieve(store, identifier, snapshot['embeddings'][0]['configuration']['fingerprint'], [1., 0.])) == 9
    with pytest.raises(ValueError):
        store.finish(identifier, {}, {})


def test_shared_post_and_duplicate_grouping(workspace):
    """Shared external post identities connect owners without handle-based identity joins."""
    core, _ = workspace
    with core.engine.begin() as c:
        c.execute(sa.text("UPDATE creator_content_items SET external_content_id='shared' WHERE id IN ('post-0','post-1')"))
    snapshot = CoreReader(core).snapshot({'post_ids': ['post-0']})
    assert snapshot['entities']['posts'][0]['collaborative_creator_ids'] == ['creator-0', 'creator-1']
    assert len(snapshot['entities']['creators']) == 2


@pytest.mark.parametrize('change,reason', [
    ('stale', 'stale_source_text'), ('partial', 'incomplete_chunks'), ('nonfinite', 'invalid_vector'),
    ('revision', 'revision_mismatch'), ('offset', 'chunk_offsets'), ('fingerprint', 'configuration_fingerprint')])
def test_vector_reuse_verification(workspace, change, reason):
    """Reject stale, incomplete or malformed results without encoder/model loading."""
    core, _ = workspace
    snapshot = CoreReader(core).snapshot({}); row = snapshot['embeddings'][0]
    text = snapshot['entities']['posts'][0]['caption']
    if change == 'stale': row['job']['source_hash'] = 'wrong'
    if change == 'partial': row['chunks'] = []
    if change == 'nonfinite': row['chunks'][0]['embedding'] = [float('nan'), 0]
    if change == 'revision': row['configuration']['revision'] = 'b' * 40
    if change == 'offset': row['chunks'][0]['end_offset'] = 999
    if change == 'fingerprint': row['configuration']['fingerprint'] = 'wrong'
    assert reason in verify(row['job'], row['configuration'], row['chunks'], text)


def test_interrupted_retry_and_snapshot_integrity(workspace):
    """Failed extraction cannot open; retries create a separate complete attempt."""
    core, store = workspace
    event = Event(); event.set()
    with pytest.raises(InterruptedError):
        extract(core, store, 'Cancelled', 'Tester', {}, cancel=event)
    assert store.list()[0]['state'] == 'FAILED'
    with pytest.raises(ValueError): store.load(store.list()[0]['id'])
    identifier = extract(core, store, 'Retry', 'Tester', {})
    with store.engine.begin() as c:
        c.execute(collections.update().where(collections.c.id == identifier).values(snapshot={}))
    with pytest.raises(ValueError): store.load(identifier)


def test_enrichment_nonoverwrite_and_reference_freeze(workspace):
    """Zero enrichment remains valid and synthetic alternatives preserve original missingness."""
    core, store = workspace
    identifier = extract(core, store, 'Study', 'Tester', {})
    snapshot = store.load(identifier)['snapshot']; before = digest(snapshot)
    proposed = enrichment.preview(snapshot, seed=8)
    assert proposed == enrichment.preview(snapshot, seed=8)
    assert not any(v['entity_id'] == 'post-0' and v['field'].endswith('like_count') for v in proposed['values'])
    saved = enrichment.save(store, identifier, proposed, 'Tester')
    assert digest(store.load(identifier)['snapshot']) == before
    ref = annotations.reference(store, identifier, 'Tester', [])
    draft = releases.preview(store, identifier, ref['id'])
    frozen = releases.freeze(store, identifier, draft, 'Tester')
    enrichment.save(store, identifier, enrichment.preview(snapshot, seed=9), 'Tester')
    assert releases.load(store, identifier, frozen['id'])['payload'] == draft
    assert releases.preview(store, identifier, ref['id'], [saved['id']])['enrichment'][0]['id'] == saved['id']
    assert draft['split']['validation']['creator_overlap'] == 0
    assert 'labels' not in releases.inputs(store, identifier, frozen['id'], 'test')['posts'][0]
    assert completeness.state(None) == 'null' and completeness.state(0) == 'observed_zero'


def test_retrieval_unknown_judgments():
    """Incomplete judgments cannot become full ground truth."""
    hits = [{'source_key': 'a', 'score': 1.}, {'source_key': 'b', 'score': 1.}]
    report = evaluation.retrieval(hits, {'a': 2}, 2)
    assert report['judgment_coverage'] == .5 and report['precision_at_effective_k'] is None
    report = evaluation.retrieval(hits, {'a': 2, 'b': 0}, 2, exhaustive_relevant=1, exhaustive_grades={'a': 2, 'b': 0})
    assert report['recall_at_effective_k'] == 1 and report['ndcg_at_k'] == 1


def test_fixture_end_to_end(tmp_path):
    """Exercise extraction through separated release exports and mocked classification metrics."""
    report = demonstrate(tmp_path / 'demo')
    assert report['inspection']['counts']['posts'] == 9
    assert report['research_annotation'][0]['payload']['status'] == 'Draft'
    assert report['evaluation']['payload']['reference_available'] > 0
    manifest = json.loads((tmp_path / 'demo/release/manifest.json').read_text())
    assert manifest['payload']['enrichment'] == []


def test_embedding_checkpoint_resume_without_weights(workspace):
    """Use an injected encoder to verify checkpoint reuse and interrupted source recovery."""
    import numpy as np
    core, store = workspace
    identifier = extract(core, store, 'Study', 'Tester', {}, include_embeddings=False)
    class Tokenizer:
        """Count characters as fixture tokens, including two special tokens."""
        def encode(self, text, **kwargs):
            """Return exact deterministic fixture tokens."""
            return list(text) + [0, 1]
    class Encoder:
        """Provide configuration-complete fake embeddings with no external calls."""
        tokenizer = Tokenizer()
        def settings(self):
            """Declare settings sufficient to verify the fixture vector space."""
            return {'model_id': 'fixture/encoder', 'revision': 'b'*40, 'dimensions': 2,
                'processing_version': 'fixture-v2', 'chunk_tokens': 480, 'chunk_overlap': 0,
                'document_prefix': '', 'normalized': True}
        def encode_exact(self, texts, **kwargs):
            """Return one unit vector per original chunk."""
            return np.array([[1., 0.] for text in texts])
    first = models.generate_embeddings(store, identifier, 'bge', ['caption'], 'Tester', 'b'*40, loader=lambda *a, **k: Encoder())
    second = models.generate_embeddings(store, identifier, 'bge', ['caption'], 'Tester', 'b'*40, loader=lambda *a, **k: Encoder())
    assert first['payload']['generated'] == 9 and second['payload']['reused'] == 9
    event = Event(); event.set()
    with pytest.raises(InterruptedError):
        models.generate_embeddings(store, identifier, 'bge', ['caption'], 'Tester', 'b'*40, cancel=event, loader=lambda *a, **k: Encoder())
    assert len(store.additions(identifier, 'embedding')) == 9


def test_portable_workspace_binding_and_atomic_import(workspace, tmp_path):
    """Validate real portable format with fake native-width vectors, without loading weights."""
    from uuid import uuid4
    from tools.research_workspace import portable
    core, store = workspace
    snapshot = CoreReader(core).snapshot({})
    for post in snapshot['entities']['posts']:
        post.update(id=str(uuid4()), creator_id=str(uuid4()), data_provenance='PUBLIC_OBSERVABLE')
    collection = store.start('Portable', snapshot['source_identity']['id'], 'Tester')
    store.finish(collection, snapshot, {})
    path = tmp_path / 'sources.json'
    exported = portable.export(store, collection, str(path), 'Tester')
    api = portable.runtime()
    from app.ml.embedding_models.registry import MODELS
    spec = MODELS['bge'].spec
    settings = {'model_key': 'bge', 'model_id': spec.model_id, 'native_dimensions': 384, 'dimensions': 384,
        'revision': 'a'*40, 'normalized': True, 'document_prefix': spec.document_prefix,
        'query_prefix': spec.query_prefix, 'chunk_overlap': 0, 'processing_version': 'original-substrings-v1',
        'query_format': 'prefix', 'reduction': 'none', 'chunk_tokens': 480, 'model_limit': 512,
        'packages': {'fixture': '1'}, 'dtype': 'float32'}
    rows = []
    for source in exported['sources']:
        text = source['text']
        rows.append({'source_key': source['key'], 'source_hash': source['digest'],
            'chunks': [{'chunk_index': 0, 'chunk_text': text, 'embedded_text': text, 'start_offset': 0,
                'end_offset': len(text), 'token_count': len(text), 'forced_split': False}],
            'vectors': [[1.] + [0.] * 383]})
    directory = tmp_path / 'returned'; directory.mkdir()
    manifest = {'format': api.FORMAT, 'status': 'COMPLETED', 'configuration': settings,
        'configuration_hash': api.seal(settings), 'bundle_hash': exported['bundle_hash'],
        'results_hash': api.seal(rows), 'sources': len(rows), 'chunks': len(rows)}
    (directory / 'manifest.json').write_text(json.dumps(manifest))
    (directory / 'results.jsonl').write_text('\n'.join(json.dumps(row) for row in rows))
    assert portable.import_results(store, collection, str(path), str(directory), 'Tester')['committed'] is False
    result = portable.import_results(store, collection, str(path), str(directory), 'Tester', commit=True)
    assert result['verified_sources'] == 9
    assert len(store.additions(collection, 'portable_embeddings')) == 1
    exported['research_binding']['collection'] = 'wrong'; path.write_text(json.dumps(exported))
    with pytest.raises(ValueError):
        portable.import_results(store, collection, str(path), str(directory), 'Tester', commit=True)
    assert len(store.additions(collection, 'portable_embeddings')) == 1


def test_research_annotation_conflicts_and_reference_masks(workspace):
    """Separate research edits cannot write CORE or silently become independent AI reviews."""
    from tools.annotation_facility import labels
    core, store = workspace
    collection = extract(core, store, 'Reviews', 'Tester', {})
    statements = []
    sa.event.listen(core.engine, 'before_cursor_execute', lambda conn, cursor, statement, params, context, many: statements.append(statement))
    first = annotations.ResearchEditorStore(store, collection, 'Researcher')
    second = annotations.ResearchEditorStore(store, collection, 'Researcher')
    first.review('post-0'); second.review('post-0')
    payload = labels.blank(); payload['status'] = 'Draft'
    first.save('post-0', payload)
    with pytest.raises(ValueError): second.save('post-0', payload)
    assert statements == []
    synthetic = enrichment.synthetic_text(store, collection, 'New simulated text', 'creator-0', 'Tester', 'manually authored scenario')
    selected = annotations.posts(store, collection, [synthetic['id']])
    assert selected[-1]['post_id'].startswith('research:')
    ref = annotations.reference(store, collection, 'Tester', [], synthetic_ids=[synthetic['id']])
    assert not any(row['post_id'] == selected[-1]['post_id'] for row in ref['payload']['labels'])
    assert ref['payload']['coverage']['Topic']['excluded_reasons']['no_review'] == 1
    assert 'source_label_schema' in ref['payload']['source_reviews'][0]


def test_final_test_audit_and_incompatible_comparisons(workspace, tmp_path):
    """Test metrics require an explicit recorded action; incompatible releases are rejected."""
    from tools.research_workspace.fixtures import inference
    core, store = workspace
    collection = extract(core, store, 'Evaluation', 'Tester', {})
    ref = annotations.reference(store, collection, 'Tester', [])
    release = releases.freeze(store, collection, releases.preview(store, collection, ref['id']), 'Tester')
    prediction = models.classify(store, collection, release['id'], 'test', 'Tester', tmp_path / 'test-run', inference=inference)
    with pytest.raises(ValueError):
        evaluation.classification(store, collection, release['id'], [prediction['id']], 'Tester')
    assert store.additions(collection, 'test_use') == []
    result = evaluation.classification(store, collection, release['id'], [prediction['id']], 'Tester', final_test=True)
    assert result['payload']['reference_unavailable'] == 0
    assert len(store.additions(collection, 'test_use')) == 1
    other = releases.freeze(store, collection, releases.preview(store, collection, ref['id'], seed=77), 'Tester')
    with pytest.raises(ValueError):
        evaluation.classification(store, collection, other['id'], [prediction['id']], 'Tester', final_test=True)
    assert len(store.additions(collection, 'test_use')) == 1


def test_console_sections_remain_connected():
    """Every reorganized operation page has concrete launchers; legacy contracts remain addressable."""
    from tools.brandbridge_console.registry import SECTIONS, SECTION_MAP, facilities
    special = {'Overview', 'Models and code', 'Runs and artifacts'}
    entries = facilities()
    for section in set(SECTIONS) - special:
        assert any(SECTION_MAP.get(f.section, f.section) == section for f in entries)
    assert next(f for f in entries if f.id == 'research_workspace').needs_database is False


@pytest.mark.parametrize('width', [384, 768, 1024, 1536])
def test_multiple_vector_dimensions_coexist(workspace, width):
    """Persist different widths together and isolate retrieval/reuse by exact configuration."""
    from tools.research_workspace.vectors import configuration_hash
    core, store = workspace
    collection = extract(core, store, 'Mixed vector widths', 'Tester', {})
    snapshot = store.load(collection)['snapshot']
    source = snapshot['embeddings'][0]
    fingerprints = {}
    for dimensions in (384, 768, 1024, 1536):
        row = copy.deepcopy(source)
        settings = dict(row['configuration']['settings'], dimensions=dimensions,
                        model_id=f'fixture/encoder-{dimensions}')
        fingerprint = configuration_hash(settings)
        row['configuration'].update(settings=settings, dimensions=dimensions,
                                    model_id=settings['model_id'], fingerprint=fingerprint, id=fingerprint)
        row['job']['configuration_id'] = fingerprint
        row['chunks'][0]['embedding'] = [1.] + [0.] * (dimensions - 1)
        assert verify(row['job'], row['configuration'], row['chunks'], snapshot['entities']['posts'][0]['caption']) == []
        store.add(collection, 'embedding', row, 'Tester')
        fingerprints[dimensions] = fingerprint
    assert {r['payload']['configuration']['dimensions'] for r in store.additions(collection, 'embedding')} == {384, 768, 1024, 1536}
    query = [1.] + [0.] * (width - 1)
    assert len(models.retrieve(store, collection, fingerprints[width], query)) == 1
    with pytest.raises(ValueError, match='dimensions'):
        models.retrieve(store, collection, fingerprints[width], [1., 0.])
    # A vector from another model stays incompatible even when widths happen to match.
    selected = next(r['payload'] for r in store.additions(collection, 'embedding') if r['payload']['configuration']['dimensions'] == width)
    settings = selected['configuration']['settings']
    text = snapshot['entities']['posts'][0]['caption']
    assert models.reusable(store, collection, settings, source['job']['source_key'], text)
    assert models.reusable(store, collection, dict(settings, model_id='fixture/different-model'), source['job']['source_key'], text) is None


def test_missing_connection_file_gives_setup_instructions(tmp_path):
    """Explain first-run setup without exposing URLs or attempting a database connection."""
    missing = tmp_path / 'connections.json'
    with pytest.raises(ValueError, match='Connection configuration file not found') as error:
        Connections(missing)
    assert str(missing) in str(error.value)
    assert 'connections.example.json' in str(error.value)


def test_default_connection_file_is_independent_of_working_directory(tmp_path, monkeypatch):
    """Console launch directories must not change the default configuration location."""
    from pathlib import Path
    from tools.research_workspace import connections
    monkeypatch.delenv('BRANDBRIDGE_WORKSPACES_FILE', raising=False)
    monkeypatch.chdir(tmp_path)
    expected = Path(connections.__file__).resolve().parents[2] / '.local/research/connections.json'
    if expected.exists():
        assert Connections().path == expected
    else:
        with pytest.raises(ValueError) as error:
            Connections()
        assert str(expected) in str(error.value)
