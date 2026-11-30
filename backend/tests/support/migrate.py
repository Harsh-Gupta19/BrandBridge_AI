"""Run migrations (up to head, or down) inside a test's own transaction (PostgreSQL integration tests).

The integration fixtures migrate a throwaway schema inside one transaction and roll it back. A
migration that must run outside a transaction (0022_content_account_index builds its index
CONCURRENTLY inside ``autocommit_block()``) can't: Alembic asserts, and Postgres refuses CREATE
INDEX CONCURRENTLY in a transaction block. Here the block runs in place and CONCURRENTLY is
dropped from the statement, so the same index is built, in the test schema only. Nothing outside
the test changes; real upgrades (Supabase, ``alembic upgrade head``) are untouched.
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest import mock

from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from alembic import command

_execute = Operations.execute


def _execute_without_concurrently(self, sqltext, *args, **kwargs):
    if isinstance(sqltext, str):
        sqltext = sqltext.replace(" CONCURRENTLY", "")
    return _execute(self, sqltext, *args, **kwargs)


@contextmanager
def _in_place(_self):
    yield


def _in_transaction(run, cfg: Config, revision: str) -> None:
    with (mock.patch.object(MigrationContext, "autocommit_block", _in_place),
          mock.patch.object(Operations, "execute", _execute_without_concurrently)):
        run(cfg, revision)


def upgrade_in_transaction(cfg: Config, revision: str = "head") -> None:
    _in_transaction(command.upgrade, cfg, revision)


def downgrade_in_transaction(cfg: Config, revision: str) -> None:
    _in_transaction(command.downgrade, cfg, revision)
