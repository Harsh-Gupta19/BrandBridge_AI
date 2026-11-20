"""Manual export spelling and provenance are preserved without implicit aliases."""

import csv
import json

import pytest
from experiments.output_02.brandbridge_output02.label_import import import_labels
from experiments.output_02.brandbridge_output02.reporting import comparison_report
from scripts.prepare_output02_training import weak_metadata
from tools.commercial_intent_labelling.validation import SHEET_COLUMNS


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def fixture_files(tmp_path):
    sheet, labels = tmp_path / "sheet.csv", tmp_path / "labels.csv"
    sheet_row = dict.fromkeys(SHEET_COLUMNS, "")
    sheet_row.update(post_id="p1", relabel_group="5_random")
    write(sheet, [sheet_row])
    write(
        labels,
        [
            {
                "post_id": "p1",
                "commercial_intent": "Affiliate-marketplace",
                "unsure": "false",
                "labeller": "reviewer",
                "relabel_group": "5_random",
                "labelled_at": "2026-11-20",
            }
        ],
    )
    return sheet, labels


def test_import_exact_alias_retains_original_and_false(tmp_path):
    sheet, labels = fixture_files(tmp_path)
    original = labels.read_bytes()
    output = tmp_path / "imported.csv"
    audit = import_labels(sheet, labels, output)
    with output.open() as stream:
        row = next(csv.DictReader(stream))
    assert row["commercial_intent"] == "Affiliate / marketplace"
    assert row["original_commercial_intent"] == "Affiliate-marketplace"
    assert row["unsure"] == "false"
    assert labels.read_bytes() == original
    assert audit["labelled_valid_rows"] == 1
    with pytest.raises(ValueError, match="overwrite"):
        import_labels(sheet, labels, output)


@pytest.mark.parametrize(
    "field,value",
    [
        ("commercial_intent", "Affiliate"),
        ("post_id", "unmatched"),
        ("unsure", "maybe"),
        ("labeller", ""),
    ],
)
def test_import_rejects_invalid_labels(tmp_path, field, value):
    sheet, labels = fixture_files(tmp_path)
    with labels.open() as stream:
        rows = list(csv.DictReader(stream))
    rows[0][field] = value
    write(labels, rows)
    with pytest.raises(ValueError):
        import_labels(sheet, labels, tmp_path / "output.csv")


def test_weak_metadata_retains_only_allowlisted_rows(tmp_path):
    root = tmp_path / "workbook"
    (root / "xl/_rels").mkdir(parents=True)
    (root / "xl/worksheets").mkdir()
    (root / "xl/workbook.xml").write_text(
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Post Rows (mapped)" sheetId="1" r:id="r1"/></sheets></workbook>'
    )
    (root / "xl/_rels/workbook.xml.rels").write_text(
        '<Relationships><Relationship Id="r1" Target="worksheets/sheet4.xml"/></Relationships>'
    )
    values = [
        ["post_id", "creator_id", "commercial_intent_weak", "commercial_intent_status"],
        ["allowed", "c1", "Organic", "weak_label"],
        ["excluded_test", "c2", "Brand-sponsored", "weak_label"],
    ]
    rows = "".join(
        f'<row r="{n}">'
        + "".join(
            f'<c r="{col}{n}" t="inlineStr"><is><t>{value}</t></is></c>'
            for col, value in zip("ABCD", row, strict=True)
        )
        + "</row>"
        for n, row in enumerate(values, 1)
    )
    (root / "xl/worksheets/sheet4.xml").write_text(
        "<worksheet><sheetData>" + rows + "</sheetData></worksheet>"
    )
    result = weak_metadata(root, {"allowed": {"creator_id": "c1"}})
    assert set(result) == {"allowed"}
    assert result["allowed"]["commercial_intent_status"] == "weak_label"
    with pytest.raises(ValueError, match="join conflict"):
        weak_metadata(root, {"allowed": {"creator_id": "wrong"}})


def test_comparison_report_escapes_and_marks_unavailable(tmp_path):
    candidate = tmp_path / "lr_full"
    candidate.mkdir()
    (candidate / "metrics.json").write_text(
        json.dumps({"n_eval": 12, "accuracy": 0.5, "breakdowns": []})
    )
    comparison_report(
        tmp_path,
        [
            {
                "run_id": "lr_full",
                "macro_f1": 0.4,
                "brand_high_precision": None,
                "accepted": 0,
                "creators": 0,
                "qualifies": False,
            }
        ],
        {"winner": "<script>"},
    )
    page = (tmp_path / "comparison.html").read_text()
    assert "&lt;script&gt;" in page and "<script>" not in page
    assert "Unavailable" in page
    assert 'href="lr_full/report.html"' in page
