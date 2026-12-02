"""creator_profiles.ml_split (0016) on PostgreSQL: constraints, the CLI and the guarded downgrade.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.exc import DBAPIError

from scripts import creator_splits as cli
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.migrate import downgrade_in_transaction, upgrade_in_transaction

# Same PostgreSQL fixtures as the content-intelligence CLI test (own schema per test, rolled back).
engine = base.engine
db = base.db
BACKEND, count, creator_with_posts = base.BACKEND, base.count, base.creator_with_posts


def _cfg(db):
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes["connection"] = db.connection()
    return cfg


def _deps(db):
    @contextmanager
    def session(isolation_level=None):
        yield db

    return cli.Deps(session=session, input=lambda prompt: prompt.split("'")[1],
                    isatty=lambda: True, out=lambda text: None)


def test_split_constraints_cli_and_downgrade_guard(db):
    creators = [creator_with_posts(db, [f"post {i}"] * 12, f"c{i}") for i in range(20)]
    late = creator_with_posts(db, ["only three"] * 3, "late")

    with pytest.raises(DBAPIError, match="ck_creator_ml_split"), db.begin_nested():
        db.execute(sa.text("UPDATE creator_profiles SET ml_split = 'holdout', "
                           "ml_split_assigned_at = now() WHERE id = :c"), {"c": creators[0].id})
    with pytest.raises(DBAPIError, match="ck_creator_ml_split_assigned"), db.begin_nested():
        db.execute(sa.text("UPDATE creator_profiles SET ml_split = 'train' WHERE id = :c"),
                   {"c": creators[0].id})

    deps = _deps(db)
    done = cli.main(["assign", "--apply"], deps)
    assert done["applied"] is True and done["written"] == 20
    assert done["counts"] == {"train": 14, "validation": 3, "test": 3}
    assert count(db, "creator_profiles", "ml_split IS NULL AND id = :c", c=late.id) == 1
    assert "frozen" in cli.main(["assign", "--apply"], deps)["refused"]

    with pytest.raises(DBAPIError, match="export it"), db.begin_nested():
        downgrade_in_transaction(_cfg(db), "0015_content_intelligence")
    assert cli.main(["reset", "--apply"], deps)["cleared"] == 20
    downgrade_in_transaction(_cfg(db), "0015_content_intelligence")
    assert count(db, "information_schema.columns",
                 "table_name = 'creator_profiles' AND column_name = 'ml_split' "
                 "AND table_schema = current_schema()") == 0
    upgrade_in_transaction(_cfg(db))
