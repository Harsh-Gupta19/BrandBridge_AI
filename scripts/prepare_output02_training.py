"""Prepare private Output02 inputs from an allowed local snapshot and manual labels.

Only missing file-cache vectors are read from the guarded Phase3 database, in a
READ ONLY transaction. No encoder or training database is used.
"""

from __future__ import annotations

import argparse
import copy
import csv
import gzip
import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import sqlalchemy as sa
import yaml
from app.core.output01_inputs import source_input_hash

from experiments.output_01.portable.brandbridge_output01.embedding_cache import (
    atomic_json,
    atomic_npy,
    validate_vectors,
)
from experiments.output_01.portable.brandbridge_output01.embeddings import identity_for
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_02.brandbridge_output02.cache import Cache
from experiments.output_02.brandbridge_output02.config import load_config
from experiments.output_02.brandbridge_output02.data import assemble, hand_labels
from experiments.output_02.brandbridge_output02.features import prepare_record
from experiments.output_02.brandbridge_output02.label_import import import_labels
from experiments.output_02.brandbridge_output02.workflow import unique
from experiments.output_03.brandbridge_output03.data import SelectedCells
from tools.commercial_intent_labelling.selection import classify
from tools.commercial_intent_labelling.workbook import MetadataWorkbook, parse
from tools.output01_viewer.repository import ReadRepository


