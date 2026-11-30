"""pair_labels.ml_split (0018) on PostgreSQL: existing labels marked test, guarded, reversible.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.pair_label import PairLabel
from scripts import pair_label_splits as cli
from tests.integration import test_brand_splits_pg as bs
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.migrate import downgrade_in_transaction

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

    return cli.Deps(
        session=session,
        input=lambda prompt: prompt.split("'")[1],
        isatty=lambda: True,
        out=lambda text: None,
    )


def _label(db, campaign, creator, source):
    db.add(
        PairLabel(
            id=uuid4(),
            campaign_id=campaign.id,
            creator_id=creator.id,
            rater_id=f"r-{uuid4().hex[:6]}",
            brand_rating=2,
            creator_rating=1,
            label_source=source,
            rubric_version="pair-rubric-v1",
        )
    )


def _split(db, brand, split):
    brand.ml_split, brand.ml_split_assigned_at = split, datetime.now(UTC)


def test_existing_labels_are_marked_test_once_and_guard_the_downgrade(db):
    test_brand, (tc, _) = bs._brand_with_campaigns(db)
    train_brand, (rc, _) = bs._brand_with_campaigns(db)
    _split(db, test_brand, "test")
    _split(db, train_brand, "train")
    creator = creator_with_posts(db, ["p"], f"k{uuid4().hex[:6]}")
    for src in ("pairs-v1-human", "pairs-v2-human-adj", "pairs-v2-rubric"):
        _label(db, tc, creator, src)
    _label(db, rc, creator, "pairs-v4-ai-train")
    db.commit()
    deps = _deps(db)

    plan = cli.main(["analyze"], deps)
    assert plan["labels_to_mark"] == {"train": 1, "validation": 0, "test": 3}
    assert plan["blocked"] is False and plan["written"] == 0

    done = cli.main(["apply", "--apply"], deps)
    assert done["applied"] is True and done["written"] == {"train": 1, "validation": 0, "test": 3}
    assert count(db, "pair_labels", "ml_split = 'test'") == 3
    again = cli.main(["apply", "--apply"], deps)
    assert again["applied"] is False and again["already_marked"] == 4

    with pytest.raises(DBAPIError, match="ck_pair_label_ml_split"), db.begin_nested():
        db.execute(text("UPDATE pair_labels SET ml_split = 'holdout'"))
    with pytest.raises(DBAPIError, match="0018 columns"), db.begin_nested():
        db.execute(text("UPDATE brand_profiles SET ml_split = NULL, ml_split_assigned_at = NULL"))
        downgrade_in_transaction(_cfg(db), "0017_rag_documents")

    assert cli.main(["reset", "--apply"], deps)["cleared"] == 4
    assert count(db, "pair_labels", "ml_split IS NOT NULL") == 0


def test_an_existing_label_on_a_train_campaign_blocks_the_write(db):
    brand, (campaign, _) = bs._brand_with_campaigns(db)
    _split(db, brand, "train")
    _label(db, campaign, creator_with_posts(db, ["p"], f"k{uuid4().hex[:6]}"), "pairs-v1-human")
    db.commit()
    report = cli.main(["apply", "--apply"], _deps(db))
    assert report["applied"] is False and "refused" in report
    assert report["existing_labels_outside_test"] == 1
    assert count(db, "pair_labels", "ml_split IS NOT NULL") == 0
