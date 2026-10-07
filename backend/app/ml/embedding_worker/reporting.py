# ruff: noqa: E501
# Embedded SQL/HTML retains natural line widths. Other lint rules still apply.
"""Small, inspectable local reports. Captions are escaped before rendering HTML."""

import csv
import html
import json
from pathlib import Path


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    temporary.replace(path)


def write_run_report(directory, summary, quality):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "run.json", summary)
    if quality:
        with (directory / "source-quality.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(quality[0]))
            writer.writeheader()
            writer.writerows(quality)
    document = '<!doctype html><meta charset="utf-8"><title>Embedding run</title>'
    document += "<style>body{font:16px system-ui;max-width:1100px;margin:32px}pre{white-space:pre-wrap}td,th{padding:6px;border:1px solid #ddd}table{border-collapse:collapse}</style>"
    document += (
        "<h1>Embedding run</h1><p>Source-level progress. Vectors remain in PostgreSQL.</p><pre>"
    )
    document += (
        html.escape(json.dumps(summary, ensure_ascii=False, indent=2, default=str)) + "</pre>"
    )
    if quality:
        document += "<h2>Source quality</h2><table><tr>"
        document += "".join(f"<th>{html.escape(key)}</th>" for key in quality[0]) + "</tr>"
        for row in quality:
            document += (
                "<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row.values()) + "</tr>"
            )
        document += "</table>"
    (directory / "run.html").write_text(document, encoding="utf-8")
