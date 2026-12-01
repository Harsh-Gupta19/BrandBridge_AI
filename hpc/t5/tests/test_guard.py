"""hpc/t5/db/guard.py: only 127.0.0.1/localhost, never the LOCAL COPY, never a secret."""

import ast
import os
from pathlib import Path

import pytest
from db.guard import EXIT_UNSAFE, LOCAL_COPY, UnsafeDatabaseError, assert_safe_db, main

REPO_ROOT = Path(__file__).resolve().parents[3]
SECRET = "s3cr3t-pw"


def test_rule_a_database_url_is_dead():
    assert os.environ["DATABASE_URL"].endswith("@127.0.0.1:1/bb_t5_dead")


@pytest.mark.parametrize("url", [
    f"postgresql+psycopg://u:{SECRET}@127.0.0.1:55440/bb_t5_throwaway",
    f"postgresql://u:{SECRET}@localhost:5432/bb_t5_throwaway",
    "postgresql://u@localhost/bb_t5_throwaway",              # default port 5432
    f"postgresql+psycopg://u:{SECRET}@127.0.0.1:55441/brandbridge",  # other server
])
def test_safe_urls_pass(url):
    host, _, path = assert_safe_db(url)
    assert host in {"127.0.0.1", "localhost"} and path.startswith("/")


@pytest.mark.parametrize("url, why", [
    (f"postgresql+psycopg://u:{SECRET}@127.0.0.1:55440/brandbridge", "LOCAL COPY"),
    (f"postgresql://u:{SECRET}@localhost:55440/brandbridge", "LOCAL COPY"),
    (f"postgresql://u:{SECRET}@fake-region.pooler.supabase.com:5432/postgres", "host"),
    (f"postgresql://u:{SECRET}@bb.postgres.database.azure.com:5432/bb", "host"),
    (f"postgresql://u:{SECRET}@10.0.0.5:5432/bb_t5_throwaway", "host"),
    (f"postgresql://u:{SECRET}@[::1]:5432/bb_t5_throwaway", "host"),
    (f"postgresql://u:{SECRET}@127.0.0.1:5432/x?host=db.example.com", "host"),
    (f"postgresql://u:{SECRET}@127.0.0.1:5432/", "no database"),
    (f"mysql://u:{SECRET}@127.0.0.1/bb", "not a PostgreSQL"),
    ("", "empty"),
    (None, "empty"),
])
def test_unsafe_urls_exit_without_leaking_secret(url, why):
    with pytest.raises(SystemExit) as caught:
        assert_safe_db(url)
    assert isinstance(caught.value, UnsafeDatabaseError)
    assert caught.value.code == EXIT_UNSAFE
    assert why in str(caught.value) and SECRET not in str(caught.value)


def test_cli_checks_environment(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", f"postgresql://u:{SECRET}@127.0.0.1:55440/brandbridge")
    assert main([]) == EXIT_UNSAFE
    monkeypatch.setenv("DATABASE_URL", f"postgresql://u:{SECRET}@127.0.0.1:55440/bb_t5_throwaway")
    assert main([]) == 0
    out = capsys.readouterr()
    assert "127.0.0.1:55440/bb_t5_throwaway" in out.out and SECRET not in out.out + out.err


def test_local_copy_matches_backend_constant():
    """The guard's LOCAL COPY is the one backend/scripts/discovery.py refuses (read, not imported)."""
    source = (REPO_ROOT / "backend" / "scripts" / "discovery.py").read_text(encoding="utf-8")
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
                getattr(t, "id", None) == "LOCAL_COPY" for t in node.targets):
            assert ast.literal_eval(node.value) == LOCAL_COPY
            return
    pytest.fail("LOCAL_COPY not found in backend/scripts/discovery.py")
