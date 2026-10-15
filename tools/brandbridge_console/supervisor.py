"""Independent per-run supervisor; continues recording if the console is closed."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .history import History, Redactor, now, portable_signature, save_json


def supervise(folder):
    folder = Path(folder)
    metadata = folder / 'run.json'
    record = json.loads(metadata.read_text(encoding='utf-8'))
    root = Path(record['root'])
    redact = Redactor(root)
    lock = threading.Lock()
    stop = threading.Event()
    cancelled = threading.Event()
    process = None

    def update(**changes):
        with lock:
            record.update(changes, heartbeat=now())
            save_json(metadata, record)

    def terminate():
        if process is None:
            return
        for sig, wait in ((signal.SIGINT, 3), (signal.SIGTERM, 2), (signal.SIGKILL, 1)):
            try:
                if os.name == 'nt':
                    process.terminate() if sig != signal.SIGKILL else process.kill()
                else:
                    os.killpg(process.pid, sig)
            except ProcessLookupError:
                return
            # Wait for the whole group, not just the direct child.
            end = time.monotonic() + wait
            while time.monotonic() < end:
                process.poll()
                if os.name == 'nt':
                    alive = process.poll() is None
                else:
                    try:
                        os.killpg(process.pid, 0)
                        alive = True
                    except ProcessLookupError:
                        alive = False
                if not alive:
                    return
                time.sleep(0.05)

    def monitor():
        while not stop.wait(0.3):
            if (folder / 'cancel.request').exists() and record['cancellable']:
                if not cancelled.is_set():
                    cancelled.set()
                    update(cancellation_requested_at=now())
                if process is not None:
                    terminate()
                    return
            update()

    with (folder / 'console.log').open('w', encoding='utf-8', buffering=1) as log:
        try:
            update(supervisor_pid=os.getpid(), status='starting')
            thread = threading.Thread(target=monitor, daemon=True)
            thread.start()
            signature = None
            if record['facility'] in ('portable_validate', 'portable_commit'):
                signature = portable_signature(record['parameters'])
                if record['facility'] == 'portable_commit':
                    validation = History(root, folder.parent).validated(record['parameters'], signature)
                    if signature != record.get('approved_signature') or not validation:
                        raise ValueError('Input files changed or validation is missing; validate again')
            if cancelled.is_set():
                stop.set()
                thread.join(timeout=2)
                update(status='cancelled', finished_at=now())
                return
            env = dict(os.environ)
            env['PYTHONPATH'] = str(root) + os.pathsep + str(root / 'backend') + os.pathsep + env.get('PYTHONPATH', '')
            env['PYTHONUNBUFFERED'] = '1'
            process = subprocess.Popen(record['command'], cwd=record['cwd'], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding='utf-8', errors='replace',
                                       start_new_session=(os.name != 'nt'))
            update(status='running', process_pid=process.pid)
            for line in process.stdout:
                log.write(redact(line))
                if line.startswith('BB_CONSOLE_OUTPUT '):
                    try:
                        path = str(Path(json.loads(line[len('BB_CONSOLE_OUTPUT '):])).resolve())
                        if path not in record['outputs']:
                            update(outputs=[*record['outputs'], path])
                    except (ValueError, TypeError):
                        pass
            code = process.wait()
            stop.set()
            thread.join(timeout=7)
            if cancelled.is_set():
                status = 'cancelled'
            else:
                status = 'completed' if code == 0 else 'failed'
            if code == 0 and signature is not None:
                if portable_signature(record['parameters']) != signature:
                    status = 'failed'
                    log.write('Inputs changed while validating/importing. Validate again.\n')
                elif record['facility'] == 'portable_validate':
                    update(validation_signature=signature)
            update(status=status, exit_code=code, finished_at=now(),
                   duration_seconds=round(time.time() - datetime_timestamp(record['started_at']), 2))
        except BaseException as exc:
            stop.set()
            if process is not None and process.poll() is None:
                terminate()
            message = redact(f'{type(exc).__name__}: {exc}')
            log.write(message + '\n')
            update(status='failed', finished_at=now(), error=message)


def datetime_timestamp(value):
    from datetime import datetime
    return datetime.fromisoformat(value).timestamp()


if __name__ == '__main__':
    with (Path(sys.argv[1]) / 'supervisor.lock').open('a') as ownership:
        try:
            import fcntl
            fcntl.flock(ownership.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            pass
        supervise(sys.argv[1])
