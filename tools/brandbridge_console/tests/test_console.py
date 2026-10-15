import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.brandbridge_console.comparison import compare
from tools.brandbridge_console.history import History, Redactor, discover_outputs, now, portable_signature, save_json
from tools.brandbridge_console.inspection import migration_heads, model_inventory
from tools.brandbridge_console.registry import Facility, Input, build_command, core_facilities, facilities, prerequisites, validate

ROOT = Path(__file__).resolve().parents[3]


def fixture(mode='success'):
    return Facility('fixture', 'Fixture', 'Embeddings', 'Synthetic subprocess',
                    'tools.brandbridge_console.tests.fixture', cwd='.',
                    inputs=(Input('mode', 'Mode', 'choice', mode, '--mode', True,
                                  ('success', 'failure', 'long', 'grandchild')),), output_flag='--output')


def wait_record(folder, condition, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        record = json.loads((folder / 'run.json').read_text())
        if condition(record):
            return record
        time.sleep(0.05)
    raise AssertionError(f'Timed out: {record}')


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.facilities = {f.id: f for f in facilities()}

    def test_inventory(self):
        self.assertEqual(len(self.facilities), len(facilities()))
        self.assertEqual(migration_heads(ROOT), ['0015_dataset_splits'])
        rows = model_inventory(ROOT)
        self.assertEqual({r['key']: r['dimensions'] for r in rows if r.get('task') == 'embedding'}, {'bge': 384, 'e5': 384, 'qwen': 1024})
        self.assertIn('Qwen/Qwen3-Embedding-0.6B', [r['model_id'] for r in rows])

    def test_core_workspace_contains_preserved_facilities_only(self):
        """The CORE entrance must expose original tools without research write routes."""
        identifiers = {facility.id for facility in core_facilities()}
        self.assertTrue({'importer','annotation','embed','classification','dataset_preparation'} <= identifiers)
        self.assertNotIn('research_workspace',identifiers)
        self.assertFalse(any(identifier.startswith('research_') for identifier in identifiers))

    def test_cli_arguments_and_optional_limit(self):
        embed = self.facilities['embed']
        clean = validate(embed, {'operator': 'Test operator'}, ROOT)
        self.assertIsNone(clean['limit'])
        command, cwd, params, _ = build_command(embed, clean, ROOT, Path('/tmp/run with spaces'))
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(cwd, ROOT / 'backend')
        self.assertIn('/tmp/run with spaces/outputs', command)
        self.assertNotIn('--limit', command)
        self.assertNotIn('--force', command)
        self.assertEqual(params['types'], ['caption', 'bio'])

    def test_saved_split_runner_registration(self):
        facility = self.facilities['split_classification']
        command, cwd, _, _ = build_command(facility, {}, ROOT, Path('/tmp/split run'))
        self.assertEqual(facility.section, 'Classification')
        self.assertIn('split-gui', command)
        self.assertIn('tools.caption_classifier', command)
        self.assertEqual(cwd, ROOT)

    def test_input_errors(self):
        embed = self.facilities['embed']
        for values in ({'operator': ''}, {'operator': 'x', 'limit': 0},
                       {'operator': 'x', 'batch_size': -1}, {'operator': 'x', 'dimensions': 1025},
                       {'operator': 'x', 'chunk_tokens': 15},
                       {'operator': 'x', 'model': 'all', 'revision': 'a' * 40}):
            with self.assertRaises(ValueError):
                validate(embed, values, ROOT)
        with self.assertRaises(ValueError):
            validate(self.facilities['search'], {'config': ['bad'], 'query': 'travel'}, ROOT)

    def test_path_and_uuid_safety(self):
        with tempfile.TemporaryDirectory(prefix='bundle with spaces ') as tmp:
            bundle = Path(tmp) / 'sources.json'
            bundle.write_text('{}')
            folder = Path(tmp) / 'returned results'
            folder.mkdir()
            args, _, _, _ = build_command(self.facilities['portable_commit'], {
                'bundle': str(bundle), 'results': str(folder), 'operator': 'Test'}, ROOT, Path(tmp) / 'run')
            self.assertIn('--commit', args)
            self.assertIn(str(bundle.resolve()), args)
            self.assertEqual(self.facilities['portable_commit'].requires_validation, 'portable_validate')
        command, _, _, _ = build_command(self.facilities['search'], {
            'query': 'travel $(echo unsafe) `test`',
            'config': ['00000000-0000-0000-0000-000000000001']}, ROOT, Path('/tmp/run'))
        self.assertIn('travel $(echo unsafe) `test`', command)

    def test_missing_prerequisite(self):
        f = Facility('missing', 'Missing', 'Embeddings', '', 'missing.py', execution='script',
                     packages=('brandbridge_nonexistent_package',))
        reasons = prerequisites(f, ROOT)
        self.assertTrue(any('Missing file' in r for r in reasons))
        self.assertTrue(any('Missing Python package' in r for r in reasons))
        self.assertFalse(self.facilities['classification'].unavailable)
        self.assertEqual(self.facilities['classification'].entry_point, 'tools.caption_classifier')

    def test_portable_dimension_revision_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / 'bundle.json'
            bundle.write_text('{}')
            f = self.facilities['portable_infer']
            with self.assertRaises(ValueError):
                validate(f, {'bundle': str(bundle), 'revision': 'main'}, ROOT)
            with self.assertRaises(ValueError):
                validate(f, {'bundle': str(bundle), 'revision': 'a'*40, 'model': 'bge', 'dimensions': 1024}, ROOT)

    def test_redaction(self):
        redact = Redactor(ROOT, {'API_KEY': 'abcdef', 'DB_PASSWORD': 'supersecret'})
        value = redact('abcdef supersecret postgresql+psycopg://user:p@host/db password=xyz')
        for secret in ('abcdef', 'supersecret', 'user:p', 'xyz'):
            self.assertNotIn(secret, value)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='console history ')
        self.history = History(ROOT, Path(self.temp.name))
        self.handles = []

    def tearDown(self):
        for p in self.handles:
            if p.poll() is None:
                p.terminate()
            p.wait(timeout=10)
        self.temp.cleanup()

    def launch(self, mode):
        record = self.history.prepare(fixture(mode), {'mode': mode})
        p = self.history.launch(record)
        self.handles.append(p)
        return Path(record['folder'])

    def test_success_logs_and_restart(self):
        folder = self.launch('success')
        record = wait_record(folder, lambda r: r['status'] == 'completed')
        self.assertEqual(record['exit_code'], 0)
        log = (folder / 'console.log').read_text()
        self.assertIn('hello stdout', log)
        self.assertIn('hello stderr', log)
        self.assertNotIn('supersecret', log)
        self.assertTrue(any(p.name == 'report.html' for p in discover_outputs(record)))
        restarted = History(ROOT, self.history.base)
        self.assertEqual(restarted.list()[0]['id'], record['id'])
        self.assertIn('dirty', record['git'])

    def test_failure_exit_code(self):
        folder = self.launch('failure')
        record = wait_record(folder, lambda r: r['status'] == 'failed')
        self.assertEqual(record['exit_code'], 7)

    def test_streaming_cancellation_and_active_recovery(self):
        folder = self.launch('long')
        running = wait_record(folder, lambda r: r['status'] == 'running')
        end = time.monotonic() + 15
        while time.monotonic() < end and 'hello stdout' not in (folder / 'console.log').read_text():
            time.sleep(0.05)
        self.assertIn('hello stdout', (folder / 'console.log').read_text())
        restarted = History(ROOT, self.history.base)
        self.assertEqual(restarted.list()[0]['status'], 'running')
        restarted.cancel(running)
        record = wait_record(folder, lambda r: r['status'] == 'cancelled')
        self.assertIsNotNone(record['exit_code'])

    def test_cancellation_child_group(self):
        folder = self.launch('grandchild')
        running = wait_record(folder, lambda r: r['status'] == 'running')
        child_file = folder / 'outputs/child.pid'
        end = time.monotonic() + 15
        while not child_file.exists() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(child_file.exists())
        child = int(child_file.read_text())
        self.history.cancel(running)
        wait_record(folder, lambda r: r['status'] == 'cancelled')
        # Linux can retain a dead orphan as a zombie until PID 1 reaps it.
        proc = Path(f'/proc/{child}/stat')
        if proc.exists():
            self.assertEqual(proc.read_text().split()[2], 'Z')

    def test_dead_supervisor_reconciled(self):
        record = self.history.prepare(fixture(), {'mode': 'success'})
        old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        record.update(started_at=old, heartbeat=old, supervisor_pid=99999999, status='running')
        save_json(Path(record['folder']) / 'run.json', record)
        restarted = self.history.list()[0]
        self.assertEqual(restarted['status'], 'interrupted')
        self.assertIsNotNone(restarted['finished_at'])

    def test_live_supervisor_not_interrupted_by_delayed_heartbeat(self):
        try:
            import fcntl
        except ImportError:
            self.skipTest('Ownership lock verification targets macOS/Linux')
        record = self.history.prepare(fixture(), {'mode': 'success'})
        folder = Path(record['folder'])
        old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        record.update(started_at=old, heartbeat=old, supervisor_pid=os.getpid(), status='running')
        save_json(folder / 'run.json', record)
        with (folder / 'supervisor.lock').open('a') as owner:
            fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.history.list()[0]['status'], 'running')
        self.assertEqual(self.history.list()[0]['status'], 'interrupted')

    def test_validation_gate_tied_to_file_contents(self):
        bundle = Path(self.temp.name) / 'bundle.json'
        bundle.write_text('{}')
        results = Path(self.temp.name) / 'returned'
        results.mkdir()
        artifact = results / 'manifest.json'
        artifact.write_text('{}')
        params = {'bundle': str(bundle), 'results': str(results), 'operator': 'Tester'}
        signature = portable_signature(params)
        record = self.history.prepare(fixture(), {'mode': 'success'})
        record.update(facility='portable_validate', status='completed', parameters=params,
                      validation_signature=signature, finished_at=now())
        save_json(Path(record['folder']) / 'run.json', record)
        self.assertIsNotNone(self.history.validated(params))
        artifact.write_text('{"changed":true}')
        self.assertIsNone(self.history.validated(params))

    def test_commit_supervisor_requires_prior_validation(self):
        bundle = Path(self.temp.name) / 'bundle.json'
        bundle.write_text('{}')
        results = Path(self.temp.name) / 'returned'
        results.mkdir()
        params = {'bundle': str(bundle), 'results': str(results), 'operator': 'Test'}
        record = self.history.prepare(fixture(), {'mode': 'success'})
        record.update(facility='portable_commit', parameters=params, approved_signature=portable_signature(params))
        folder = Path(record['folder'])
        save_json(folder / 'run.json', record)
        process = self.history.launch(record)
        self.handles.append(process)
        final = wait_record(folder, lambda r: r['status'] == 'failed')
        self.assertIsNone(final['process_pid'])
        self.assertIn('validation is missing', (folder / 'console.log').read_text())

    def test_gui_modules_import_without_backend_dependencies(self):
        import tools.brandbridge_console.ui
        self.assertTrue(callable(tools.brandbridge_console.ui.launch))

    def test_comparison_escapes_content(self):
        left = self.history.prepare(fixture(), {'mode': 'success'})
        right = self.history.prepare(fixture(), {'mode': 'success'})
        left['parameters']['caption'] = '<script>alert(1)</script>'
        report = compare(left, right, Path(self.temp.name) / 'comparisons')
        text = report.read_text()
        self.assertIn('&lt;script&gt;', text)
        self.assertNotIn('<script>', text)
        self.assertIn('Cosine scores', text)


if __name__ == '__main__':
    unittest.main()
