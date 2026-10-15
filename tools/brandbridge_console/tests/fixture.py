"""Lightweight child-process fixture for runner verification."""
import argparse
import subprocess
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--mode', choices=('success', 'failure', 'long', 'grandchild'), default='success')
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
print('hello stdout', flush=True)
print('hello stderr', file=sys.stderr, flush=True)
print('postgresql://test:supersecret@localhost/db', flush=True)
if args.mode == 'grandchild':
    child = subprocess.Popen([sys.executable, '-u', '-c', 'import time;time.sleep(60)'])
    (args.output / 'child.pid').write_text(str(child.pid))
if args.mode in ('long', 'grandchild'):
    time.sleep(60)
(args.output / 'report.html').write_text('<h1>Fixture complete</h1>')
raise SystemExit(7 if args.mode == 'failure' else 0)
