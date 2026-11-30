"""brand_profiles.ml_split (0018) on PostgreSQL: restored from the freeze's splits_v1.json, frozen,
blocked by a disagreeing campaign, and guarding the downgrade.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import json
from contextlib import contextmanager
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.ml.brand_split import sha256_file
from app.models import BrandProfile, Campaign, User
from app.models.pair_label import PairLabel
from scripts import brand_splits as cli
from tests.integration import test_content_intelligence_cli_pg as base
from tests.support.migrate import downgrade_in_transaction, upgrade_in_transaction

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


def _brand_with_campaigns(db, n_campaigns=2):
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(user)
    db.flush()
    brand = BrandProfile(id=uuid4(), user_id=user.id, brand_name=f"B {uuid4().hex[:8]}")
    db.add(brand)
    db.flush()
    campaigns = [
        Campaign(id=uuid4(), brand_profile_id=brand.id, title="c") for _ in range(n_campaigns)
    ]
    db.add_all(campaigns)
    db.flush()
    return brand, campaigns


def _splits_file(tmp_path, groups, test_only=(), pool=()):
    doc = {
        "seed": 1,
        "rules_version": "test",
        "creators": {
            "test_only": [{"id": str(c), "reason": "held out"} for c in test_only],
            "pool": [str(c) for c in pool],
        },
    }
    for split, items in groups.items():
        doc[split] = {
            "brand_ids": [str(b.id) for b, _ in items],
            "campaign_ids": [str(c.id) for _, cs in items for c in cs],
        }
    path = tmp_path / "splits_v1.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path), sha256_file(path)


def test_freeze_split_is_restored_frozen_and_guards_the_downgrade(db, tmp_path):
    made = [_brand_with_campaigns(db) for _ in range(6)]
    late, _ = _brand_with_campaigns(db, 1)  # created after the freeze
    creator = creator_with_posts(db, ["p"], f"k{uuid4().hex[:6]}")
    held_out = creator_with_posts(db, ["p"], f"h{uuid4().hex[:6]}")
    test_campaign = made[5][1][0]
    db.add(
        PairLabel(
            id=uuid4(),
            campaign_id=test_campaign.id,
            creator_id=creator.id,
            rater_id="n-a",
            brand_rating=2,
            creator_rating=2,
            label_source="pairs-v1-human",
            rubric_version="pair-rubric-v1",
        )
    )
    db.commit()
    path, sha = _splits_file(
        tmp_path,
        {"train": made[:3], "validation": made[3:5], "test": made[5:]},
        test_only=[held_out.id],
        pool=[creator.id],
    )

    deps = _deps(db)
    refused = cli.main(["analyze", "--splits-file", path], deps)
    assert "not the freeze's" in refused["refused"]  # the real freeze hash is required by default

    dry = cli.main(["assign", "--splits-file", path, "--expected-sha256", sha], deps)
    assert dry["applied"] is False and dry["counts"] == {"train": 3, "validation": 2, "test": 1}
    assert dry["db_brands_not_in_freeze_left_null"] == 1 and dry["campaign_mismatch_count"] == 0
    assert dry["creators"]["all_held_out_in_test"] is True
    assert dry["creators"]["counts"]["test"] >= 1
    assert count(db, "brand_profiles", "ml_split IS NOT NULL") == 0

    done = cli.main(
        [
            "assign",
            "--splits-file",
            path,
            "--expected-sha256",
            sha,
            "--apply",
            "--manifest-dir",
            str(tmp_path),
        ],
        deps,
    )
    assert done["applied"] is True and done["written"] == 6 and done["creators_written"] >= 1
    assert count(db, "creator_profiles", "id = :c AND ml_split = 'test'", c=held_out.id) == 1
    assert count(db, "creator_profiles", "id = :c AND ml_split IS NOT NULL", c=creator.id) == 1
    manifest = json.loads(open(done["creator_manifest"], encoding="utf-8").read())
    assert {r["creator_id"] for r in manifest["changes"]} >= {str(held_out.id)}
    undo = cli.main(["restore-creators", "--manifest", done["creator_manifest"], "--apply"], deps)
    assert undo["restored"] == len(manifest["changes"])
    assert count(db, "creator_profiles", "id = :c AND ml_split IS NULL", c=held_out.id) == 1
    assert count(db, "brand_profiles", "id = :b AND ml_split IS NULL", b=late.id) == 1
    assert (
        "frozen"
        in cli.main(["assign", "--splits-file", path, "--expected-sha256", sha, "--apply"], deps)[
            "refused"
        ]
    )
    shown = cli.main(["show"], deps)
    assert shown["counts"] == {"train": 3, "validation": 2, "test": 1}
    assert shown["pair_labels_by_source_and_split"] == {"pairs-v1-human": {"test": 1}}
    assert cli.main(["export", "--split", "test"], deps)["brand_ids"] == [str(made[5][0].id)]
    out = tmp_path / "test_only.txt"
    exported = cli.main(
        ["export-test-only", "--splits-file", path, "--expected-sha256", sha, "--output", str(out)],
        deps,
    )
    assert exported["test_only_creators"] == 1 and out.read_text().strip() == str(held_out.id)

    with pytest.raises(DBAPIError, match="export it"), db.begin_nested():
        downgrade_in_transaction(_cfg(db), "0017_rag_documents")
    assert cli.main(["reset", "--apply"], deps)["cleared"] == 6
    db.expunge_all()
    downgrade_in_transaction(_cfg(db), "0017_rag_documents")
    upgrade_in_transaction(_cfg(db))


def test_a_campaign_moved_to_another_brand_blocks_the_import(db, tmp_path):
    train, test = _brand_with_campaigns(db), _brand_with_campaigns(db)
    db.commit()
    path, sha = _splits_file(tmp_path, {"train": [train], "validation": [], "test": [test]})
    test[1][0].brand_profile_id = train[0].id  # a test campaign now belongs to a train brand
    db.commit()
    report = cli.main(
        ["assign", "--splits-file", path, "--expected-sha256", sha, "--apply"], _deps(db)
    )
    assert report["applied"] is False and report["campaign_mismatch_count"] == 1
    assert "freeze split" in report["refused"]
    assert count(db, "brand_profiles", "ml_split IS NOT NULL") == 0


def test_held_out_in_train_is_moved_to_test_and_non_v2_creators_are_cleared(db, tmp_path):
    train, test = _brand_with_campaigns(db), _brand_with_campaigns(db)
    leaked = creator_with_posts(db, ["p"], f"l{uuid4().hex[:6]}")
    late = creator_with_posts(db, ["p"], f"n{uuid4().hex[:6]}")  # joined after v2
    for c, split in ((leaked, "train"), (late, "validation")):
        db.execute(
            text(
                "UPDATE creator_profiles SET ml_split = :s, ml_split_assigned_at = now() "
                "WHERE id = :c"
            ),
            {"c": c.id, "s": split},
        )
    db.commit()
    path, sha = _splits_file(
        tmp_path, {"train": [train], "validation": [], "test": [test]}, test_only=[leaked.id]
    )
    report = cli.main(
        [
            "assign",
            "--splits-file",
            path,
            "--expected-sha256",
            sha,
            "--apply",
            "--manifest-dir",
            str(tmp_path),
        ],
        _deps(db),
    )
    assert report["applied"] is True
    assert count(db, "creator_profiles", "id = :c AND ml_split = 'test'", c=leaked.id) == 1
    assert count(db, "creator_profiles", "id = :c AND ml_split IS NULL", c=late.id) == 1
