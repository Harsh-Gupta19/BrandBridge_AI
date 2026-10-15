"""Atomic local run records, traceability, output discovery and validation gates."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ACTIVE = {'starting', 'running'}


def now():
    return datetime.now(timezone.utc).isoformat()


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp-' + uuid4().hex)
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


def git_info(root):
    def git(*args):
        try:
            p = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                               text=True, timeout=5, check=False)
            return p.stdout.strip() if p.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    commit = git('rev-parse', 'HEAD')
    branch = git('branch', '--show-current')
    status = git('status', '--porcelain', '--untracked-files=normal')
    return {'branch': branch or ('detached HEAD' if commit else 'Unavailable: no Git checkout'),
            'commit': commit, 'dirty': bool(status) if status is not None else None}


class Redactor:
    """Scrub connection URLs, secret assignments and known env/.env secret values."""
    def __init__(self, root, env=None):
        values = dict(os.environ if env is None else env)
        for path in (root / '.env', root / 'backend/.env'):
            if path.is_file():
                for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
                    key, sep, value = line.partition('=')
                    if sep:
                        values[key.strip().removeprefix('export ')] = value.strip().strip('"\'')
        self.secrets = sorted({v for k, v in values.items()
                               if re.search(r'(PASSWORD|SECRET|TOKEN|API_KEY|DATABASE_URL)$', k, re.I)
                               and len(v) >= 4}, key=len, reverse=True)

    def __call__(self, text):
        for value in self.secrets:
            text = text.replace(value, '[redacted]')
        text = re.sub(r'\b(?:postgres(?:ql)?(?:\+[\w]+)?|mysql(?:\+[\w]+)?|mongodb)://[^\s\'"<>]+',
                      '[database URL redacted]', text, flags=re.I)
        text = re.sub(r'((?:password|api_key|access_token|jwt_secret)\s*[=:]\s*)[^\s,;]+',
                      r'\1[redacted]', text, flags=re.I)
        return text


def portable_signature(parameters):
    """Tie a validation to all current input bytes, including checkpoint files."""
    digest = hashlib.sha256()
    digest.update(json.dumps(parameters, sort_keys=True).encode())
    bundle = Path(parameters['bundle'])
    folder = Path(parameters['results'])
    if not bundle.is_file() or not folder.is_dir():
        raise ValueError('Choose an existing bundle and results folder')
    paths = [bundle, *sorted(path for path in folder.rglob('*') if path.is_file())]
    for path in paths:
        digest.update(str(path).encode())
        with path.open('rb') as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(block)
    return digest.hexdigest()


def supervisor_alive(record):
    path = Path(record['folder']) / 'supervisor.lock'
    if path.is_file():
        try:
            import fcntl
            with path.open('a') as handle:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                    return False
                except BlockingIOError:
                    return True
        except ImportError:
            pass
    pid = record.get('supervisor_pid')
    if pid:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            pass
    return False


class History:
    def __init__(self, root, base=None):
        self.root = Path(root).resolve()
        self.base = Path(base) if base else self.root / 'backend/embedding_outputs/console'
        self.base.mkdir(parents=True, exist_ok=True)
        self.warnings = []

    def list(self, reconcile=True):
        records = []
        self.warnings = []
        for path in self.base.glob('*/run.json'):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
                if reconcile and record['status'] in ACTIVE:
                    stamp = datetime.fromisoformat(record.get('heartbeat', record['started_at']))
                    age = (datetime.now(timezone.utc) - stamp).total_seconds()
                    pid = record.get('supervisor_pid')
                    alive = supervisor_alive(record)
                    # Heartbeat delay alone is not proof that a live process stopped.
                    # Give new supervisors time to start on a busy machine.
                    grace = 60 if not pid else 15
                    if age > grace and not alive:
                        record.update(status='interrupted', finished_at=now(),
                                      error='Supervision lost. Inspect logs and backend audit before retrying.')
                        save_json(path, record)
                records.append(record)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.warnings.append(f'Cannot read run record {path.parent.name}: {type(exc).__name__}')
        return sorted(records, key=lambda r: r['started_at'], reverse=True)

    def prepare(self, facility, values):
        from .registry import build_command
        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid4().hex[:8]
        folder = self.base / run_id
        command, cwd, parameters, outputs = build_command(facility, values, self.root, folder)
        folder.mkdir(parents=True)
        record = {'id': run_id, 'facility': facility.id, 'name': facility.name,
                  'execution': facility.execution, 'status': 'starting', 'started_at': now(),
                  'finished_at': None, 'exit_code': None, 'parameters': parameters,
                  'model': parameters.get('model'), 'configurations': parameters.get('config', []),
                  'git': git_info(self.root), 'python': sys.executable,
                  'command': command, 'cwd': str(cwd), 'root': str(self.root),
                  'folder': str(folder), 'outputs': outputs, 'cancellable': facility.cancellable,
                  'writes_database': facility.writes_database,
                  'supervisor_pid': None, 'process_pid': None}
        save_json(folder / 'run.json', record)
        return record

    def launch(self, record):
        env = dict(os.environ)
        env['PYTHONUNBUFFERED'] = '1'
        env['PYTHONPATH'] = str(self.root) + os.pathsep + env.get('PYTHONPATH', '')
        try:
            with (Path(record['folder']) / 'bootstrap.log').open('w') as log:
                process = subprocess.Popen(
                    [sys.executable, '-u', '-m', 'tools.brandbridge_console.supervisor', record['folder']],
                    cwd=self.root, env=env, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=(os.name != 'nt'))
            return process
        except OSError as exc:
            record.update(status='failed', finished_at=now(), error=type(exc).__name__)
            save_json(Path(record['folder']) / 'run.json', record)
            raise

    @staticmethod
    def cancel(record):
        if not record.get('cancellable', True):
            raise ValueError('Close the existing importer window after its active operation finishes.')
        (Path(record['folder']) / 'cancel.request').touch()

    def validated(self, parameters, signature=None):
        signature = signature or portable_signature(parameters)
        return next((r for r in self.list() if r['facility'] == 'portable_validate'
                     and r['status'] == 'completed' and r.get('validation_signature') == signature
                     and r['parameters'] == parameters), None)


def discover_outputs(record):
    candidates = []
    for value in record['outputs']:
        path = Path(value)
        if path.is_file():
            candidates.append(path)
        elif path.is_dir():
            candidates.extend(p for p in path.rglob('*') if p.is_file() and p.suffix.lower()
                              in ('.html', '.json', '.csv', '.txt', '.zip', '.jsonl'))
    return sorted(set(candidates), key=lambda p: (p.suffix != '.html', str(p)))
