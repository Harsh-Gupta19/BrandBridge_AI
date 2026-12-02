"""Connection-pool options for the API's database engine (settings DB_POOL_* and
DB_PREPARED_STATEMENTS). Pure: reads the settings and the URL's port, never connects."""

from typing import Any

from sqlalchemy.engine import make_url

from app.core.config import Settings

# Supabase's Supavisor answers in transaction mode on this port (session mode is on 5432).
TRANSACTION_POOLER_PORT = 6543


def prepared_statements_enabled(settings: Settings) -> bool:
    """False behind a transaction-mode pooler: the next statement may run on another server
    connection, where psycopg's prepared statement does not exist (or exists twice)."""
    if settings.db_prepared_statements == "on":
        return True
    if settings.db_prepared_statements == "off":
        return False
    return make_url(settings.database_url).port != TRANSACTION_POOLER_PORT


def engine_options(settings: Settings) -> dict[str, Any]:
    """Keyword arguments for create_engine(settings.database_url, ...). Only a Postgres URL gets
    the pool options: SQLite (tests, tools) uses a pool that refuses them, so it keeps the call
    made before these settings existed."""
    if make_url(settings.database_url).get_backend_name() != "postgresql":
        return {"pool_pre_ping": True}
    options: dict[str, Any] = {
        "pool_pre_ping": True,
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout_seconds,
    }
    if not prepared_statements_enabled(settings):
        # psycopg 3: never prepare server-side (None = off, the documented PgBouncer setting).
        options["connect_args"] = {"prepare_threshold": None}
    return options
