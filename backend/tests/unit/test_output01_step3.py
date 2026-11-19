"""Offline export and portable-bundle checks, without DB/model/Drive access."""

import gzip
import json
import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from experiments.output_01.audit import canonical, digest
from experiments.output_01.portable.brandbridge_output01.reader import (
    read_partition,
    verify_package,
)
from experiments.output_01.portable.brandbridge_output01.schema import (
    normalize_legacy,
    parsed_list,
    schema,
)
from experiments.output_01.step2.preprocessing import prepare, sha
from experiments.output_01.step2.targets import eligibility_flags, targets
from experiments.output_01.step3.export import canonical_row, run, validate_row, validate_upload

ROOT = Path(__file__).resolve().parents[3]
TAX = json.loads((ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text())
ASSET = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())


def saved(split, finalized=True, gate=False):
    caption = "123 😍 #viral" if gate else "आज घर में खाना बनाया 😊 #Cooking #ad"
    raw = {
        "post_id": split + str(gate),
        "creator_id": "creator_" + split,
        "account_id": "account_" + split,
        "identity_group": None,
        "platform": "INSTAGRAM",
        "caption": caption,
        "hashtags": ["Cooking"],
        "category_id": "food_and_cooking",
        "subcategory_id": None,
        "subject_tag_ids": [],
        "editorial_format_ids": [],
        "intent_id": None,
        "language_id": "hinglish",
        "mapping_metadata": {"finalized": str(finalized).lower(), "category_source": "v2_category"},
        "field_metadata": {},
        "run_id": "workbook_import_20261118_v1",
        "status": "imported_finalized",
        "data_provenance": "PUBLIC_OBSERVABLE",
        "original_labels": {},
    }
    if gate:
        raw["hashtags"] = []
    prep = prepare(caption, raw["hashtags"], ASSET)
    t, a = targets(raw, TAX, "ai")
    reason = ["gate_unclear"] if gate else []
    member = {
        "post_id": raw["post_id"],
        "creator_id": raw["creator_id"],
        "identity_component_id": "component_" + split,
        "split": split,
        "split_version": "fixture",
        "source_record_hash": sha(canonical(raw)),
        "reason": ";".join(reason),
    }
    return {
        "source": raw,
        "prepared": prep,
        "membership": member,
        "assessment": a,
        "targets": t,
        "eligibility": eligibility_flags(t, split, reason, True),
    }


def test_typed_unicode_null_empty_and_masks(tmp_path):
    rows = [canonical_row(saved("train")), canonical_row(saved("validation", False))]
    assert rows[0]["subject_tag_ids"] == [] and rows[1]["subject_tag_ids"] is None
    assert rows[0]["editorial_format"] == [] and rows[1]["editorial_format"] is None
    assert rows[1]["subject_tags_known"] is False
    null_row = dict(rows[0], raw_caption=None, category_v1=None)
    rows.append(null_row)
    path = tmp_path / "rows.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=schema()), path)
    result = pq.read_table(path)
    assert result.schema.equals(schema(), check_metadata=True)
    assert result.to_pylist() == rows
    assert rows[0]["raw_caption"] == "आज घर में खाना बनाया 😊 #Cooking #ad"
    for row in rows:
        validate_row(row)


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, None),
        ([], []),
        ("[]", []),
        ("", None),
        ("|one|; |two|", ["one", "two"]),
        ("Tutorial; Review", ["Tutorial", "Review"]),
    ],
)
def test_legacy_lists(value, expected):
    assert parsed_list(value) == expected


def test_legacy_styles_and_strict_boolean():
    assert normalize_legacy({"content_style": "|review|; |tutorial|", "content_style_known": True})[
        "editorial_format"
    ] == ["review", "tutorial"]
    assert (
        normalize_legacy({"content_style": [], "content_style_known": False})["editorial_format"]
        is None
    )
    with pytest.raises(ValueError):
        normalize_legacy({"content_style_known": "false"})
    with pytest.raises(ValueError):
        normalize_legacy({"content_style": [], "editorial_format": ["review"]})


