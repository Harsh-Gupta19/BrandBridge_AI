"""dataset_v1 rows, pseudonyms and the sealed test file (no database)."""

import json
import stat
from datetime import UTC, datetime

import pytest

from app.ml.training.content_understanding import dataset_io as dio
from app.ml.training.content_understanding import dataset_rows as dr
from app.ml.training.content_understanding import pseudonym as ps
from app.ml.training.content_understanding.field_state import derive_field_states

NOW = datetime(2026, 11, 26, tzinfo=UTC)
SALT = b"x" * 64


def record(post_id, split="train", creator="creator-1", group="g1", **overrides):
    rec = {
        "post_id": post_id,
        "creator_id": creator,
        "platform": "INSTAGRAM",
        "data_provenance": "SYNTHETIC",
        "ml_split": split,
        "caption": "Easy breakfast #food",
        "published_at": datetime(2024, 1, 1, tzinfo=UTC),
        "metrics_json": {"hashtags": ["food"], "url": "https://example.invalid/p/1"},
        "prose_group_id": group,
        "crosses_profile_splits": False,
        "status": "imported_finalized",
        "pre_freeze_status": "imported_finalized",
        "run_id": "freeze_prep_2026-11-26_field_state",
        "category_id": "food_and_cooking",
        "subcategory_id": "food_and_cooking__recipes",
        "subject_tag_ids": ["breakfast"],
        "editorial_format_ids": [],
        "intent_id": "teach",
        "commercial_intent_id": "organic",
        "language_id": "english",
        "field_metadata": {},
    }
    rec.update(overrides)
    rec["field_metadata"] = {
        **rec["field_metadata"],
        "field_state": {"dimensions": derive_field_states(rec)},
    }
    return rec


def test_pseudonym_is_stable_salted_and_not_the_id():
    a = ps.pseudonymise("creator-1", SALT)
    assert a == ps.pseudonymise("creator-1", SALT) and a.startswith("c_") and len(a) == 18
    assert a != ps.pseudonymise("creator-1", b"y" * 64)
    assert "creator-1" not in a


def test_salt_file_is_created_private_and_reused(tmp_path):
    path = tmp_path / "salt"
    first = ps.load_or_create_salt(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert ps.load_or_create_salt(path) == first


def test_row_has_states_and_no_identifying_columns():
    (row,) = dr.build_rows([record("p1")], SALT, NOW)
    assert row["creator_pid"] == ps.pseudonymise("creator-1", SALT)
    assert not dr.FORBIDDEN_COLUMNS & set(row)
    assert "example.invalid" not in json.dumps(row, default=str)
    assert row["label_source"] == "imported"
    assert row["editorial_format_state"] == "not_annotated"
    assert row["editorial_format_mask_reason"] == "never_reviewed"
    assert row["stored_hashtags"] == ["food"]


def test_stored_field_state_must_match_the_rules():
    rec = record("p1")
    rec["field_metadata"]["field_state"]["dimensions"]["intent"]["state"] = "not_annotated"
    with pytest.raises(dr.DatasetBuildError):
        dr.build_rows([rec], SALT, NOW)


def test_published_at_status_and_has_title():
    assert dr.published_at_status(None, "YOUTUBE", NOW) == "missing"
    assert dr.published_at_status(datetime(2004, 1, 1, tzinfo=UTC), "YOUTUBE", NOW) == "invalid"
    assert dr.published_at_status(datetime(2027, 1, 1, tzinfo=UTC), "YOUTUBE", NOW) == "invalid"
    assert dr.published_at_status(datetime(2020, 1, 1, tzinfo=UTC), "YOUTUBE", NOW) == "valid"
    assert dr.has_title("My video\n\nmore", {"title": "My video"})
    assert not dr.has_title("My video\n\nmore", {})


def test_dataset_prose_weights_and_overlap_flags():
    rows = dr.build_rows(
        [
            record("p1", group="g1"),
            record("p2", group="g1"),
            record("p3", split="validation", creator="c2", group="g1"),
            record("p4", group="g2"),
            record("p5", caption="#onlytag", group=None),
        ],
        SALT,
        NOW,
    )
    by = {r["post_id"]: r for r in rows}
    assert by["p1"]["sample_weight"] == by["p2"]["sample_weight"] == 0.5
    assert by["p3"]["sample_weight"] == 1.0 and by["p3"]["prose_seen_in_train"]
    assert by["p1"]["prose_crosses_splits_dataset"] and not by["p4"]["prose_crosses_splits_dataset"]
    assert by["p5"]["sample_weight"] == 1.0 and not by["p5"]["prose_crosses_splits_dataset"]


def test_duplicate_posts_are_refused():
    with pytest.raises(dr.DatasetBuildError):
        dr.build_rows([record("p1"), record("p1")], SALT, NOW)


@pytest.fixture()
def written(tmp_path):
    rows = dr.build_rows(
        [record("p1"), record("p2", split="validation"), record("p3", split="test")], SALT, NOW
    )
    manifest = dio.write_dataset(rows, tmp_path, {"dataset_version": "dataset_v1"})
    return tmp_path, manifest


def test_test_split_lives_in_its_own_sealed_file(written):
    path, manifest = written
    test_entry = manifest["files"][dio.TEST_FILE]
    assert test_entry["rows"] == 1 and test_entry["sealed"] is True
    assert manifest["files"][dio.TRAINVAL_FILE]["sealed"] is False
    assert set(dio.load_dataset(path)["split"]) == {"train", "validation"}
    with pytest.raises(dio.SealedTestError):
        dio.load_dataset(path, ("test",))
    with pytest.raises(dio.SealedTestError):
        dio.load_dataset(path, ("train", "test"))
    assert list(dio.load_dataset(path, ("test",), allow_test=True)["post_id"]) == ["p3"]


def test_changed_file_is_refused_and_overwrite_is_refused(written):
    path, _ = written
    with (path / dio.TRAINVAL_FILE).open("ab") as f:
        f.write(b"x")
    with pytest.raises(dio.ManifestError):
        dio.load_dataset(path)
    with pytest.raises(FileExistsError):
        dio.write_dataset([], path, {})


def test_pre_freeze_label_source_is_kept():
    (row,) = dr.build_rows([record("p1", status="model_prediction")], SALT, NOW)
    assert row["label_source"] == "ai" and row["label_source_pre_freeze"] == "imported"
    with pytest.raises(dr.DatasetBuildError):
        dr.build_rows([record("p2", pre_freeze_status=None)], SALT, NOW)


def test_manifest_records_label_column_hashes(written):
    _, manifest = written
    assert all(len(f["label_columns_sha256"]) == 64 for f in manifest["files"].values())


def test_replace_verified_allows_added_columns_only(written):
    from app.ml.training.content_understanding.export import verify_unchanged_labels

    _, manifest = written
    recs = [record("p1"), record("p2", split="validation"), record("p3", split="test")]
    rows = dr.build_rows(recs, SALT, NOW)
    for r in rows:
        r["new_column"] = 1
    old = {**manifest, "columns": [c for c in manifest["columns"]]}
    assert verify_unchanged_labels(rows, old)["added_columns"] == ["new_column"]
    rows[0]["intent"] = "inform"
    with pytest.raises(SystemExit):
        verify_unchanged_labels(rows, old)
