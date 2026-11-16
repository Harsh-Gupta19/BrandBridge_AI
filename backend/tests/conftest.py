import sqlite3
from collections.abc import Generator

from fastapi.testclient import TestClient
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import DefaultClause, event, text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.elements import TextClause

from app.database.base import Base
from app.main import app


def pytest_configure() -> None:
    app.dependency_overrides.clear()


def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


# ---- PostgreSQL features the SQLite unit-test databases need ----------------------------


@compiles(TSVECTOR, "sqlite")
def compile_tsvector_sqlite(_type, _compiler, **_kwargs) -> str:
    # brand_profiles.search_tsv: plain text on SQLite.
    return "TEXT"


@compiles(VECTOR, "sqlite")
def compile_vector_sqlite(_type, _compiler, **_kwargs) -> str:
    # pgvector columns (creator, product and campaign representations): "[0.1,0.2,...]" text.
    return "TEXT"


@event.listens_for(Engine, "connect")
def add_sqlite_functions(dbapi_connection, _record) -> None:
    if isinstance(dbapi_connection, sqlite3.Connection):
        # The generated search_tsv column calls to_tsvector('simple', text).
        dbapi_connection.create_function(
            "to_tsvector", 2, lambda _config, text: text, deterministic=True
        )


@event.listens_for(Base.metadata, "before_create")
def strip_postgres_casts(target, connection, **_kwargs) -> None:
    """Server defaults such as '{}'::json are PostgreSQL syntax; SQLite needs just '{}'."""
    if connection.dialect.name != "sqlite":
        return
    for table in target.sorted_tables:
        for column in table.columns:
            default = column.server_default
            arg = getattr(default, "arg", None)
            if isinstance(arg, TextClause) and "::" in arg.text:
                column.server_default = DefaultClause(text(arg.text.split("::", 1)[0]))
