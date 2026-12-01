"""DB_POOL_* / DB_PREPARED_STATEMENTS: the API engine's pool options (no database needed)."""

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine

from app.core.config import Settings
from app.database.engine_options import engine_options, prepared_statements_enabled

SESSION_URL = "postgresql+psycopg://u:p@pooler.example.com:5432/postgres"
TRANSACTION_URL = "postgresql+psycopg://u:p@pooler.example.com:6543/postgres"


def make(url: str = SESSION_URL, **values) -> Settings:
    return Settings(_env_file=None, database_url=url, **values)


def test_defaults_keep_the_old_behaviour():
    options = engine_options(make())
    assert options == {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 10,
                       "pool_timeout": 30}


def test_pool_settings_are_passed_through():
    options = engine_options(make(db_pool_size=3, db_max_overflow=2, db_pool_timeout_seconds=7.5))
    assert (options["pool_size"], options["max_overflow"], options["pool_timeout"]) == (3, 2, 7.5)


@pytest.mark.parametrize(("url", "mode", "enabled"), [
    (SESSION_URL, "auto", True),
    (TRANSACTION_URL, "auto", False),
    ("postgresql+psycopg://u:p@localhost/db", "auto", True),  # no port: Postgres' own 5432
    (TRANSACTION_URL, "on", True),
    (SESSION_URL, "off", False),
])
def test_prepared_statements(url, mode, enabled):
    settings = make(url, db_prepared_statements=mode)
    assert prepared_statements_enabled(settings) is enabled
    options = engine_options(settings)
    if enabled:
        assert "connect_args" not in options
    else:
        assert options["connect_args"] == {"prepare_threshold": None}


def test_a_postgres_url_with_port_6543_is_recognised_after_normalising():
    # DATABASE_URL may be given as postgres://; the settings switch it to the psycopg driver.
    settings = make("postgres://u:p@pooler.example.com:6543/postgres")
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert prepared_statements_enabled(settings) is False


@pytest.mark.parametrize("values", [
    {"db_pool_size": 0}, {"db_max_overflow": -1}, {"db_pool_timeout_seconds": 0},
    {"db_prepared_statements": "maybe"},
])
def test_invalid_values_are_refused(values):
    with pytest.raises(ValidationError):
        make(**values)


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///./local.db"])
def test_sqlite_keeps_the_old_call(url):
    # SQLite's pools refuse max_overflow / pool_timeout (the FastAPI start-up check uses SQLite).
    options = engine_options(make(url, db_pool_size=2, db_prepared_statements="off"))
    assert options == {"pool_pre_ping": True}
    create_engine(url, **options).dispose()


def test_options_build_an_engine_without_connecting():
    engine = create_engine(TRANSACTION_URL, **engine_options(make(TRANSACTION_URL,
                                                                  db_pool_size=2)))
    try:
        assert engine.pool.size() == 2
        assert engine.pool._max_overflow == 10
    finally:
        engine.dispose()
