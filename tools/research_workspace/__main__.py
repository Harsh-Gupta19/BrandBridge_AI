"""Launch the workspace window or run the same reviewed operations from JSON."""
from __future__ import annotations

import argparse
import json

from .common import plain, write_json
from .connections import Connections
from .operations import OPERATIONS, execute


def main() -> None:
    """Keep CLI errors secret-safe and leave schema setup an explicit operation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', choices=['gui', *OPERATIONS], default='gui')
    parser.add_argument('--connections')
    parser.add_argument('--advanced',action='store_true',help='Open legacy technical JSON operations')
    parser.add_argument('--initial', choices=list(OPERATIONS), default='collections')
    parser.add_argument('--request', help='JSON object matching the documented operation')
    parser.add_argument('--output', help='Save operation result as JSON')
    parser.add_argument('--output-root', help='Console artifact directory')
    args = parser.parse_args()
    if args.action == 'gui':
        from .ui import launch
        launch(args.connections, args.output_root, args.initial,args.advanced)
        return
    try:
        values = json.loads(open(args.request, encoding='utf-8').read()) if args.request else {}
        result = execute(args.action, values, Connections(args.connections))
        if args.output:
            write_json(args.output, result)
        print(json.dumps(plain(result), indent=2, ensure_ascii=False))
    except Exception as exc:
        # DBAPI messages can contain DSNs, SQL values and captions. Details stay local
        # to reproducible requests rather than leaking raw driver exceptions to logs.
        parser.exit(1, f'{type(exc).__name__}: operation failed; verify role configuration and request.\n')


if __name__ == '__main__':
    main()
