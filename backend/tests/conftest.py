import sqlite3
from collections.abc import Generator

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles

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


@event.listens_for(Engine, "connect")
def add_sqlite_functions(dbapi_connection, _record) -> None:
    if isinstance(dbapi_connection, sqlite3.Connection):
        # The generated search_tsv column calls to_tsvector('simple', text).
        dbapi_connection.create_function(
            "to_tsvector", 2, lambda _config, text: text, deterministic=True
        )
