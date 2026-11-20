"""Private typed tables, portable bundle and self-contained topic review editor."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    atomic_json,
)
from experiments.output_01.portable.brandbridge_output01.val_io import seal


def csv_rows(path, rows):
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with Path(path).open("x", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(
            {
                k: json.dumps(v, ensure_ascii=False)
                if isinstance(v, (dict, list))
                else v
                for k, v in row.items()
            }
            for row in rows
        )


def post_tables(root, topics, keyphrases, creators, vocab, cache):
    topic_schema = pa.schema(
        [
            pa.field(k, pa.string())
            for k in [
                "content_item_id",
                "creator_profile_id",
                "category",
                "topic_id",
                "second_topic_id",
                "reason_if_none",
                "model_version",
                "output01_model_version",
                "provenance",
                "language",
                "input_hash",
                "model_text_hash",
            ]
        ]
        + [
            pa.field("similarity", pa.float32()),
            pa.field("second_similarity", pa.float32()),
        ]
    )
    pq.write_table(
        pa.Table.from_pylist(topics, schema=topic_schema),
        root / "post_topics.parquet",
        compression="zstd",
    )
    key_schema = pa.schema(
        [
            pa.field(k, pa.string())
            for k in [
                "content_item_id",
                "reason_if_empty",
                "encoder_revision",
                "vocabulary_hash",
            ]
        ]
        + [
            pa.field(
                "keyphrases",
                pa.list_(
                    pa.struct(
                        [
                            pa.field("phrase", pa.string()),
                            pa.field("score", pa.float32()),
                        ]
                    )
                ),
            )
        ]
    )
    pq.write_table(
        pa.Table.from_pylist(keyphrases, schema=key_schema),
        root / "post_keyphrases.parquet",
        compression="zstd",
    )
    pq.write_table(
        pa.Table.from_pylist(
            creators,
            schema=pa.schema(
                [
                    pa.field("creator_profile_id", pa.string()),
                    pa.field("scope", pa.string()),
                    pa.field("completed_posts", pa.int64()),
                    pa.field("no_topic_count", pa.int64()),
                    pa.field("no_topic_share", pa.float64()),
                    pa.field(
                        "top_topics",
                        pa.list_(
                            pa.struct(
                                [
                                    pa.field("topic_id", pa.string()),
                                    pa.field("count", pa.int64()),
                                    pa.field("share", pa.float64()),
                                ]
                            )
                        ),
                    ),
                ]
            ),
        ),
        root / "creator_topics.parquet",
        compression="zstd",
    )
    # Pilot encodes only phrases it uses; remaining global vocabulary entries are
    # explicitly null/unencoded, never fake zero vectors.
    import hashlib

    schema = pa.schema(
        [
            pa.field("phrase", pa.string()),
            pa.field("doc_freq", pa.int64()),
            pa.field("encoded", pa.bool_()),
            pa.field("vector", pa.list_(pa.float32(), 384)),
            pa.field("vector_sha256", pa.string()),
        ]
    )
    values = []
    for phrase, count in vocab.items():
        vector = cache.values.get(phrase)
        values.append(
            {
                "phrase": phrase,
                "doc_freq": count,
                "encoded": vector is not None,
                "vector": vector.tolist() if vector is not None else None,
                "vector_sha256": hashlib.sha256(vector.tobytes()).hexdigest()
                if vector is not None
                else None,
            }
        )
    pq.write_table(
        pa.Table.from_pylist(values, schema=schema),
        root / "phrase_vocab.parquet",
        compression="zstd",
    )


def save_bundle(root, catalog, centroids, config, metadata):
    root.mkdir()
    np.save(root / "centroids.npy", centroids, allow_pickle=False)
    atomic_json(root / "catalog.json", catalog)
    atomic_json(
        root / "config.json", {k: v for k, v in config.items() if k != "language_file"}
    )
    repository = Path(__file__).resolve().parents[3]
    files = [
        Path(__file__).parent / "assignment.py",
        Path(__file__).parent / "__init__.py",
    ]
    shared = repository / "experiments/output_01/portable/brandbridge_output01"
    files += [
        shared / name
        for name in [
            "__init__.py",
            "val_io.py",
            "embedding_cache.py",
            "reader.py",
            "schema.py",
        ]
    ]
    with ZipFile(root / "code_bundle.zip", "x", ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(repository))
    seal(root, metadata)


def review_page(root, catalog, representatives):
    esc = lambda value: html.escape(str(value if value is not None else ""))
    categories = sorted({t["category"] for t in catalog})
    page = [
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Output04 topic review — private</title><style>body{font:16px system-ui;max-width:1250px;margin:25px auto;padding:20px;background:#f4f7fa;color:#183047}article{background:white;padding:24px;border:1px solid #dce5eb;border-radius:9px;margin:20px 0}.labels{display:grid;grid-template-columns:1fr 1fr;gap:20px}pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}select,input,button{font:inherit;padding:9px;margin:6px 0}input{width:95%}small{color:#526575}details{padding:12px;border-bottom:1px solid #ddd}@media(max-width:700px){.labels{grid-template-columns:1fr}}</style><h1>Output04 — private topic review</h1><p>Education & finance pilot. No other category was clustered. Automated labels are c-TF-IDF and frozen-e5 MMR suggestions, not approved taxonomy labels. Edits stay in your browser until you export decisions; nothing is written to a database.</p><label>Category <select id="category"><option value="">All</option>"""
    ]
    page.extend("<option>" + esc(c) + "</option>" for c in categories)
    page.append(
        '</select></label><button id="export">Export decisions CSV</button><p id="count"></p>'
    )
    if not catalog:
        page.append(
            "<p>No topics passed the declared quality and grid constraints. All eligible posts remain unassigned; no thresholds were relaxed.</p>"
        )
    for topic in catalog:
        identity = topic["topic_id"]
        page.append(
            '<article data-topic="'
            + esc(identity)
            + '" data-category="'
            + esc(topic["category"])
            + '"><h2>'
            + esc(identity)
            + " · "
            + esc(topic["category"])
            + "</h2><p>Unique fit posts: "
            + str(topic["size"])
            + " · Creators: "
            + str(topic["n_creators"])
            + " · Assigned posts: "
            + str(topic["assigned_posts"])
            + " · Synthetic fit share: "
            + f"{topic['synthetic_share']:.1%}"
            + " · Stability: "
            + esc(topic["stability"])
            + " · Flags: "
            + esc(", ".join(topic["flags"]) or "none")
            + "</p><p>Closest predicted tag: "
            + esc(topic["closest_tag"] or "none")
            + " · Share: "
            + f"{topic['closest_tag_share']:.1%}"
            + " · Novel: "
            + str(topic["novel"])
            + " · Label-set Jaccard: "
            + f"{topic['label_jaccard']:.3f}"
            + '</p><div class="labels">'
        )
        for key, title in [("ctfidf", "c-TF-IDF"), ("keybert", "KeyBERT-style / MMR")]:
            page.append(
                "<div><h3>"
                + title
                + "</h3><strong>"
                + esc(topic["auto_label_" + key])
                + "</strong><ol>"
                + "".join(
                    "<li>"
                    + esc(p["phrase"])
                    + " <small>"
                    + f"{p['score']:.3f}"
                    + "</small></li>"
                    for p in topic["keyphrases_" + key]
                )
                + "</ol></div>"
            )
        page.append(
            '</div><label>Label source <select class="source"><option value="ctfidf">c-TF-IDF</option><option value="keybert">KeyBERT</option><option value="custom">Custom</option></select></label><label>Editable label <input class="label" placeholder="Optional custom label"></label><label>Decision <select class="decision"><option value="keep">Keep</option><option value="merge">Merge into</option><option value="drop">Drop</option></select></label><label>Merge target <select class="merge"><option value="">Select topic</option>'
            + "".join(
                '<option value="'
                + esc(t["topic_id"])
                + '">'
                + esc(t["topic_id"])
                + "</option>"
                for t in catalog
                if t["category_id"] == topic["category_id"]
                and t["topic_id"] != identity
            )
            + "</select></label>"
        )
        for representative in representatives.get(identity, []):
            page.append(
                "<details><summary>Representative · "
                + esc(representative["creator_id"])
                + " · cosine "
                + f"{representative['similarity']:.3f}"
                + "</summary><small>Post "
                + esc(representative["post_id"])
                + " · "
                + esc(representative["provenance"])
                + " · "
                + esc(representative["language"])
                + " · Final assignment: "
                + esc(representative["assigned_topic"] or "none")
                + "</small><pre>"
                + esc(representative["caption"])
                + "</pre><p>Per-post keyphrases: "
                + esc(
                    " · ".join(
                        p["phrase"] + " (" + f"{p['score']:.3f}" + ")"
                        for p in representative["keyphrases"]
                    )
                    or "None above threshold"
                )
                + "</p></details>"
            )
        page.append("</article>")
    page.append(
        """<script>'use strict';const cards=[...document.querySelectorAll('article')];document.getElementById('category').onchange=function(){let n=0;for(const c of cards){c.hidden=!!(this.value&&this.value!==c.dataset.category);if(!c.hidden)n++;}document.getElementById('count').textContent=n+' topics shown';};document.getElementById('category').onchange();document.getElementById('export').onclick=()=>{const quote=v=>'"'+String(v??'').replace(/"/g,'""')+'"';const rows=[['topic_id','decision','label_source','editable_label','merge_into']];for(const c of cards){const decision=c.querySelector('.decision').value,merge=c.querySelector('.merge').value;if(decision==='merge'&&!merge){alert('Choose a merge target for '+c.dataset.topic);return;}rows.push([c.dataset.topic,decision,c.querySelector('.source').value,c.querySelector('.label').value,decision==='merge'?merge:'']);}const file=new Blob(['\\uFEFF'+rows.map(r=>r.map(quote).join(',')).join('\\r\\n')],{type:'text/csv;charset=utf-8'}),a=document.createElement('a');a.href=URL.createObjectURL(file);a.download='topic_review_decisions.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);};</script></html>"""
    )
    root.mkdir()
    (root / "review.html").write_text("".join(page), encoding="utf-8")
