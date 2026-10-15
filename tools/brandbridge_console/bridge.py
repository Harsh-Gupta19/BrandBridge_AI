"""Tiny launch adapters; the existing tools retain all validation and business logic."""
import argparse
import json
import queue
import runpy
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('tool', choices=('importer', 'package'))
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if args.tool == 'package':
        runpy.run_path(str(root / 'scripts/package_embedding_runtime.py'), run_name='__main__')
        original = root / 'backend/embedding_outputs/portable/embedding_runtime.zip'
        target = args.run_dir / 'embedding_runtime.zip'
        shutil.copy2(original, target)
        print('BB_CONSOLE_OUTPUT ' + json.dumps(str(target)), flush=True)
        return
    import tkinter as tk
    from tools.bulk_import_console.console import Console

    class MirroredQueue(queue.Queue):
        def put(self, item, block=True, timeout=None):
            kind, value = item
            if kind in ('log', 'done', 'error'):
                print(str(value), flush=True)
            if kind == 'report':
                print('BB_CONSOLE_OUTPUT ' + json.dumps(value), flush=True)
            return super().put(item, block=block, timeout=timeout)

    window = tk.Tk()
    app = Console(window)
    app.events = MirroredQueue()
    app.repo.set(str(root))
    app.reports.set(str(args.run_dir / 'import_reports'))
    window.mainloop()


if __name__ == '__main__':
    main()
