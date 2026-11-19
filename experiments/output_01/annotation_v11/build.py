"""Append-only v1.1 Parquet snapshot with verified database completion evidence."""

import gzip
import hashlib
import html
import json
import shutil
import subprocess
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from experiments.output_01.annotation_v11.policy import (
    FIELDS,
    HEADS,
    LIMITATIONS,
    MULTI,
    POLICY,
    construct,
    taxonomy_maps,
)
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import (
    csv_file,
    seal,
    verified,
)

ROOT = Path(__file__).resolve().parents[3]
EXPORT = ROOT / ".local/output_01/step3/export_20261118T133211499071Z"
FROZEN = ROOT / ".local/output_01/step2/snapshot_20261118T131611050618Z"
PARTS = [
    ("training_upload/train.parquet", "train_validation/train.parquet"),
    ("training_upload/validation.parquet", "train_validation/validation.parquet"),
    (
        "protected_internal_test/internal_test.parquet",
        "protected_internal_test/internal_test.parquet",
    ),
    ("local_quarantine/quarantine.parquet", "local_quarantine/quarantine.parquet"),
]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def schema_v11(source):
    extra = [
        pa.field(x, pa.string())
        for x in (
            "annotation_policy",
            "annotation_version",
            "taxonomy_version",
            "detailed_finalized_evidence",
            "database_annotation_run",
        )
    ]
    extra.append(pa.field("detailed_finalized", pa.bool_()))
    for h in HEADS:
        extra += [
            pa.field("database_source_" + FIELDS[h], source.field(FIELDS[h]).type),
            pa.field(
                h + "_training_cell_weights",
                pa.list_(pa.field("element", pa.float32())),
            ),
            pa.field(
                h + "_target",
                pa.list_(pa.field("element", pa.int8())) if h in MULTI else pa.int32(),
            ),
            pa.field(h + "_review_assumed", pa.bool_()),
        ]
    return pa.schema(
        list(source) + extra,
        metadata={
            b"format_version": b"output01_annotation_v11",
            b"annotation_policy": POLICY.encode(),
            b"legacy_reader_compatible": b"false; explicit policy/weight-aware reader required",
        },
    )


