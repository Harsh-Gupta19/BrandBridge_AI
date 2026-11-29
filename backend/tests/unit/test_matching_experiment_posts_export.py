"""Posts export: rows, ordering, hashes, manifest, determinism and the local-only read."""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.core.output01_inputs import source_input_hash
from app.ml.training.content_understanding.pseudonym import pseudonymise
from app.ml.training.matching_experiment import posts_export as pe
from app.ml.training.matching_experiment.config import PostsExportConfig, RebuildConfig
from app.ml.training.matching_experiment.db_guard import NotLocalDatabaseError

SALT = b"s" * 40
CREATOR_A = uuid.UUID(int=1)
CREATOR_B = uuid.UUID(int=2)


def _records():
    return [
        {"post_id": uuid.UUID(int=30), "creator_id": CREATOR_B, "platform": "INSTAGRAM",
         "caption": "Synthetic caption one #tag", "hashtags": ["tag"]},
        {"post_id": uuid.UUID(int=20), "creator_id": CREATOR_A, "platform": "YOUTUBE",
         "caption": None, "hashtags": None},
        {"post_id": uuid.UUID(int=10), "creator_id": CREATOR_A, "platform": None,
         "caption": "  ", "hashtags": []},
    ]


def test_rows_are_pseudonymised_hashed_and_sorted_by_creator_then_post():
    rows = pe.build_rows(_records(), SALT)
    assert [r.creator_pid for r in rows] == sorted(r.creator_pid for r in rows)
    by_post = {r.post_id: r for r in rows}
    one = by_post[str(uuid.UUID(int=30))]
    assert one.creator_pid == pseudonymise(CREATOR_B, SALT) and one.creator_pid.startswith("c_")
    assert one.input_hash == source_input_hash("Synthetic caption one #tag", {"hashtags": ["tag"]})
    assert json.loads(one.stored_hashtags_json) == ["tag"]
    same_creator = [r.post_id for r in rows if r.creator_pid == pseudonymise(CREATOR_A, SALT)]
    assert same_creator == sorted(same_creator)


def test_no_creator_id_or_personal_field_is_exported():
    assert set(pe.COLUMNS) == {"post_id", "creator_pid", "platform", "caption", "stored_hashtags_json",
                               "input_hash"}
    rows = pe.build_rows(_records(), SALT)
    assert all(str(CREATOR_A) not in json.dumps(r.__dict__) for r in rows)


def test_absent_and_null_hashtags_give_the_same_input_hash_as_the_worker():
    assert source_input_hash("x", {"hashtags": None}) == source_input_hash("x", {})


def test_summary_counts():
    counts = pe.summarise(pe.build_rows(_records(), SALT))
    assert counts["posts"] == 3 and counts["creators"] == 2
    assert counts["posts_by_platform"] == {"INSTAGRAM": 1, "YOUTUBE": 1, "none": 1}
    assert counts["caption_null"] == 1 and counts["caption_empty"] == 1
    assert counts["stored_hashtags_present"] == 2 and counts["duplicate_post_ids"] == 0


def test_the_export_round_trips_and_is_byte_identical(tmp_path):
    rows = pe.build_rows(_records(), SALT)
    first = pe.write_export(rows, tmp_path / "a", PostsExportConfig(), {"source": "unit"})
    second = pe.write_export(rows, tmp_path / "b", PostsExportConfig(), {"source": "unit"})
    assert first["files"] == second["files"]
    assert pe.read_export(tmp_path / "a" / PostsExportConfig().file_name) == rows
    sums = (tmp_path / "a" / pe.SUMS_FILE).read_text()
    assert PostsExportConfig().file_name in sums and pe.MANIFEST_FILE in sums


def test_reading_refuses_a_non_local_database():
    url = SimpleNamespace(render_as_string=lambda hide_password: "postgresql://u:***@remote.example.com/db")
    db = SimpleNamespace(get_bind=lambda: SimpleNamespace(engine=SimpleNamespace(url=url)))
    with pytest.raises(NotLocalDatabaseError):
        pe.read_posts(db)


def test_run_export_writes_a_run_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(pe, "read_posts", lambda db: _records())
    monkeypatch.setattr(pe, "alembic_revision", lambda db: "rev_x")
    monkeypatch.setattr(pe, "require_free_disk", lambda *a, **k: 10.0)

    @contextmanager
    def session():
        yield SimpleNamespace(rollback=lambda: None)

    folder, manifest = pe.run_export(session, tmp_path, RebuildConfig(), SALT)
    assert manifest["counts"]["posts"] == 3 and manifest["alembic_revision"] == "rev_x"
    assert (folder / PostsExportConfig().file_name).exists()
    assert json.loads((folder / "status.json").read_text())["status"] == "completed"
