"""Prepare and verify caption-free import artifacts; never touches a database."""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from data import TAXONOMY, definitions, file_hash, map_labels, mapped_rows


def missing(v):
    return v is None or v == "" or v == [] or v == {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--annotations", type=Path, required=True)
    ap.add_argument("--zip", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    staging = args.out / "staging.sqlite"
    if staging.exists():
        raise ValueError("Staging exists; preserve it and use a fresh output directory")
    db = sqlite3.connect(staging)
    db.execute(
        "CREATE TABLE posts (id TEXT PRIMARY KEY, creator TEXT NOT NULL, mapped TEXT NOT NULL, labels TEXT, effective TEXT, partition TEXT)"
    )
    with ZipFile(args.zip) as z:
        sheets, terms = definitions(z)
        total = 0
        selected = 0
        counts = Counter()
        for row in mapped_rows(z):
            total += 1
            if not row["category_v1"]:
                continue
            labels = map_labels(row, terms)
            assert row["category_source"] in [
                "v2_category",
                "relabel_rule",
                "inferred_from_subcategory",
            ]
            counts[row["category_source"]] += 1
            selected += 1
            db.execute(
                "INSERT INTO posts(id,creator,mapped,labels) VALUES (?,?,?,?)",
                (
                    row["post_id"],
                    row["creator_id"],
                    json.dumps(row, ensure_ascii=False),
                    json.dumps(labels, ensure_ascii=False),
                ),
            )
        assert (
            total == 139416
            and selected == 95877
            and counts["inferred_from_subcategory"] == 2672
        ), (total, selected, counts)
    db.commit()
    (args.out / "taxonomy.json").write_text(
        json.dumps(
            {
                "id": TAXONOMY,
                "display_version": "v1.0",
                "source_filename": args.zip.name,
                "source_sha256": file_hash(args.zip),
                "sheets": sheets,
                "terms": terms,
                "document_claims_are_not_verified_provenance": True,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    v1 = args.annotations / "combined/current"
    v1_report = json.loads((v1 / "report.json").read_text())
    assert (
        file_hash(v1 / "annotations.jsonl") == v1_report["files"]["annotations.jsonl"]
    )
    old = {}
    for line in (v1 / "annotations.jsonl").open():
        x = json.loads(line)
        assert x["creator_role"] == "pool"
        old[x["caption_id"]] = x
    source = args.annotations / "inputs/pool_v1"
    sm = json.loads((source / "manifest.json").read_text())
    assert file_hash(source / "records.jsonl") == sm["records_sha256"]
    original = {}
    for line in (source / "records.jsonl").open():
        x = json.loads(line)
        original[x["caption_id"]] = (
            x["creator_id"],
            x["caption_sha256"],
            x["existing_category"],
        )
    current = args.annotations / "v2_fill_missing/current"
    mb = (current / "manifest.json").read_bytes()
    m = json.loads(mb)
    for name, digest in m["files"].items():
        assert file_hash(current / name) == digest, name
    selected_ids = {i for (i,) in db.execute("SELECT id FROM posts")}
    done = set()
    creators = set()
    stats = Counter()
    source_origins = Counter()
    parent = {}
    by_hash = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    for line in (current / "annotations.jsonl").open():
        x = json.loads(line)
        i = x["caption_id"]
        if i not in selected_ids:
            continue
        assert x["creator_role"] == "pool" and i not in done
        done.add(i)
        creators.add(x["creator_id"])
        mapped = json.loads(
            db.execute("SELECT mapped FROM posts WHERE id=?", (i,)).fetchone()[0]
        )
        assert mapped["creator_id"] == x["creator_id"]
        assert original[i][:2] == (x["creator_id"], x["caption_sha256"])
        assert (x["original_features"].get("category") or "") == mapped[
            "v2_category (original)"
        ]
        assert (mapped["category_source"] == "inferred_from_subcategory") == missing(
            x["original_features"].get("category")
        )
        features = dict(x["features"])
        sources = dict(x["field_sources"])
        prior = old.get(i)
        if prior:
            assert (prior["creator_id"], prior["caption_sha256"]) == (
                x["creator_id"],
                x["caption_sha256"],
            )
        if x["annotation_status"] != "complete" and prior:
            for key, value in prior["annotation"].items():
                if key in features and missing(features[key]):
                    features[key] = value
                    sources[key] = "reused_v1_ai"
        finalized = x["annotation_status"] == "complete" or prior is not None
        assert finalized == (mapped["finalized"] == "yes")
        stats["finalized" if finalized else "partial"] += 1
        identity = x["identity_group"]
        find(identity)
        sha = x["caption_sha256"]
        if sha in by_hash:
            union(identity, by_hash[sha])
        else:
            by_hash[sha] = identity
        effective = {
            "caption_sha256": sha,
            "creator_id": x["creator_id"],
            "identity_group": identity,
            "data_provenance": x["data_provenance"],
            "features": features,
            "field_sources": sources,
            "hashtags": x["hashtags"],
            "original_features": x["original_features"],
            "v1_category": original[i][2],
            "v1_ai_annotation": prior["annotation"] if prior else None,
            "ai_annotation_metadata": x.get("ai_annotation_metadata"),
            "finalized": finalized,
            "platform": x["platform"],
        }
        stats[x["platform"]] += 1
        source_origins[x["data_provenance"]] += 1
        db.execute(
            "UPDATE posts SET effective=? WHERE id=?",
            (json.dumps(effective, ensure_ascii=False), i),
        )
    assert done == selected_ids and len(creators) == 1437
    assert stats["finalized"] == 57276 and stats["partial"] == 38601, stats
    from data import group_partition

    partitions = Counter()
    group_keys = {}
    for identity in parent:
        group_keys[identity] = find(identity)
    for i, data in db.execute("SELECT id,effective FROM posts").fetchall():
        x = json.loads(data)
        part = group_partition(group_keys[x["identity_group"]])
        partitions[part] += 1
        x["split_group"] = group_keys[x["identity_group"]]
        db.execute(
            "UPDATE posts SET effective=?,partition=? WHERE id=?",
            (json.dumps(x, ensure_ascii=False), part, i),
        )
    db.commit()
    with gzip.open(args.out / "mapped_selection.jsonl.gz", "wt", encoding="utf-8") as f:
        for (data,) in db.execute("SELECT mapped FROM posts ORDER BY id"):
            f.write(data + "\n")
    assert (current / "manifest.json").read_bytes() == mb
    proof = {
        "selected_posts": len(done),
        "creators": len(creators),
        "category_sources": dict(counts),
        "annotation_status": dict(stats),
        "data_provenance": dict(source_origins),
        "partitions": dict(partitions),
        "identity_groups": len(parent),
        "connected_split_groups": len(set(group_keys.values())),
        "split_note": "Explored-pool development split, creator/user and exact-caption components grouped. No protected or untouched final test data.",
        "source_sha256": {
            "taxonomy_zip": file_hash(args.zip),
            "v2_annotations": m["files"]["annotations.jsonl"],
            "v1_original_records": sm["records_sha256"],
            "v1_annotations": v1_report["files"]["annotations.jsonl"],
        },
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()
        ),
        "no_semantic_reannotation": True,
    }
    (args.out / "preparation_report.json").write_text(
        json.dumps(proof, indent=2) + "\n"
    )
    db.close()
    print(json.dumps(proof), flush=True)


if __name__ == "__main__":
    main()
