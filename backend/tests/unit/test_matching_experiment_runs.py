"""Run folders: records written, index row appended, failed runs kept."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from app.ml.training.matching_experiment.config import RebuildConfig, config_hash
from app.ml.training.matching_experiment.runs import (
    INDEX_FILE,
    file_hashes,
    git_state,
    package_versions,
    sha256_file,
    start_run,
)
from app.ml.training.matching_experiment.timing import stage

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _run(root, **kw):
    return start_run(root, "unit", RebuildConfig(), now=lambda: NOW, env=lambda: {"python": "x"}, **kw)


def _index(root):
    return [json.loads(line) for line in (root / INDEX_FILE).read_text().splitlines()]


def test_a_completed_run_writes_every_record_and_an_index_row(tmp_path):
    source = tmp_path / "input.bin"
    source.write_bytes(b"abc")
    with _run(tmp_path / "runs", inputs=[source]) as run:
        with stage("work", run.timings) as t:
            t.items = 3
        out = run.folder / "out.txt"
        out.write_text("result")
        run.metrics = {"rows": 3}
        run.outputs = [out]
    folder = run.folder
    assert folder.name == f"unit_20260102T030405Z_{config_hash(RebuildConfig())[:8]}"
    names = {p.name for p in folder.iterdir()}
    assert {"config.json", "environment.json", "inputs.json", "metrics.json", "timings.json",
            "outputs.json", "status.json"} <= names
    assert json.loads((folder / "config.json").read_text())["sha256"] == config_hash(RebuildConfig())
    assert json.loads((folder / "inputs.json").read_text())["input.bin"]["bytes"] == 3
    assert json.loads((folder / "metrics.json").read_text()) == {"rows": 3}
    assert json.loads((folder / "timings.json").read_text())[0]["items"] == 3
    assert json.loads((folder / "status.json").read_text())["status"] == "completed"
    (row,) = _index(tmp_path / "runs")
    assert row["status"] == "completed" and row["kind"] == "unit"


def test_a_failed_run_is_kept_and_marked_failed_without_the_message(tmp_path):
    with pytest.raises(ValueError), _run(tmp_path):
        raise ValueError("secret detail")
    (row,) = _index(tmp_path)
    assert row["status"] == "failed" and row["error_type"] == "ValueError"
    status = (tmp_path / row["run"] / "status.json").read_text()
    assert "failed" in status and "secret detail" not in status


def test_file_hashes_use_names_only(tmp_path):
    (tmp_path / "b.txt").write_text("b")
    (tmp_path / "a.txt").write_text("a")
    hashes = file_hashes([tmp_path / "b.txt", tmp_path / "a.txt"])
    assert list(hashes) == ["a.txt", "b.txt"]
    assert hashes["a.txt"]["sha256"] == sha256_file(tmp_path / "a.txt")


def test_git_state_falls_back_to_the_archive_marker(tmp_path):
    (tmp_path / ".commit").write_text("abc123\n")
    state = git_state(tmp_path)
    assert state["git_sha"] == "abc123" and state["source"] == "archive"


def test_missing_packages_are_reported_as_none():
    assert package_versions(["definitely-not-installed-pkg"]) == {"definitely-not-installed-pkg": None}


def test_two_runs_in_the_same_second_get_distinct_folders(tmp_path):
    with _run(tmp_path) as first:
        pass
    with _run(tmp_path) as second:
        pass
    assert second.folder.name == first.folder.name + "_2"
