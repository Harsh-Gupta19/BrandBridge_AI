"""Tiny private-labelling fixtures: no real source DB, models or protected captions."""

import csv
import io
from zipfile import ZipFile

import pytest
from tools.commercial_intent_labelling.builder import SOURCE_GROUPS, hashtags_text, write_sheet
from tools.commercial_intent_labelling.selection import (
    GROUPS,
    classify,
    map_pool,
    select,
    shuffle_rows,
)
from tools.commercial_intent_labelling.validation import (
    LABEL_COLUMNS,
    SHEET_COLUMNS,
    validate_labels,
)
from tools.commercial_intent_labelling.workbook import MetadataWorkbook, Strings, parse


def test_exact_group_mapping_and_unknown_refusal():
    rows = [
        {
            "post_id": str(i),
            "relabel_pool": True,
            "source_group": source,
            "commercial_intent_weak": "",
        }
        for i, source in enumerate(SOURCE_GROUPS)
    ]
    pool, _, info = map_pool(rows, "source_group", SOURCE_GROUPS, check_sizes=False)
    assert set(pool.values()) == set(GROUPS) and len(pool) == 6
    rows[0]["source_group"] = "unrecognised subgroup"
    with pytest.raises(ValueError, match="Unmapped"):
        map_pool(rows, "source_group", SOURCE_GROUPS, check_sizes=False)
    with pytest.raises(ValueError, match="counts"):
        map_pool(rows[1:], "source_group", SOURCE_GROUPS)


def fixture_metadata():
    rows = [
        {
            "post_id": f"p{i}",
            "creator_id": f"c{i}",
            "platform": "INSTAGRAM",
            "role": "pool",
            "record_role": None,
        }
        for i in range(8)
    ]
    members = {
        r["post_id"]: {
            "creator_id": r["creator_id"],
            "identity_component_id": "g" + str(i),
            "split": "test" if i == 0 else "validation" if i == 2 else "train",
            "reason": "",
        }
        for i, r in enumerate(rows)
    }
    assignments = [dict(r) for r in members.values()]
    policy = {
        "allowed_creator_ids": [r["creator_id"] for r in rows],
        "excluded_creator_ids": [],
        "excluded_post_ids": ["p1"],
    }
    return rows, members, assignments, policy


def test_exclusions_frozen_test_identity_never_selected():
    rows, members, assignments, policy = fixture_metadata()
    rows[3]["record_role"] = "external_unseen"
    rows[4]["role"] = "protected"
    eligible, excluded = classify(rows, members, assignments, policy)
    assert set(excluded) == {"p0", "p1", "p3", "p4"}
    selected, _ = select(
        eligible,
        excluded,
        {"p0": "1_promo_type_unknown", "p2": "1_promo_type_unknown"},
        random_size=2,
    )
    assert "p0" not in selected and "p1" not in selected
    assert eligible["p2"]["split"] == "val"
    assert all(members[i]["split"] != "test" for i in selected)


def test_uniform_random_is_deterministic_nonoverlap_and_order_shuffle():
    rows, members, assignments, policy = fixture_metadata()
    eligible, excluded = classify(rows, members, assignments, policy)
    pool = {"p2": "1_promo_type_unknown", "p3": "2_conflict_tags_vs_label"}
    first, a = select(eligible, excluded, pool, random_size=3)
    second, b = select(eligible, excluded, pool, random_size=3)
    assert first == second and a == b
    random_ids = {i for i, g in first.items() if g == "5_random"}
    assert len(random_ids) == 3 and not random_ids.intersection(pool)
    assert a["random_eligible_population_size"] == len(eligible) - 2
    assert shuffle_rows(list(first)) == shuffle_rows(list(first))


def test_missing_split_refused_no_assignment_is_invented():
    rows, members, assignments, policy = fixture_metadata()
    members.pop("p7")
    assignments = [r for r in assignments if r["creator_id"] != "c7"]
    eligible, excluded = classify(rows, members, assignments, policy)
    assert "p7" not in eligible and "no_frozen_creator_split" in excluded["p7"]


def sheet_row(caption="fixture"):
    return dict(
        zip(
            SHEET_COLUMNS,
            ["p", "c", "instagram", "train", "5_random", caption, "#हिन्दी #food", "Organic"],
            strict=True,
        )
    )


def test_csv_roundtrip_unicode_quotes_newlines_and_hashtags(tmp_path):
    text = 'Commas, "quotes"\nनमस्ते दुनिया 😀\r\nSecond line, more'
    file = tmp_path / "sheet.csv"
    write_sheet(file, [sheet_row(text)])
    with file.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == SHEET_COLUMNS and rows[0]["caption"] == text
    assert hashtags_text(["food", "#हिन्दी"]) == "#food #हिन्दी"


def labels_file(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LABEL_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def test_validator_progress_bad_classes_duplicates_and_false(tmp_path):
    sheet = tmp_path / "sheet.csv"
    write_sheet(sheet, [sheet_row()])
    labels = tmp_path / "labels.csv"
    row = dict(
        zip(
            LABEL_COLUMNS,
            ["p", "Affiliate-marketplace", "false", "fixture", "5_random", "2026-11-19T12:00:00Z"],
            strict=True,
        )
    )
    labels_file(labels, [row])
    result = validate_labels(sheet, labels)
    assert result["valid"] and result["progress_by_group"]["5_random"]["labelled"] == 1
    assert result["progress_by_group"]["5_random"]["class_counts"]["Affiliate-marketplace"] == 1
    labels_file(labels, [row, row])
    result = validate_labels(sheet, labels)
    assert not result["valid"] and "duplicate_post_id" in result["errors"][0]["reasons"]
    labels_file(labels, [dict(row, commercial_intent="Affiliate / marketplace", unsure="0")])
    result = validate_labels(sheet, labels)
    assert set(result["errors"][0]["reasons"]) == {
        "invalid_commercial_intent",
        "invalid_unsure_boolean",
    }
    labels_file(labels, [dict(row, post_id="absent")])
    assert not validate_labels(sheet, labels)["valid"]


def test_workbook_resolves_only_requested_metadata_strings(tmp_path):
    path = tmp_path / "source.xlsx"
    book = """<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Post Rows (mapped)" sheetId="1" r:id="r1"/></sheets></workbook>"""
    rel = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Target="worksheets/sheet1.xml"/></Relationships>"""
    sheet = """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>post_id</t></is></c><c r="B1" t="inlineStr"><is><t>caption</t></is></c></row><row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2" t="s"><v>1</v></c></row></sheetData></worksheet>"""
    shared = '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>fixture_id</t></si><si><t>DO_NOT_RESOLVE_CAPTION</t></si></sst>'
    with ZipFile(path, "w") as z:
        for name, data in [
            ("xl/workbook.xml", book),
            ("xl/_rels/workbook.xml.rels", rel),
            ("xl/worksheets/sheet1.xml", sheet),
            ("xl/sharedStrings.xml", shared),
        ]:
            z.writestr(name, data)
    result = list(MetadataWorkbook(path).metadata({"post_id"}))
    assert result == [{"post_id": "fixture_id"}]
    handler = Strings({0})
    parse(io.BytesIO(shared.encode()), handler)
    assert handler.values == {0: "fixture_id"} and "DO_NOT_RESOLVE_CAPTION" not in str(
        handler.values
    )