def weak_metadata(path, safe):
    book = MetadataWorkbook(path)
    headers = book.headers()
    names = {
        "post_id",
        "creator_id",
        "commercial_intent_weak",
        "commercial_intent_status",
    }
    if names - set(headers.values()):
        raise ValueError("Required explicit weak-label columns are absent")
    id_column = next(k for k, v in headers.items() if v == "post_id")
    first = SelectedCells({id_column}, None)
    sheet = book.sheets()["Post Rows (mapped)"]
    with book.open(sheet) as stream:
        parse(stream, first)
    numbers = set()
    for number, row in zip(first.row_numbers, book.resolve(first.rows), strict=True):
        if row.get(id_column) in safe:
            numbers.add(number)
    selected = SelectedCells({k for k, v in headers.items() if v in names}, numbers)
    with book.open(sheet) as stream:
        parse(stream, selected)
    result = {}
    for raw in book.resolve(selected.rows):
        row = {headers[k]: v for k, v in raw.items()}
        identity = row["post_id"]
        if (
            identity not in safe
            or row.get("creator_id") != safe[identity]["creator_id"]
        ):
            raise ValueError("Weak label identity join conflict")
        result[identity] = row
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in [
        "snapshot",
        "sheet",
        "labels",
        "workbook",
        "membership",
        "components",
        "policy",
        "config",
        "output",
    ]:
        p.add_argument("--" + key, required=True, type=Path)
    p.add_argument("--cache-root", required=True, type=Path)
    p.add_argument("--weak-metadata", type=Path)
    args = p.parse_args()
    os.umask(0o077)
    config = load_config(args.config)
    root = unique(args.output, "prepared")
    audit = import_labels(args.sheet, args.labels, root / "hand_labels.csv")
    shutil.copyfile(args.labels, root / "original_labels.csv")
    asset = json.loads(Path(config["inputs"]["preprocessing_asset"]).read_text())
    policy = json.loads(args.policy.read_text())
    if policy["identity"]["membership_sha256"] != digest(args.membership) or policy[
        "identity"
    ]["components_sha256"] != digest(args.components):
        raise ValueError("Frozen split metadata differs from Phase3 policy")
    with args.membership.open() as stream:
        members = {r["post_id"]: r for r in csv.DictReader(stream)}
    with args.components.open() as stream:
        assignments = list(csv.DictReader(stream))
    creators = {r["creator_id"]: r for r in assignments}
    manifest = json.loads((args.snapshot / "snapshot_manifest.json").read_text())
    for name in ["source_rows.jsonl.gz", "source_audit.json"]:
        if digest(args.snapshot / name) != manifest["files"][name]:
            raise ValueError("Local snapshot checksum mismatch")
    source_audit = json.loads((args.snapshot / "source_audit.json").read_text())
    if source_audit["test_accessed"] or source_audit["external_unseen_accessed"]:
        raise ValueError("Snapshot is not an allowed non-Test source")
    sources = {}
    with gzip.open(args.snapshot / "source_rows.jsonl.gz", "rt") as stream:
        for line in stream:
            row = json.loads(line)
            sources[row["post_id"]] = row
    metadata = [
        {
            "post_id": r["post_id"],
            "creator_id": r["creator_id"],
            "platform": r["platform"],
            "role": "pool",
            "record_role": None,
        }
        for r in sources.values()
    ]
    safe, excluded = classify(metadata, members, assignments, policy)
    with args.sheet.open(newline="") as stream:
        sheet = {r["post_id"]: r for r in csv.DictReader(stream)}
    if set(sheet) - set(safe):
        raise ValueError("Manual sheet includes missing or excluded source posts")
    print(
        json.dumps(
            {
                "stage": "safe_snapshot_verified",
                "manual_rows": len(sheet),
                "safe_posts": len(safe),
            }
        ),
        flush=True,
    )
    if args.weak_metadata:
        saved = json.loads(args.weak_metadata.read_text())
        if saved["policy_sha256"] != digest(args.policy) or saved[
            "sheet_sha256"
        ] != digest(args.workbook / "xl/worksheets/sheet4.xml"):
            raise ValueError("Weak metadata source identity mismatch")
        weak = saved["rows"]
    else:
        weak = weak_metadata(args.workbook, safe)
    atomic_json(
        root / "weak_metadata.json",
        {
            "policy_sha256": digest(args.policy),
            "sheet_sha256": digest(args.workbook / "xl/worksheets/sheet4.xml"),
            "rows": weak,
        },
    )
    audit["manual_stored_hashtags_differ_from_dev"] = 0
    selected_ids = set(sheet) | {
        i
        for i, r in weak.items()
        if r.get("commercial_intent_status") == "weak_label"
        and safe[i]["split"] == "train"
    }
    rows = []
    derived_members = {}
    for identity in sorted(selected_ids):
        src = sources[identity]
        creator = creators[src["creator_id"]]
        m = members.get(identity, creator)
        row = {
            "post_id": identity,
            "creator_id": src["creator_id"],
            "identity_component_id": m["identity_component_id"],
            "split": m["split"],
            "raw_caption": src["caption"],
            "hashtags": src["hashtags"],
            "language_group": src["language"],
            "reason": "",
            "data_provenance": src["provenance"],
        }
        if identity in sheet:
            original = sheet[identity]
            sheet_pre = prepare_record(
                {
                    "raw_caption": original["caption"],
                    "hashtags": original["hashtags"].split(),
                },
                asset,
            )
            if (original["creator_id"], original["split"]) != (
                row["creator_id"],
                "val" if row["split"] == "validation" else "train",
            ) or original["caption"] != row["raw_caption"]:
                raise ValueError(
                    "Manual caption/source revision mismatch; explicit reconciliation required"
                )
            audit["manual_stored_hashtags_differ_from_dev"] += (
                sheet_pre["model_text"] != prepare_record(row, asset)["model_text"]
            )
            # The hand labels refer to the exact labelling-sheet inputs. Do not
            # silently replace its stored hashtags with the dev-copy variant.
            row["hashtags"] = original["hashtags"].split()
            row["relabel_group"] = original["relabel_group"]
        else:
            row["relabel_group"] = None
        derived_members[identity] = {
            k: row[k]
            for k in ("post_id", "creator_id", "identity_component_id", "split")
        }
        rows.append(row)
    labels, conflicts, _ = hand_labels(
        root / "hand_labels.csv", derived_members, {"train", "validation"}
    )
    prepared, routing = assemble(
        rows,
        derived_members,
        labels,
        conflicts,
        {i: r for i, r in weak.items() if i in selected_ids},
        asset,
        config,
    )
    needed = [
        r
        for r in prepared
        if r["_train"] or (r["_eval"] and r["_rule"].class_id is None)
    ]
    cache = Cache({s: args.cache_root / s for s in ["train", "validation"]}, config)
    missing = []
    for row in needed:
        try:
            cache.lookup(row)
        except ValueError:
            missing.append(row)
    print(
        json.dumps(
            {
                "stage": "routing_complete",
                "needed_vectors": len(needed),
                "read_only_db_vector_requests": len(missing),
                "routing": routing,
            }
        ),
        flush=True,
    )
    repository = ReadRepository(os.environ["OUTPUT01_DEV_DATABASE_URL"], args.policy)
    repository.validate(manifest["model_version"])
    vectors = {}
    db_audit = {"opened": False}
    tables = [
        "creator_content_items",
        "content_item_predictions",
        "research.content_item_embeddings",
        "content_item_human_labels",
        "research.content_item_review_queue",
    ]
    try:
        with repository.read() as c:
            before = {t: c.scalar(sa.text("SELECT count(*) FROM " + t)) for t in tables}
            for start in range(0, len(missing), 250):
                chunk = {r["post_id"]: r for r in missing[start : start + 250]}
                # Vectors live in the local research schema; encoder provenance is on the model registry.
                query = sa.text("""SELECT i.id::text,i.caption,i.metrics_json,encode(e.input_sha256,'hex') AS input_hash,
                    e.embedding::text,m.encoder_id,m.encoder_revision
                    FROM creator_content_items i
                    JOIN research.content_item_embeddings e ON e.content_item_id=i.id
                    JOIN content_model_versions m ON m.id=e.model_version_id
                    WHERE i.id=ANY(CAST(:ids AS uuid[])) AND m.encoder_revision=:revision""")
                for item in c.execute(
                    query,
                    {"ids": list(chunk), "revision": config["embedding"]["revision"]},
                ).mappings():
                    if item["input_hash"] != source_input_hash(
                        item["caption"], item["metrics_json"]
                    ):
                        continue
                    row = chunk[item["id"]]
                    pre = prepare_record(
                        {
                            "caption": item["caption"],
                            "hashtags": item["metrics_json"].get("hashtags"),
                        },
                        asset,
                    )
                    if pre["model_text"] != row["_pre"]["model_text"]:
                        raise ValueError(
                            "Current DB vector text differs from labelled snapshot"
                        )
                    if item["encoder_id"] != config["embedding"]["model_id"]:
                        raise ValueError("DB embedding contract mismatch")
                    vector = np.asarray(json.loads(item["embedding"]), dtype=np.float32)
                    validate_vectors(vector[None, :], 1)
                    if item["id"] in vectors and not np.array_equal(
                        vectors[item["id"]], vector
                    ):
                        raise ValueError("Conflicting current DB vectors")
                    vectors[item["id"]] = vector
            after = {t: c.scalar(sa.text("SELECT count(*) FROM " + t)) for t in tables}
            assert before == after
            db_audit = {
                "opened": True,
                "read_only": c.scalar(sa.text("SHOW transaction_read_only")),
                "before": before,
                "after": after,
                "vectors_reused": len(vectors),
                "writes": 0,
            }
    finally:
        repository.engine.dispose()
    if {r["post_id"] for r in missing} - set(vectors):
        raise ValueError("Current DB vectors missing; no encoding fallback")
    cache_paths = {
        s: [str((args.cache_root / s).resolve())] for s in ["train", "validation"]
    }
    template = json.loads((args.cache_root / "train" / "job.json").read_text())
    for split, paths in cache_paths.items():
        subset = [r for r in missing if r["split"] == split]
        if not subset:
            continue
        destination = root / "reused_vectors" / split
        destination.mkdir(parents=True)
        index = [
            {
                "post_id": r["post_id"],
                "input_hash": hashlib.sha256(
                    r["_pre"]["model_text"].encode()
                ).hexdigest(),
                "split": split,
                "embedding_index": j,
                "status": "encoded_input",
                "preprocessing_version": "output01_preprocess_v1",
            }
            for j, r in enumerate(subset)
        ]
        job = identity_for(
            index, index, template["settings"], template["encoder"], split
        )
        job["reuse_provenance"] = "current-revision local Phase3 DB; zero new encodings"
        atomic_npy(
            destination / "embeddings.npy",
            np.stack([vectors[r["post_id"]] for r in subset]),
        )
        atomic_json(destination / "job.json", job)
        (destination / "index.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in index)
        )
        files = {
            f.name: {"bytes": f.stat().st_size, "sha256": digest(f)}
            for f in destination.iterdir()
        }
        atomic_json(
            destination / "complete.json",
            {"state": "complete", "rows": len(subset), "identity": job, "files": files},
        )
        paths.append(str(destination.resolve()))
    package = root / "training_package"
    package.mkdir()
    for split in ["train", "validation"]:
        pq.write_table(
            pa.Table.from_pylist([r for r in rows if r["split"] == split]),
            package / (split + ".parquet"),
        )
    atomic_json(
        package / "manifest.json",
        {
            "files": {
                f.name: {"bytes": f.stat().st_size, "sha256": digest(f)}
                for f in package.iterdir()
            }
        },
    )
    with (root / "membership.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=["post_id", "creator_id", "identity_component_id", "split"],
        )
        writer.writeheader()
        writer.writerows(derived_members.values())
    aux = [
        {
            k: v
            for k, v in row.items()
            if k in ["post_id", "commercial_intent_status", "commercial_intent_weak"]
        }
        for i, row in weak.items()
        if i in selected_ids
    ]
    pq.write_table(pa.Table.from_pylist(aux), root / "weak_labels.parquet")
    config = copy.deepcopy(config)
    config["inputs"].update(
        training_package=str(package.resolve()),
        membership_csv=str((root / "membership.csv").resolve()),
        frozen_membership_sha256=digest(args.membership),
        hand_labels_csv=str((root / "hand_labels.csv").resolve()),
        weak_labels_file=str((root / "weak_labels.parquet").resolve()),
        preprocessing_asset=str(
            Path(config["inputs"]["preprocessing_asset"]).resolve()
        ),
        train_cache=cache_paths["train"],
        validation_cache=cache_paths["validation"],
    )
    config["outputs"]["root"] = str((args.output.parent / "runs").resolve())
    (root / "config.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    audit.update(
        routing=routing,
        db=db_audit,
        excluded_metadata_reasons=dict(
            Counter(reason for reasons in excluded.values() for reason in reasons)
        ),
        source_hashes={
            str(path): digest(path)
            for path in [
                args.labels,
                args.sheet,
                args.membership,
                args.components,
                args.policy,
            ]
        },
        weak_status_counts=dict(
            Counter(r.get("commercial_intent_status") for r in weak.values())
        ),
        new_encodings=0,
        test_accessed=False,
        external_unseen_accessed=False,
        source_snapshot_manifest_sha256=digest(
            args.snapshot / "snapshot_manifest.json"
        ),
        source_snapshot_audit_sha256=digest(args.snapshot / "source_audit.json"),
        embedding_settings_evidence="Original verified file-cache job and Phase3 pipeline contract; DB rows store encoder identity/revision, not pooling or max length",
    )
    atomic_json(root / "preparation_audit.json", audit)
    print(
        json.dumps(
            {
                "prepared": str(root.resolve()),
                "new_encodings": 0,
                "test_accessed": False,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
