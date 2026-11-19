"""Independent preservation checks and caption-free counts workbook."""

import csv
import importlib.metadata
import json
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pyarrow.parquet as pq

from experiments.output_01.annotation_v11.build import EXPORT, PARTS
from experiments.output_01.annotation_v11.policy import (
    FIELDS,
    HEADS,
    MULTI,
    POLICY,
    taxonomy_maps,
)
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import seal, verified


def column(index):
    value = ""
    while index:
        index, rem = divmod(index - 1, 26)
        value = chr(65 + rem) + value
    return value


def counts_workbook(path, sheets):
    """Small XLSX with inline text and numeric cells; no macros or formulas."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as z:
        content = [
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        ]
        wb = [
            f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
        ]
        rel = [
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        ]
        z.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        for i, (name, rows) in enumerate(sheets, start=1):
            wb.append(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>')
            rel.append(
                f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            )
            content.append(
                f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            cells = [f'<worksheet xmlns="{ns}"><sheetData>']
            for r, values in enumerate(rows, start=1):
                cells.append(f'<row r="{r}">')
                for c, value in enumerate(values, start=1):
                    ref = f"{column(c)}{r}"
                    # Aggregate CSV numbers must remain numeric in Excel.
                    if (
                        isinstance(value, str)
                        and value
                        and value.replace(".", "", 1).isdigit()
                    ):
                        value = float(value) if "." in value else int(value)
                    if isinstance(value, (float, int)) and not isinstance(value, bool):
                        cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                    else:
                        cells.append(
                            f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'
                        )
                cells.append("</row>")
            cells.append("</sheetData></worksheet>")
            z.writestr(f"xl/worksheets/sheet{i}.xml", "".join(cells))
        z.writestr("xl/workbook.xml", "".join(wb) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rel) + "</Relationships>")
        z.writestr("[Content_Types].xml", "".join(content) + "</Types>")


def validate(snapshot, qa_root):
    snapshot = Path(snapshot).resolve()
    qa_root = Path(qa_root).resolve()
    from experiments.output_01.annotation_v11.build import ROOT

    if (
        not snapshot.is_relative_to(ROOT / ".local/output_01/annotation_v11")
        or not qa_root.is_relative_to(ROOT / ".local/output_01/annotation_v11")
        or qa_root.is_relative_to(snapshot)
    ):
        raise ValueError("separate private QA folder required")
    qa_root.mkdir(parents=True, exist_ok=False, mode=0o700)
    verified(snapshot)
    for folder in ("train_validation", "protected_internal_test", "local_quarantine"):
        verified(snapshot / folder)
    tax = json.loads((snapshot / "train_validation/taxonomy.json").read_text())
    labels, parents = taxonomy_maps(tax)
    preserve = [
        "post_id",
        "creator_id",
        "identity_component_id",
        "split",
        "raw_caption",
        "hashtags",
        "body",
        "model_text",
        "input_hash",
        "source_record_hash",
        "platform",
        "label_provenance",
        "review_metadata",
    ] + list(FIELDS.values())
    seen = set()
    train_ids = set()
    test_ids = set()
    n = 0
    for old_rel, new_rel in PARTS:
        old = pq.ParquetFile(EXPORT / old_rel)
        new = pq.ParquetFile(snapshot / new_rel)
        old_batches = old.iter_batches(columns=preserve, batch_size=512)
        columns = preserve + [
            "detailed_finalized",
            "gate_unclear",
            "reason",
            "annotation_policy",
        ]
        for h in HEADS:
            columns += [
                h + "_target",
                h + "_element_mask",
                h + "_training_cell_weights",
                h + "_train_eligible",
                h + "_eval_eligible",
            ]
        for a, b in zip(
            old_batches, new.iter_batches(columns=columns, batch_size=512), strict=True
        ):
            if a.to_pylist() != b.select(preserve).to_pylist():
                raise ValueError("source label/text/provenance/membership changed")
            for row in b.to_pylist():
                if row["post_id"] in seen:
                    raise ValueError("duplicate output ID")
                seen.add(row["post_id"])
                n += 1
                (test_ids if row["split"] == "test" else train_ids).add(row["post_id"])
                excluded = bool(row["gate_unclear"] or row["reason"])
                for h in HEADS:
                    available = not excluded and (
                        bool(row["category_v1"])
                        if h == "category"
                        else row["detailed_finalized"]
                        and (h in MULTI or bool(row[FIELDS[h]]))
                    )
                    expected = [
                        available
                        and (
                            parents[h][label] in (None, row["category_v1"])
                            if h == "subject_tags"
                            else parents[h][label] == row["category_v1"]
                            if h == "subcategory"
                            else True
                        )
                        for label in labels[h]
                    ]
                    if row[h + "_element_mask"] != expected:
                        raise ValueError("independent observation-mask mismatch")
                    for i, (label, observed, weight) in enumerate(
                        zip(
                            labels[h],
                            expected,
                            row[h + "_training_cell_weights"],
                            strict=True,
                        )
                    ):
                        target = row[h + "_target"]
                        expected_weight = (
                            0
                            if not observed
                            else 0.3
                            if h == "subject_tags"
                            and parents[h][label] is None
                            and not target[i]
                            else 1.0
                        )
                        if abs(weight - expected_weight) > 1e-6:
                            raise ValueError("independent cell-weight mismatch")
                    if row[h + "_train_eligible"] != (
                        available and row["split"] == "train"
                    ) or row[h + "_eval_eligible"] != (
                        available and row["split"] in ("validation", "test")
                    ):
                        raise ValueError("independent eligibility mismatch")
    if train_ids & test_ids:
        raise ValueError("Test/train membership overlap")
    upload = snapshot / "train_validation"
    allowed = {
        "train.parquet",
        "validation.parquet",
        "taxonomy.json",
        "preprocessing.json",
        "annotation_contract.json",
        "membership.csv",
        "cache_alignment.json",
        "manifest.json",
        "policy_code/__init__.py",
        "policy_code/policy.py",
        "policy_code/loss.py",
        "policy_code/reader.py",
    }
    if {
        str(p.relative_to(upload)) for p in upload.rglob("*") if p.is_file()
    } != allowed:
        raise ValueError("unallowlisted training package artifact")
    with (upload / "membership.csv").open() as f:
        members = {r["post_id"] for r in csv.DictReader(f)}
    if members & test_ids or len(members) != sum(
        pq.ParquetFile(upload / name).metadata.num_rows
        for name in ("train.parquet", "validation.parquet")
    ):
        raise ValueError("training membership contains Test or mismatched population")
    summary = json.loads((snapshot / "summary.json").read_text())
    sheets = []
    for filename, name in [
        ("per_head_counts.csv", "Per-head counts"),
        ("before_after_eligibility.csv", "Before and after"),
        ("tag_scope_counts.csv", "Tag scopes"),
        ("per_label_counts.csv", "Per-label support"),
        ("outside_detailed_filled_dropped.csv", "Filled outside population"),
        ("exclusions.csv", "Exclusions"),
    ]:
        with (snapshot / filename).open() as f:
            rows = list(csv.reader(f))
        sheets.append((name, rows))
    sheets.append(
        (
            "Read me",
            [
                ["Policy", POLICY],
                [
                    "Detailed finalized",
                    summary["database_completion"]["detailed_finalized"],
                ],
                [
                    "Categorized posts",
                    summary["database_completion"]["category_filled"],
                ],
                ["Label edits", "None"],
                ["DB writes", "None"],
                ["Test scoring", "Not performed"],
                ["Reference", "Proxy; negatives = absence within detailed-finalized"],
                ["Single-label negative cells", "0: categorical CE, not one-vs-rest"],
                ["Unknown rows", "Unknown head, includes outside detailed-finalized"],
                ["Masked cells", "Includes other-category tags and excluded rows"],
            ],
        )
    )
    counts_workbook(qa_root / "BrandBridge_annotation_v1_1_counts.xlsx", sheets)
    result = {
        "snapshot": str(snapshot),
        "snapshot_manifest_sha256": digest(snapshot / "manifest.json"),
        "rows_verified": n,
        "labels_text_provenance_membership_preserved": True,
        "independent_masks_weights_eligibility_verified": True,
        "training_test_separation_verified": True,
        "source_writes": False,
        "test_scoring": False,
        "versions": {
            name: importlib.metadata.version(name)
            for name in ("pyarrow", "numpy", "torch")
        },
        "qa_code_sha256": digest(Path(__file__)),
        "workbook": str(qa_root / "BrandBridge_annotation_v1_1_counts.xlsx"),
    }
    (qa_root / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    seal(qa_root, result)
    return result
