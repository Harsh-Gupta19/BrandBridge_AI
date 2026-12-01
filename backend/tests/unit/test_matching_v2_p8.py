"""Matching v2 P8: the one-time test script's refusals (N17)."""

import hashlib

import pytest

from scripts import matching_v2 as cli


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    record = tmp_path / "config" / "record.json"
    record.write_text('{"test_protocol": {"seed": "s", "scoring": {"resamples": 10}}}\n')
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli, "RECORD_FILE", "config/record.json")
    monkeypatch.setattr(cli, "RECORD_SHA256", hashlib.sha256(record.read_bytes()).hexdigest())
    return tmp_path


def test_refuses_a_changed_record(repo):
    (repo / "config" / "record.json").write_text("{}\n")
    with pytest.raises(SystemExit, match="selection record differs"):
        cli.p8_test(None)


def test_refuses_a_second_run(repo):
    runs = repo / ".local/evidence/matching_v2/runs"
    (runs / "p8_test_20261201T000000Z_x").mkdir(parents=True)
    with pytest.raises(SystemExit, match="already been run"):
        cli.p8_test(None)


def test_refuses_without_an_imported_export(repo):
    (repo / ".local/evidence/matching_v2/runs").mkdir(parents=True)
    with pytest.raises(SystemExit, match="exactly one imported"):
        cli.p8_test(None)


def test_record_check_passes_for_the_right_hash(repo):
    assert cli._require_record()["test_protocol"]["seed"] == "s"
