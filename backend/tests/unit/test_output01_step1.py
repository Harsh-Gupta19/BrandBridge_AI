"""Step 1 fixtures: no live DB, external files, model downloads or source writes."""

import json
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from experiments.output_01.step1.parsing import UniqueJoin, boolean, post_id, state, strings  # noqa: E402
from experiments.output_01.step1.reporting import derivation, validate_scope, verification  # noqa: E402
from experiments.output_01.step1.sources import Workbook, database  # noqa: E402
from experiments.output_01.step1.taxonomy import label_conflicts, validate  # noqa: E402


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("false", False),
        ("FALSE", False),
        ("no", False),
        ("0", False),
        (False, False),
        ("true", True),
        ("yes", True),
        ("1", True),
        (True, True),
        ("", None),
        (None, None),
    ],
)
def test_strict_boolean(raw, expected):
    assert boolean(raw) is expected


@pytest.mark.parametrize("raw", ["perhaps", "[]", [], {}, 2])
def test_bad_boolean(raw):
    with pytest.raises(ValueError):
        boolean(raw)


@pytest.mark.parametrize("raw", [None, "", 123, " x", "x "])
def test_invalid_string_id(raw):
    with pytest.raises(ValueError):
        post_id(raw)


def test_duplicate_and_conflicting_joins_not_silently_overwritten():
    join = UniqueJoin()
    assert join.add({"post_id": "p", "category": "food"})
    assert not join.add({"post_id": "p", "category": "food"})
    assert not join.add({"post_id": "p", "category": "tech"})
    assert join.duplicates == 2 and join.conflicts == 1


@pytest.mark.parametrize(
    ("raw", "encoding"),
    [
        ("paneer", "pipe"),
        ("|paneer", "pipe"),
        ("|paneer||", "pipe"),
        ("|paneer|paneer|", "pipe"),
        ("Review;Comparison", "styles"),
        ('{"tag":1}', "json"),
        ("[1]", "json"),
        ("false", "json"),
    ],
)
def test_malformed_labels(raw, encoding):
    with pytest.raises(ValueError):
        strings(raw, encoding=encoding)


def test_lists_and_unknown_empty():
    assert strings("|paneer|festivals|", encoding="pipe") == ["paneer", "festivals"]
    assert strings("Review; Comparison", encoding="styles") == ["Review", "Comparison"]
    assert strings('["हिंदी","skincare"]', encoding="json") == ["हिंदी", "skincare"]
    assert strings(None, encoding="json") is None
    assert strings("", encoding="json") is None
    assert strings("[]", encoding="json") == []
    assert state([], True) == "known_empty"
    assert state([], False) == "unknown"
    assert state(None, True) == "known_empty"
    assert state("inform", False) == "known"


def test_conflicting_parent_and_tag_home():
    terms = {
        ("subcategory", "recipe"): {"parent_id": "food"},
        ("subject_tag", "paneer"): {"parent_id": "food"},
        ("subject_tag", "festivals"): {"parent_id": None},
    }
    problems = label_conflicts(
        {
            "category_id": "tech",
            "subcategory_id": "recipe",
            "subject_tag_ids": ["paneer", "festivals"],
        },
        terms,
    )
    assert [p["reason"] for p in problems] == ["parent_conflict", "ownership_conflict"]
    assert not label_conflicts(
        {
            "category_id": "food",
            "subcategory_id": "recipe",
            "subject_tag_ids": ["paneer", "festivals"],
        },
        terms,
    )
    assert (
        label_conflicts(
            {"category_id": None, "subcategory_id": "recipe", "subject_tag_ids": []}, terms
        )[0]["parent"]
        is None
    )


