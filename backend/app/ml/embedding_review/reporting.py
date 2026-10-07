# ruff: noqa: E501
# Embedded SQL/HTML retains natural line widths. Other lint rules still apply.
"""Offline HTML review with downloadable judgments plus machine-readable exports."""

import csv
import html
import json
from pathlib import Path

from app.ml.embedding_worker.reporting import write_json


def export_review(directory, results):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "results.json", results)
    rows = []
    document = """<!doctype html><meta charset="utf-8"><title>Embedding retrieval review</title>
<style>body{font:16px system-ui;margin:32px;max-width:1100px}article{border:1px solid #aaa;padding:16px;margin:16px 0}pre{white-space:pre-wrap}label{display:block;margin:12px 0}select,input,button{font:inherit;padding:8px}</style>
<h1>Embedding retrieval review</h1><p>Scores are comparable within each configuration only. Label evidence relevance; this is not an overall creator suitability score. “Unsure” is unjudged.</p>
<label>Reviewer name <input id="reviewer" required maxlength="160"></label><button onclick="downloadLabels()">Download judgments JSON</button>"""
    labels = []
    for panel in results:
        document += "<h2>" + html.escape(panel["configuration"]["model_id"]) + "</h2>"
        document += (
            "<p>"
            + html.escape(
                f"Configuration {panel['configuration_id']} · {panel['configuration']['dimensions']} dimensions · {panel['current_embedded_sources']} current sources embedded of {panel['current_nonempty_sources']} nonempty sources"
            )
            + "</p>"
        )
        document += "<pre>" + html.escape(panel["exact_query"]) + "</pre>"
        if panel["package_warning"]:
            document += "<p>Warning: inference package versions differ from the generation run.</p>"
        for hit in panel["hits"]:
            escaped_id = html.escape(hit["result_id"])
            title = f"#{hit['rank']} {hit['display_name'] or hit['creator_id']} · {' / '.join(hit['handles'])} · cosine {hit['cosine_similarity']:.4f}"
            document += "<article><h3>" + html.escape(title) + "</h3><p>"
            document += (
                html.escape(
                    f"{hit['source_key']} · {hit['provenance']} · chunk {hit['chunk_index']}"
                )
                + "</p><pre>"
            )
            document += html.escape(hit["chunk_text"]) + "</pre>"
            document += f'<label>Relevance <select id="{escaped_id}"><option value="unsure">Unsure / unjudged</option><option value="relevant">Relevant</option><option value="irrelevant">Irrelevant</option></select></label></article>'
            labels.append(
                dict(
                    result_id=hit["result_id"],
                    query_id=panel["query_id"],
                    configuration_id=panel["configuration_id"],
                    source_key=hit["source_key"],
                    source_hash=hit["source_hash"],
                )
            )
            rows.append(
                dict(
                    configuration_id=panel["configuration_id"],
                    query=panel["query"],
                    rank=hit["rank"],
                    creator_id=hit["creator_id"],
                    source_key=hit["source_key"],
                    source_hash=hit["source_hash"],
                    provenance=hit["provenance"],
                    cosine_similarity=hit["cosine_similarity"],
                    chunk_text=hit["chunk_text"],
                )
            )
    # Escape '<' so even malicious captions/metadata cannot close a script element.
    payload = json.dumps(labels, ensure_ascii=False).replace("<", "\\u003c")
    document += (
        "<script>const records="
        + payload
        + """;
function downloadLabels(){const reviewer=document.getElementById('reviewer').value.trim();
if(!reviewer){alert('Enter a reviewer name.');return;}
const judgments=records.map(r=>({...r,label:document.getElementById(r.result_id).value,reviewer}));
const data={reviewed_at:new Date().toISOString(),judgments};
const blob=new Blob([JSON.stringify(data,null,2)],{type:'application/json'});
const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='judgments.json';a.click();URL.revokeObjectURL(url);}</script>"""
    )
    (directory / "review.html").write_text(document, encoding="utf-8")
    write_json(
        directory / "judgments-template.json",
        dict(judgments=[dict(**row, label="unsure", reviewer="") for row in labels]),
    )
    with (directory / "results.csv").open("w", newline="", encoding="utf-8") as file:
        names = (
            list(rows[0])
            if rows
            else [
                "configuration_id",
                "query",
                "rank",
                "creator_id",
                "source_key",
                "source_hash",
                "provenance",
                "cosine_similarity",
                "chunk_text",
            ]
        )
        writer = csv.DictWriter(file, fieldnames=names)
        writer.writeheader()
        # Spreadsheet apps may execute a caption beginning with a formula marker.
        # JSON/HTML retain the exact source; CSV cells are safe for spreadsheet review.
        writer.writerows(
            {
                key: (
                    "'" + value
                    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                    else value
                )
                for key, value in row.items()
            }
            for row in rows
        )
