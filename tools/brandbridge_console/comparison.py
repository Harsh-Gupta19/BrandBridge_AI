"""Inspectable comparison of saved run settings and existing result panels."""
import html
import json
from pathlib import Path
from uuid import uuid4

from .history import discover_outputs


def panels(record):
    for path in discover_outputs(record):
        if path.name == 'results.json':
            value = json.loads(path.read_text(encoding='utf-8'))
            return value if isinstance(value, list) else []
    return []


def compare(left, right, output_root):
    output = Path(output_root) / ('comparison-' + uuid4().hex[:8] + '.html')
    output.parent.mkdir(parents=True, exist_ok=True)
    escaped = lambda value: html.escape(str(value))
    body = ['<!doctype html><meta charset="utf-8"><title>BrandBridge run comparison</title>',
            '<style>body{font:15px system-ui;margin:24px}main{display:grid;grid-template-columns:1fr 1fr;gap:20px}pre{white-space:pre-wrap;overflow-wrap:anywhere}article{border:1px solid #ddd;padding:12px;margin:10px 0}</style>',
            '<h1>Compare saved runs</h1><p>Check query, retrieval unit and evidence coverage before interpreting differences. '
            'Cosine scores from different encoders are not directly comparable. Commit and dirty-state flags do not preserve uncommitted code.</p>',
            '<main>']
    for record in (left, right):
        body.append('<section><h2>' + escaped(record['name']) + '</h2><pre>' + escaped(json.dumps(
            {k: record.get(k) for k in ('id', 'status', 'parameters', 'git', 'started_at', 'exit_code')},
            indent=2, ensure_ascii=False)) + '</pre>')
        try:
            for panel in panels(record):
                body.append('<h3>' + escaped(panel.get('configuration', {}).get('model_id', panel.get('configuration_id'))) + '</h3>')
                body.append('<pre>' + escaped(json.dumps({k: panel.get(k) for k in (
                    'query', 'exact_query', 'current_embedded_sources', 'current_nonempty_sources')}, indent=2)) + '</pre>')
                for hit in panel.get('hits', []):
                    body.append('<article><strong>' + escaped(f"#{hit.get('rank')} {hit.get('display_name') or hit.get('creator_id')} · cosine {hit.get('cosine_similarity')}") + '</strong><pre>' + escaped(hit.get('chunk_text', '')) + '</pre></article>')
        except (ValueError, OSError):
            body.append('<p>Saved results could not be read. Open the original run log/report.</p>')
        for path in discover_outputs(record):
            if path.suffix == '.html':
                body.append('<p><a href="' + html.escape(path.as_uri(), quote=True) + '">Open original report</a></p>')
        body.append('</section>')
    body.append('</main>')
    output.write_text(''.join(body), encoding='utf-8')
    return output