def test_invalid_masks_and_heldout_training():
    row = canonical_row(saved("validation"))
    row["category_train_eligible"] = True
    with pytest.raises(ValueError, match="held-out"):
        validate_row(row)
    row = canonical_row(saved("train", False))
    row["subject_tag_ids"] = []
    with pytest.raises(ValueError, match="unknown multilabel"):
        validate_row(row)
    row = canonical_row(saved("train"))
    row["category_element_mask"] = []
    with pytest.raises(ValueError, match="width"):
        validate_row(row)


def fixture_export(tmp_path, monkeypatch):
    source = tmp_path / "snapshot"
    source.mkdir()
    data = [saved("train"), saved("validation", False), saved("test"), saved("test", gate=True)]
    # Prevent the gate row's identity from contradicting its source split.
    with gzip.open(source / "canonical_posts.jsonl.gz", "wt") as f:
        for row in data:
            f.write(canonical(row) + "\n")
    for name, obj in [
        ("audit.json", {"passed": True}),
        ("taxonomy.json", TAX),
        ("preprocessing.json", ASSET),
    ]:
        (source / name).write_text(json.dumps(obj))
    (source / "manifest.json").write_text(json.dumps({p.name: digest(p) for p in source.iterdir()}))
    cfg = {
        "experiment_family": "fixture",
        "roots": {"holder_env": "UNUSED_HOLDER", "taxonomy_env": "UNUSED_TAX"},
        "step3": {
            "frozen_snapshot": str(source),
            "snapshot_manifest_sha256": digest(source / "manifest.json"),
            "output_env": "EXPORT_TEST_ROOT",
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg))
    monkeypatch.setenv("EXPORT_TEST_ROOT", str(tmp_path / "exports"))
    return source, path, data


def test_full_package_allowlist_isolated_import_and_no_test(tmp_path, monkeypatch):
    source, config, data = fixture_export(tmp_path, monkeypatch)
    before = {p.name: digest(p) for p in source.iterdir()}
    out, passed = run(config)
    assert passed and {p.name: digest(p) for p in source.iterdir()} == before
    audit = json.loads((out / "audit.json").read_text())
    assert audit["exported_rows"] == {"train": 1, "validation": 1, "test": 1, "quarantine": 1}
    shared = out / "training_upload"
    verify_package(shared)
    assert len(list(read_partition(shared, "train"))) == 1
    assert len(list(read_partition(shared, "validation"))) == 1
    with pytest.raises(ValueError):
        list(read_partition(shared, "test"))
    assert "test" not in (shared / "membership_train_validation.csv").read_text()
    with zipfile.ZipFile(out / "training_upload.zip") as z:
        assert not any("test" in n.lower() or ".env" in n.lower() for n in z.namelist())
    assert (out / "protected_internal_test").stat().st_mode & 0o777 == 0o700
    assert audit["bundle_isolated_import_passed"] and not audit["source_db_accessed"]
    allowed = {p.name for p in shared.iterdir()}
    (shared / ".env").write_text("bad")
    with pytest.raises(ValueError, match="allowlist"):
        validate_upload(shared, allowed)
    with pytest.raises(ValueError):
        verify_package(shared)


def test_corrupted_source_no_fallback(tmp_path, monkeypatch):
    source, config, _ = fixture_export(tmp_path, monkeypatch)
    (source / "audit.json").write_text("{}")
    with pytest.raises(ValueError, match="checksum mismatch"):
        run(config)


def test_secret_configuration_rejected(tmp_path):
    (tmp_path / "training.yaml").write_text("DATABASE_URL: forbidden")
    with pytest.raises(ValueError, match="sensitive"):
        validate_upload(tmp_path, {"training.yaml"})


def test_actual_workbook_pipe_encoding_in_reader():
    from experiments.output_01.portable.brandbridge_output01.reader import read_legacy_records

    assert parsed_list("|one|two|") == ["one", "two"]
    assert list(
        read_legacy_records([{"subject_tag_ids": "|one|two|", "subject_tags_known": True}])
    )[0]["subject_tag_ids"] == ["one", "two"]
    with pytest.raises(ValueError):
        parsed_list("Review;Tutorial")
