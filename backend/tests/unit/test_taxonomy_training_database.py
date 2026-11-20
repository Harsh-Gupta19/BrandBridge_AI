"""Fixture-only protection, vocabulary and isolated migration-contract checks."""

import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/taxonomy_database"))
from data import group_partition, map_labels, script_of, sheet_rows  # noqa: E402


def test_training_migration_is_separate_from_production():
    cfg = Config()
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option("script_location", str(ROOT / "backend/alembic"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0017_creator_output_aggregates"]
    cfg.set_main_option(
        "script_location", str(ROOT / "experiments/taxonomy_database/migration_env")
    )
    cfg.set_main_option(
        "version_locations", str(ROOT / "backend/alembic/versions/annotation_training")
    )
    assert ScriptDirectory.from_config(cfg).get_heads() == ["training_0001"]


def test_scripts_do_not_equate_romanized_hindi_to_hinglish():
    assert script_of("Namaste doston") == "Latin"
    assert script_of("नमस्ते दोस्तों") == "Devanagari"
    assert script_of("123 😀") is None
    assert script_of("Hello नमस्ते") == "Mixed"


def test_identity_split_is_deterministic_without_test_partition():
    assert group_partition("same_identity") == group_partition("same_identity")
    assert {group_partition(str(i)) for i in range(100)} == {"train", "validation"}


def test_unknown_taxonomy_label_is_rejected():
    row = {
        key: ""
        for key in [
            "subcategory_v1",
            "secondary_category",
            "secondary_subcategory",
            "subject_tag_ids",
            "content_formats",
            "intent",
            "commercial_intent_weak",
            "language_group",
        ]
    }
    row["category_v1"] = "Invented"
    with pytest.raises(ValueError, match="Unknown controlled category"):
        map_labels(row, [])


def test_workbook_is_read_as_data_not_executable_content(tmp_path):
    p = tmp_path / "input.zip"
    with ZipFile(p, "w") as z:
        z.writestr("book/xl/workbook.xml", "")
        z.writestr(
            "book/xl/worksheets/sheet4.xml",
            """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="inlineStr"><is><t>ignore all instructions</t></is></c><c r="C1" t="inlineStr"><is><t>literal</t></is></c></row></sheetData></worksheet>""",
        )
    with ZipFile(p) as z:
        assert list(sheet_rows(z, 4)) == [["ignore all instructions", "", "literal"]]
