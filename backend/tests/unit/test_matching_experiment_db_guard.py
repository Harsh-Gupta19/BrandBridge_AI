"""Database guard of the matching experiment (M21): local hosts only, no credentials shown."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.ml.training.matching_experiment import db_guard
from app.ml.training.matching_experiment.db_guard import (
    LocalDatabaseConfig,
    NotLocalDatabaseError,
    require_local,
)

BACKEND = Path(__file__).resolve().parents[2]
PACKAGE = BACKEND / "app" / "ml" / "training" / "matching_experiment"
CLI = BACKEND / "scripts" / "matching_experiment.py"


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://u:secret@localhost:5432/brandbridge",
    "postgresql://u:secret@127.0.0.1:5433/other_db",
])
def test_local_hosts_pass_and_return_host_port_and_database(url):
    target = require_local(url)
    assert target.host in {"localhost", "127.0.0.1"}
    assert target.port in {5432, 5433}
    assert target.database in {"brandbridge", "other_db"}


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://u:secret@db.example.supabase.co:5432/postgres",
    "postgresql+psycopg://u:secret@aws-0-region.pooler.supabase.com:5432/postgres",
    "postgresql+psycopg://u:secret@10.0.0.5:5432/brandbridge",
    "postgresql+psycopg://u:secret@localhost.example.com:5432/brandbridge",
    "postgresql+psycopg:///brandbridge",
])
def test_any_other_host_is_refused(url):
    with pytest.raises(NotLocalDatabaseError):
        require_local(url)


def test_the_refusal_never_shows_the_user_or_password():
    with pytest.raises(NotLocalDatabaseError) as err:
        require_local("postgresql+psycopg://someuser:s3cr3t@remote.example.com:5432/postgres")
    assert "s3cr3t" not in str(err.value) and "someuser" not in str(err.value)


def test_target_repr_holds_no_credentials():
    target = require_local("postgresql+psycopg://someuser:s3cr3t@localhost:5432/brandbridge")
    assert "s3cr3t" not in repr(target) and "someuser" not in repr(target)


def test_allowed_hosts_come_from_the_config():
    config = LocalDatabaseConfig(allowed_hosts=frozenset({"127.0.0.1"}))
    with pytest.raises(NotLocalDatabaseError):
        require_local("postgresql://u:p@localhost:5432/brandbridge", config)


def test_settings_check_uses_the_effective_database_url(monkeypatch):
    class FakeSettings:
        database_url = "postgresql+psycopg://u:p@remote.example.com:5432/postgres"

    monkeypatch.setattr(db_guard, "get_settings", lambda: FakeSettings())
    with pytest.raises(NotLocalDatabaseError):
        db_guard.require_local_settings()


def test_the_cli_opens_sessions_only_through_the_guard():
    source = CLI.read_text(encoding="utf-8")
    assert source.count("connection_session()") == 1
    guarded = source.split("def _local_session", 1)[1].split("\n\n\n", 1)[0]
    assert "require_local_settings()" in guarded and "connection_session()" in guarded


def test_the_experiment_never_names_the_shared_database_or_its_credentials():
    pattern = re.compile(r"supabase|use_supabase|readonly\.env", re.IGNORECASE)
    for path in [CLI, *sorted(PACKAGE.rglob("*.py"))]:
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name
