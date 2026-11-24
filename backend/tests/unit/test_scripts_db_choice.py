"""scripts/_db.py: --db rag-work stays local-only; --db supabase only reaches a Supabase host
on the session pooler port and never a URL that the environment overrides (F7)."""

import pytest

from scripts import _db


def _env(tmp_path, url):
    path = tmp_path / ".env"
    path.write_text(f"OTHER=1\nDATABASE_URL={url}\n", encoding="utf-8")
    return path


SUPABASE = "postgresql+psycopg://u:p@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"


def test_supabase_target_is_accepted_and_labelled_without_secrets(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    label = _db.use_supabase(_env(tmp_path, SUPABASE))
    assert label == "supabase (session pooler :5432)" and "u:p" not in label
    import os
    assert os.environ["DATABASE_URL"] == SUPABASE


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://u:p@localhost:55433/x",                  # not Supabase
    "postgresql+psycopg://u:p@evil.example.com:5432/postgres",      # not Supabase
    "postgresql+psycopg://u:p@x.pooler.supabase.com:6543/postgres",  # transaction pooler
])
def test_other_hosts_and_ports_are_refused(tmp_path, monkeypatch, url):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(_db.DatabaseChoiceError):
        _db.use_supabase(_env(tmp_path, url))


def test_an_environment_override_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:55433/x")
    with pytest.raises(_db.DatabaseChoiceError):
        _db.use_supabase(_env(tmp_path, SUPABASE))


def test_rag_work_still_refuses_non_local_hosts(tmp_path, monkeypatch):
    monkeypatch.setitem(_db.DATABASES, "rag-work", _env(tmp_path, SUPABASE))
    with pytest.raises(_db.DatabaseChoiceError):
        _db.use_database("rag-work")


def test_loader_needs_confirmation_for_a_real_supabase_run(monkeypatch, capsys):
    import sys

    from scripts import load_product_docs

    monkeypatch.setattr(sys, "argv", ["load_product_docs", "--db", "supabase"])
    called = []
    monkeypatch.setattr(load_product_docs, "use_supabase", lambda: called.append(1))
    assert load_product_docs.main() == 2 and called == []
    assert "--confirm-supabase" in capsys.readouterr().out
