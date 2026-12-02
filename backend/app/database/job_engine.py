"""Database connections for the scheduled jobs and scripts (worker, shadow, nightly, ops).

A job needs one connection, not the API's pool. ``job_engine_options`` is ``engine_options``
with a pool of 1 (+1 overflow) unless DB_POOL_SIZE / DB_MAX_OVERFLOW are set explicitly, and
with the client's name in ``application_name``. ``retry_connection_errors`` re-runs a job step
when the pooler is full or unreachable (EMAXCONNSESSION, "could not connect"), never for any
other error. Jobs stay on the session pooler (port 5432): they take session advisory locks.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.engine_options import engine_options

JOB_POOL_SIZE = 1
JOB_MAX_OVERFLOW = 1
CONNECTION_RETRIES = 3
CONNECTION_RETRY_WAIT_SECONDS = 20.0

# Keep in step with CONNECTION_ERROR_RE in scripts/shadow_job.sh.
CONNECTION_ERROR_PATTERN = re.compile(
    r"EMAXCONNSESSION|max clients reached|too many clients|could not connect|"
    r"connection refused|connection timeout expired|server closed the connection unexpectedly|"
    r"terminating connection|timeout expired",
    re.IGNORECASE,
)

def job_engine_options(settings: Settings, application_name: str,
                       isolation_level: str | None = None) -> dict[str, Any]:
    """``engine_options`` for a job: pool 1 + overflow 1 (an explicit DB_POOL_SIZE /
    DB_MAX_OVERFLOW wins) and ``application_name``."""
    options = engine_options(settings, application_name=application_name)
    if "pool_size" in options:  # a Postgres URL; SQLite keeps its own pool
        if "db_pool_size" not in settings.model_fields_set:
            options["pool_size"] = JOB_POOL_SIZE
        if "db_max_overflow" not in settings.model_fields_set:
            options["max_overflow"] = JOB_MAX_OVERFLOW
    if isolation_level:
        options["isolation_level"] = isolation_level
    options["hide_parameters"] = True
    return options


@contextmanager
def job_connection_session(application_name: str,
                           isolation_level: str | None = None) -> Iterator[Session]:
    """One session bound to one connection, so a session-level advisory lock stays with it.
    Same contract as scripts.content_intelligence.connection_session, with the job's pool
    limits and application_name."""
    from app.core.config import get_settings

    settings = get_settings()
    engine = create_engine(settings.database_url,
                           **job_engine_options(settings, application_name, isolation_level))
    try:
        with engine.connect() as connection, Session(bind=connection) as session:
            yield session
    finally:
        engine.dispose()


def is_connection_error(error: BaseException) -> bool:
    """True for a full pooler or an unreachable server; False for everything else (a logic
    error, a bad query, a constraint): those must fail at once."""
    from sqlalchemy.exc import OperationalError

    if not isinstance(error, OperationalError):
        return False
    return bool(CONNECTION_ERROR_PATTERN.search(str(error.orig if error.orig else error)))


def retry_connection_errors[T](
    step: Callable[[], T], *, retries: int = CONNECTION_RETRIES,
    wait_seconds: float = CONNECTION_RETRY_WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] | None = None,
) -> T:
    """Run ``step``; on a connection error wait and run it again, at most ``retries`` more
    times, then raise the last error. Any other error is raised at once."""
    attempt = 0
    while True:
        try:
            return step()
        except Exception as error:
            if not is_connection_error(error) or attempt >= retries:
                raise
            attempt += 1
            if log:
                log(f"database busy or unreachable (retry {attempt}/{retries}); "
                    f"waiting {wait_seconds:g} s")
            sleep(wait_seconds)