def build(verification, output_root):
    verification = Path(verification).resolve()
    evidence_manifest = verified(verification)
    evidence = json.loads((verification / "verification.json").read_text())
    if evidence["transaction_read_only"] != "on" or evidence["workbook_column_used"]:
        raise ValueError("database completion verification invalid")
    records = {}
    with gzip.open(verification / "database_completion_records.jsonl.gz", "rt") as f:
        for line in f:
            r = json.loads(line)
            if r["post_id"] in records:
                raise ValueError("duplicate database completion record")
            records[r["post_id"]] = r
    if (
        len(records) != evidence["counts"]["rows"]
        or sum(r["detailed_finalized"] for r in records.values())
        != evidence["counts"]["detailed_finalized"]
    ):
        raise ValueError("database completion verification count mismatch")
    snapshot_manifest = json.loads((FROZEN / "manifest.json").read_text())
    if (
        digest(FROZEN / "manifest.json")
        != "208b44c99e0aeca7df080829fc605ced33e29d809269e87f6af4644e88228996"
    ):
        raise ValueError("frozen snapshot manifest mismatch")
    for asset in ("taxonomy.json", "preprocessing.json"):
        entry = snapshot_manifest[asset]
        expected = entry["sha256"] if isinstance(entry, dict) else entry
        if digest(FROZEN / asset) != expected:
            raise ValueError("frozen asset mismatch: " + asset)
    tax = json.loads((FROZEN / "taxonomy.json").read_text())
    labels, parents = taxonomy_maps(tax)
    output_root = Path(output_root).resolve()
    if not output_root.is_relative_to(ROOT / ".local/output_01/annotation_v11"):
        raise ValueError("explicit private annotation_v11 root required")
    out = output_root / ("snapshot_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    counts = defaultdict(Counter)
    tag_counts = defaultdict(Counter)
    per_label = defaultdict(Counter)
    exclusions = Counter()
    before_after = defaultdict(Counter)
    platform = defaultdict(Counter)
    seen = set()
    split_creators = defaultdict(set)
    split_components = defaultdict(set)
    old_hashes = {}
    file_counts = {}
    input_fingerprints = {}
    label_fingerprints = {}
    membership = []
    dev_coverage = []
    outside = Counter()
    for src_rel, dest_rel in PARTS:
        src = EXPORT / src_rel
        dest = out / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        source_manifest = json.loads((src.parent / "manifest.json").read_text())
        old_hashes[src_rel] = digest(src)
        if old_hashes[src_rel] != source_manifest["files"][src.name]["sha256"]:
            raise ValueError("frozen Parquet source changed")
        src_schema = pq.read_schema(src)
        new_schema = schema_v11(src_schema)
        n = 0
        input_hash = hashlib.sha256()
        target_hash = hashlib.sha256()
        with pq.ParquetWriter(dest, new_schema, compression="zstd") as writer:
            for batch in pq.ParquetFile(src).iter_batches(batch_size=512):
                newrows = []
                for row in batch.to_pylist():
                    ident = row["post_id"]
                    if ident in seen or ident not in records:
                        raise ValueError("source membership differs from database")
                    seen.add(ident)
                    comp = records[ident]
                    if (
                        hashlib.sha256(row["model_text"].encode()).hexdigest()
                        != row["input_hash"]
                    ):
                        raise ValueError("model input hash mismatch")
                    new = construct(row, comp, labels, parents)
                    if bool(row["finalized"]) != new["detailed_finalized"]:
                        raise ValueError(
                            "frozen effective-finalized differs from verified database marker"
                        )
                    split = row["split"]
                    excluded = bool(row["gate_unclear"] or row["reason"])
                    exclusions[
                        (
                            split,
                            row["reason"]
                            or ("gate_unclear" if row["gate_unclear"] else "usable"),
                        )
                    ] += 1
                    platform[(row["platform"], "all")]["rows"] += 1
                    platform[(row["platform"], "detailed_finalized")]["rows"] += new[
                        "detailed_finalized"
                    ]
                    split_creators[split].add(row["creator_id"])
                    split_components[split].add(row["identity_component_id"])
                    input_line = (
                        json.dumps(
                            [
                                ident,
                                row["creator_id"],
                                row["identity_component_id"],
                                split,
                                row["input_hash"],
                                row["source_record_hash"],
                            ],
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                    input_hash.update(input_line.encode())
                    target_hash.update(
                        json.dumps(
                            {
                                k: v
                                for k, v in new.items()
                                if k.endswith(
                                    (
                                        "_target",
                                        "_element_mask",
                                        "_training_cell_weights",
                                    )
                                )
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                        + b"\n"
                    )
                    for h in HEADS:
                        c = counts[(split, h)]
                        c["rows"] += 1
                        c["population_rows"] += (
                            bool(row["category_v1"])
                            if h == "category"
                            else new["detailed_finalized"]
                        )
                        mask = new[h + "_element_mask"]
                        eligible = any(mask)
                        c["eligible_rows"] += eligible
                        c["excluded_rows"] += excluded
                        c["unknown_rows"] += not new[h + "_known"]
                        c["masked_cells"] += len(mask) - sum(mask)
                        before_after[(split, h)]["old_eligible_rows"] += bool(
                            row[h + "_train_eligible"] or row[h + "_eval_eligible"]
                        )
                        before_after[(split, h)]["new_eligible_rows"] += eligible
                        before_after[(split, h)]["removed_rows"] += (
                            bool(
                                row[h + "_train_eligible"] or row[h + "_eval_eligible"]
                            )
                            and not eligible
                        )
                        before_after[(split, h)]["added_rows"] += eligible and not (
                            row[h + "_train_eligible"] or row[h + "_eval_eligible"]
                        )
                        if h in MULTI:
                            y = new[h + "_target"]
                            c["positive_cells"] += sum(
                                v for v, m in zip(y, mask, strict=True) if m
                            )
                            c["negative_cells"] += sum(
                                1 - v for v, m in zip(y, mask, strict=True) if m
                            )
                            c["known_empty_rows"] += eligible and not any(y)
                            for i, label in enumerate(labels[h]):
                                if mask[i]:
                                    key = (split, h, label)
                                    per_label[key]["positives"] += y[i]
                                    per_label[key]["negatives"] += 1 - y[i]
                                    if h == "subject_tags":
                                        scope = (
                                            "cross_cutting"
                                            if parents[h][label] is None
                                            else "home"
                                        )
                                        tag_counts[(split, scope)][
                                            "positive_cells"
                                        ] += y[i]
                                        tag_counts[(split, scope)][
                                            "negative_cells"
                                        ] += 1 - y[i]
                                        tag_counts[(split, scope)][
                                            "training_weight_sum"
                                        ] += new[h + "_training_cell_weights"][i]
                        else:
                            c["positive_cells"] += eligible
                            # CE is categorical, not one-vs-rest negative supervision.
                            c["negative_cells"] += 0
                            if eligible:
                                per_label[(split, h, row[FIELDS[h]])]["positives"] += 1
                        if (
                            h != "category"
                            and not new["detailed_finalized"]
                            and row[FIELDS[h]]
                        ):
                            outside[(split, h)] += 1
                    if src_rel.startswith("training_upload/"):
                        membership.append(
                            {
                                k: row[k]
                                for k in (
                                    "post_id",
                                    "creator_id",
                                    "identity_component_id",
                                    "split",
                                    "input_hash",
                                )
                            }
                        )
                        dev_coverage.append(
                            {
                                "post_id": ident,
                                "split": split,
                                "detailed_finalized": new["detailed_finalized"],
                                **{
                                    h + "_eligible": any(new[h + "_element_mask"])
                                    for h in HEADS
                                },
                            }
                        )
                    newrows.append(new)
                    n += 1
                table = pa.Table.from_pylist(newrows, schema=new_schema)
                writer.write_table(table)
        file_counts[dest_rel] = n
        input_fingerprints[dest_rel] = input_hash.hexdigest()
        label_fingerprints[dest_rel] = target_hash.hexdigest()
        # Readback validates actual persisted types, lists, masks, weights and row count.
        check = pq.ParquetFile(dest)
        if check.metadata.num_rows != n or not check.schema_arrow.equals(
            new_schema, check_metadata=True
        ):
            raise ValueError("Parquet roundtrip row/schema mismatch")
        checked = hashlib.sha256()
        cols = [
            k
            for k in new_schema.names
            if k.endswith(("_target", "_element_mask", "_training_cell_weights"))
        ]
        for batch in check.iter_batches(columns=cols, batch_size=512):
            for r in batch.to_pylist():
                for h in HEADS:
                    r[h + "_training_cell_weights"] = [
                        round(w, 1) for w in r[h + "_training_cell_weights"]
                    ]
                checked.update(
                    json.dumps(r, sort_keys=True, separators=(",", ":")).encode()
                    + b"\n"
                )
        if checked.hexdigest() != target_hash.hexdigest():
            raise ValueError("target/mask/weight roundtrip mismatch")
    if seen != set(records):
        raise ValueError("database/snapshot post universe mismatch")
    for a, b in [("train", "validation"), ("train", "test"), ("validation", "test")]:
        if (
            split_creators[a] & split_creators[b]
            or split_components[a] & split_components[b]
        ):
            raise ValueError("creator/component leakage")
    for rel, sha in old_hashes.items():
        if digest(EXPORT / rel) != sha:
            raise ValueError("source changed during snapshot build")
    table = []
    fields = [
        "split",
        "head",
        "rows",
        "population_rows",
        "eligible_rows",
        "excluded_rows",
        "unknown_rows",
        "positive_cells",
        "negative_cells",
        "masked_cells",
        "known_empty_rows",
    ]
    for (split, h), c in sorted(counts.items()):
        table.append({"split": split, "head": h, **{f: c[f] for f in fields[2:]}})
    csv_file(out / "per_head_counts.csv", table, fields)
    csv_file(
        out / "before_after_eligibility.csv",
        [{"split": sp, "head": h, **c} for (sp, h), c in sorted(before_after.items())],
        [
            "split",
            "head",
            "old_eligible_rows",
            "new_eligible_rows",
            "removed_rows",
            "added_rows",
        ],
    )
    csv_file(
        out / "tag_scope_counts.csv",
        [
            {"split": sp, "scope": scope, **c}
            for (sp, scope), c in sorted(tag_counts.items())
        ],
        ["split", "scope", "positive_cells", "negative_cells", "training_weight_sum"],
    )
    csv_file(
        out / "per_label_counts.csv",
        [
            {
                "split": sp,
                "head": h,
                "label_id": lab,
                "positives": c["positives"],
                "negatives": c["negatives"],
            }
            for (sp, h, lab), c in sorted(per_label.items())
        ],
        ["split", "head", "label_id", "positives", "negatives"],
    )
    csv_file(
        out / "outside_detailed_filled_dropped.csv",
        [
            {"split": sp, "head": h, "filled_rows_dropped": n}
            for (sp, h), n in sorted(outside.items())
        ],
        ["split", "head", "filled_rows_dropped"],
    )
    csv_file(
        out / "exclusions.csv",
        [
            {"split": sp, "reason": r, "rows": n}
            for (sp, r), n in sorted(exclusions.items())
        ],
        ["split", "reason", "rows"],
    )
    csv_file(
        out / "train_validation/membership.csv",
        membership,
        ["post_id", "creator_id", "identity_component_id", "split", "input_hash"],
    )
    csv_file(
        out / "development_coverage.csv",
        dev_coverage,
        ["post_id", "split", "detailed_finalized"] + [h + "_eligible" for h in HEADS],
    )
    for folder in ("train_validation", "protected_internal_test", "local_quarantine"):
        dest = out / folder
        shutil.copyfile(FROZEN / "taxonomy.json", dest / "taxonomy.json")
        shutil.copyfile(FROZEN / "preprocessing.json", dest / "preprocessing.json")
        write_json(
            dest / "annotation_contract.json",
            {
                "annotation_policy": POLICY,
                "taxonomy_version": "v1.0",
                "label_order": labels,
                "limitations": LIMITATIONS,
                "database_flag_definition": evidence["flag_definition"],
                "empty_multilabel_inside_finalized": "known negatives",
                "single_empty": "unknown",
                "cross_cutting_negative_weight": 0.3,
                "evaluation_weights": False,
                "reduction": "sum(observed weight * loss) / sum(observed weight)",
                "legacy_reader_compatible": False,
                "required_reader": "explicit v1.1 policy and weight-aware reader; no old notebook launch",
                "reference": "proxy reference: rule-derived from human annotations; negatives = absence within detailed-finalized",
            },
        )
    # A tiny allowlisted source copy, without credentials or application code.
    code = out / "train_validation/policy_code"
    code.mkdir()
    for name in ("__init__.py", "policy.py", "loss.py", "reader.py"):
        shutil.copyfile(Path(__file__).parent / name, code / name)
    write_json(
        out / "train_validation/cache_alignment.json",
        {
            "input_fingerprints": {
                k: v
                for k, v in input_fingerprints.items()
                if k.startswith("train_validation/")
            },
            "label_hashes": {
                k: v
                for k, v in label_fingerprints.items()
                if k.startswith("train_validation/")
            },
            "note": "Reuse vectors only after exact post-ID/order/input/model/preprocessing alignment; reference NEW labels/masks, never old label-bound completion identity.",
        },
    )
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    summary = {
        "annotation_policy": POLICY,
        "taxonomy_version": "v1.0",
        "annotation_version": "v1.1",
        "database_verification_manifest_sha256": digest(verification / "manifest.json"),
        "database_completion": evidence["counts"],
        "database_flag_definition": evidence["flag_definition"],
        "frozen_source_files": old_hashes,
        "file_rows": file_counts,
        "input_identity_hashes": input_fingerprints,
        "label_mask_weight_hashes": label_fingerprints,
        "head_counts": table,
        "eligibility": [
            {"split": sp, "head": h, **c} for (sp, h), c in sorted(before_after.items())
        ],
        "limitations": LIMITATIONS,
        "git_revision": revision,
        "git_dirty": dirty,
        "code_sha256": {p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
        "source_labels_changed": False,
        "database_writes": False,
        "historical_results_changed": False,
        "splits_changed": False,
        "test_scored": False,
        "external_unseen_accessed": False,
        "models_loaded": False,
        "gpu_used": False,
        "legacy_training_notebooks_compatible": False,
        "new_training_execution": False,
        "counts_semantics": "positives/negatives are observed cells; CE positives count rows, negatives=0; unknown_rows means head label unknown, masked_cells includes out-of-scope/excluded cells",
        "database_evidence_file_metadata": evidence_manifest["metadata"]["counts"],
    }
    write_json(out / "summary.json", summary)
    shutil.copyfile(
        verification / "verification.json",
        out / "database_completion_verification.json",
    )
    report = [
        "# Annotation v1.1 dataset snapshot",
        "",
        f"Policy: `{POLICY}`. Taxonomy: v1.0.",
        "",
        f"Database detailed-finalized: **{evidence['counts']['detailed_finalized']:,} / {len(records):,}**.",
        "",
        "## Eligible model rows",
        "",
        "| Head | Train | Validation | Internal Test |",
        "|---|---:|---:|---:|",
    ]
    for h in HEADS:
        report.append(
            "| "
            + h
            + " | "
            + " | ".join(
                str(counts[(sp, h)]["eligible_rows"])
                for sp in ("train", "validation", "test")
            )
            + " |"
        )
    report += [
        "",
        "Database completion definition: " + evidence["flag_definition"],
        "",
        "No DB writes, label edits, split changes, model fitting or Test scoring. Internal Test was mechanically copied/transformed into its separate protected package; no captions appear in this summary.",
        "",
        "The old training notebooks do not consume v1.1 cell weights and MUST NOT be used with this package as if compatible. A policy-aware reader and weighted BCE utility are supplied. Integrating the existing full training orchestration remains a separate execution step; no training was launched.",
        "",
        "Original source labels and source provenance are preserved. New supervision excludes all detailed heads outside database detailed-finalized, even if filled. Empty tags/formats inside detailed-finalized become known negative vectors. Other-category tags are never negatives.",
        "",
        "## Limitations",
        "",
    ] + ["- " + x for x in LIMITATIONS]
    (out / "SUMMARY.md").write_text("\n".join(report) + "\n")
    (out / "report.html").write_text(
        '<!doctype html><html><meta charset="utf-8"><title>Annotation v1.1</title><body style="font:16px/1.6 system-ui;max-width:1100px;margin:40px auto;padding:20px"><h1>Annotation v1.1 dataset</h1><pre style="white-space:pre-wrap">'
        + html.escape("\n".join(report))
        + "</pre></body></html>"
    )
    for folder in ("train_validation", "protected_internal_test", "local_quarantine"):
        seal(
            out / folder,
            {
                "annotation_policy": POLICY,
                "package": folder,
                "legacy_reader_compatible": False,
            },
        )
    seal(out, summary)
    write_json(
        output_root / "LATEST.json",
        {
            "snapshot": str(out),
            "manifest_sha256": digest(out / "manifest.json"),
            "annotation_policy": POLICY,
        },
    )
    return out, summary
