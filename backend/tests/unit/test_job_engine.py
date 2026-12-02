"""Job database connections: pool limits, application_name, and connection-error retries
(no database needed)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.database.engine_options import engine_options
from app.database.job_engine import (
    is_connection_error,
    job_engine_options,
    retry_connection_errors,
)

URL = "postgresql+psycopg://u:p@pooler.example.com:5432/postgres"


def make(url: str = URL, **values) -> Settings:
    return Settings(_env_file=None, database_url=url, **values)


def operational(message: str) -> OperationalError:
    return OperationalError("SELECT 1", {}, Exception(message))


def test_a_job_gets_a_pool_of_one_plus_one_overflow():
    options = job_engine_options(make(), "bb-shadow")
    assert (options["pool_size"], options["max_overflow"]) == (1, 1)
    pool = create_engine(URL, **options).pool
    assert pool.size() == 1 and pool._max_overflow == 1


def test_explicit_pool_settings_win_over_the_job_defaults():
    options = job_engine_options(make(db_pool_size=3, db_max_overflow=0), "bb-worker")
    assert (options["pool_size"], options["max_overflow"]) == (3, 0)


def test_the_api_defaults_are_unchanged():
    options = engine_options(make(), application_name="bb-api")
    assert (options["pool_size"], options["max_overflow"]) == (5, 10)


@pytest.mark.parametrize("name", ["bb-api", "bb-worker", "bb-shadow", "bb-nightly"])
def test_application_name_is_set_through_connect_args(name):
    assert job_engine_options(make(), name)["connect_args"]["application_name"] == name


def test_the_setting_overrides_the_callers_default():
    options = job_engine_options(make(db_application_name="bb-nightly"), "bb-shadow")
    assert options["connect_args"]["application_name"] == "bb-nightly"


def test_application_name_keeps_the_prepared_statement_option():
    options = engine_options(make("postgresql+psycopg://u:p@h:6543/db"), application_name="bb-api")
    assert options["connect_args"] == {"prepare_threshold": None, "application_name": "bb-api"}


def test_sqlite_gets_no_pool_or_connect_args():
    options = job_engine_options(make("sqlite://"), "bb-shadow")
    assert "pool_size" not in options and "connect_args" not in options


@pytest.mark.parametrize("message", [
    "EMAXCONNSESSION max clients reached in session mode",
    "connection failed: could not connect to server",
    "FATAL: sorry, too many clients already",
])
def test_connection_errors_are_recognised(message):
    assert is_connection_error(operational(message))


@pytest.mark.parametrize("error", [
    operational('relation "x" does not exist'), ValueError("EMAXCONNSESSION"), KeyError("k"),
])
def test_other_errors_are_not_connection_errors(error):
    assert not is_connection_error(error)


def flaky(failures: int, error=None):
    calls = []

    def step():
        calls.append(1)
        if len(calls) <= failures:
            raise error or operational("EMAXCONNSESSION max clients reached")
        return "done"
    return step, calls


def test_a_connection_error_is_retried_then_succeeds():
    step, calls = flaky(2)
    waits: list[float] = []
    assert retry_connection_errors(step, sleep=waits.append) == "done"
    assert len(calls) == 3 and waits == [20.0, 20.0]


def test_retries_stop_after_three():
    step, calls = flaky(99)
    with pytest.raises(OperationalError):
        retry_connection_errors(step, sleep=lambda _s: None)
    assert len(calls) == 4  # the first try and three retries


def test_a_logic_error_is_raised_at_once():
    step, calls = flaky(99, error=operational('relation "x" does not exist'))
    with pytest.raises(OperationalError):
        retry_connection_errors(step, sleep=lambda _s: None)
    assert len(calls) == 1