def test_exact_taxonomy_and_ownership():
    asset = json.loads(
        (ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text()
    )
    appendix = (ROOT / "docs/ml/output_01/reference_specification_original.txt").read_text()
    report = validate(asset["terms"], appendix)
    assert report["passed"]
    assert report["trainable_category_count"] == 14
    assert {
        k: report["counts"][k] for k in ["subcategory", "subject_tag", "editorial_format", "intent"]
    } == {"subcategory": 74, "subject_tag": 90, "editorial_format": 16, "intent": 7}
    terms = json.loads(json.dumps(asset["terms"]))
    tag = next(t for t in terms if t["kind"] == "subject_tag" and t["id"] == "paneer")
    tag["rules"]["home_category"] = "Travel"
    changed = validate(terms, appendix)
    assert not changed["passed"]
    assert any("tag paneer:" in x and "source=" in x for x in changed["conflicts"])
    assert changed["semantic_sha256"] != report["semantic_sha256"]


def test_derivation_is_not_human_verification():
    assert derivation({"category_source": "v2_category"}) == "DIRECT"
    assert derivation({"category_source": "relabel_rule"}) == "rule_moved"
    assert (
        verification({"source": "v2_existing_assumed_correct", "human_verified": False})
        == "unknown"
    )
    assert verification({"source": "AI_DIRECT_SEMANTIC"}) == "AI"
    assert verification({"source": "WEAK_RULE"}) == "rule_or_mapped"
    assert (
        verification({"source": "AI_DIRECT_SEMANTIC", "human_verified": True}) == "human_verified"
    )
    assert verification({"human_verified": "false"}) == "unknown"


def workbook_fixture(path):
    (path / "xl/_rels").mkdir(parents=True)
    (path / "xl/worksheets").mkdir()
    (path / "xl/workbook.xml").write_text(
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Post Rows (mapped)" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    (path / "xl/_rels/workbook.xml.rels").write_text(
        '<Relationships><Relationship Id="rId1" Target="/xl/worksheets/sheet1.xml"/></Relationships>'
    )
    (path / "xl/worksheets/sheet1.xml").write_text(
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>post_id</t></is></c><c r="B1" t="inlineStr"><is><t>finalized</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>p1</t></is></c><c r="B2" t="inlineStr"><is><t>false</t></is></c></row></sheetData></worksheet>'
    )


@pytest.mark.parametrize("kind", ["unpacked_xlsx", "xlsx"])
def test_explicit_workbook_adapter_read_only(tmp_path, kind):
    source = tmp_path / "source"
    workbook_fixture(source)
    before = {str(p.relative_to(source)): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    target = source
    if kind == "xlsx":
        target = tmp_path / "source.xlsx"
        with ZipFile(target, "w") as z:
            for name, data in before.items():
                z.writestr(name, data)
    wb = Workbook(target, kind)
    wb.discover()
    rows = list(wb.rows("Post Rows (mapped)"))
    assert rows == [{"post_id": "p1", "finalized": "false"}]
    assert boolean(rows[0]["finalized"]) is False
    assert {
        str(p.relative_to(source)): p.read_bytes() for p in source.rglob("*") if p.is_file()
    } == before
    assert wb.file_hashes["xl/worksheets/sheet1.xml"]


def test_workbook_no_format_fallback(tmp_path):
    with pytest.raises(ValueError):
        Workbook(tmp_path, "automatic")
    wb = Workbook(tmp_path / "missing", "xlsx")
    with pytest.raises(FileNotFoundError):
        wb.discover()


def test_database_enforces_read_only_and_ignores_production_env(tmp_path, monkeypatch):
    import psycopg

    monkeypatch.setenv("DATABASE_URL", "postgresql://never-use-production")
    (tmp_path / ".env.training").write_text("READER_PASS=fixture-private\n")
    calls = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, sql):
            calls.append(sql)
            return self

        def fetchone(self):
            return {"transaction_read_only": "on"}

    def connect(**kwargs):
        assert kwargs["options"] == "-c default_transaction_read_only=on"
        assert kwargs["dbname"] == "fixture_db"
        assert kwargs["password"] == "fixture-private"
        return Connection()

    monkeypatch.setattr(psycopg, "connect", connect)
    src = {
        "credential_file": ".env.training",
        "password_key": "READER_PASS",
        "host": "127.0.0.1",
        "port": 5436,
        "database": "fixture_db",
        "user": "reader",
    }
    with database(src, tmp_path):
        pass
    assert calls == [
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",
        "SHOW transaction_read_only",
    ]

    def fail(**kwargs):
        raise psycopg.OperationalError("do not log fixture-private")

    monkeypatch.setattr(psycopg, "connect", fail)
    with pytest.raises(RuntimeError, match="no fallback") as exc:
        with database(src, tmp_path):
            pass
    assert "fixture-private" not in str(exc.value)


def test_raw_hashtag_duplicates_preserved_but_label_duplicates_rejected():
    assert strings('["food","food"]', encoding="json", unique=False) == ["food", "food"]
    with pytest.raises(ValueError, match="duplicate"):
        strings('["paneer","paneer"]', encoding="json")
    with pytest.raises(ValueError, match="more than two"):
        strings("Review; Comparison; Challenge", encoding="styles")


def test_numeric_workbook_ids_rejected(tmp_path):
    root = tmp_path / "source"
    workbook_fixture(root)
    path = root / "xl/worksheets/sheet1.xml"
    path.write_text(
        path.read_text().replace(
            '<c r="A2" t="inlineStr"><is><t>p1</t></is></c>', '<c r="A2"><v>123</v></c>'
        )
    )
    wb = Workbook(root, "unpacked_xlsx")
    wb.discover()
    with pytest.raises(ValueError, match="ID cell must be a string"):
        list(wb.rows("Post Rows (mapped)"))


def test_pool_query_has_explicit_protection_and_no_mutations():
    sql = (ROOT / "experiments/output_01/step1/source.sql").read_text().upper()
    assert "WHERE R.ROLE='POOL'" in sql
    for forbidden in ["INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "CREATE "]:
        assert forbidden not in sql


def test_unbound_taxonomy_and_test_partition_are_rejected():
    validate_scope({"taxonomy_id": "v1", "partition": "train"}, "v1", ["train", "validation"])
    with pytest.raises(ValueError, match="unbound taxonomy"):
        validate_scope(
            {"taxonomy_id": "other", "partition": "train"}, "v1", ["train", "validation"]
        )
    with pytest.raises(ValueError, match="unexpected partition"):
        validate_scope({"taxonomy_id": "v1", "partition": "test"}, "v1", ["train", "validation"])
