"""Rubric labels for train / validation pairs on PostgreSQL: cards from the database, held-out
creators excluded, test refused, idempotent writes, removable label set.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from app.models import BrandProfile, Campaign, CreatorProfile, User
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from app.models.enums import Platform
from app.models.pair_label import PairLabel
from app.models.rate_card_item import RateCardItem
from app.models.social_account import SocialAccount
from app.models.social_metric_snapshot import SocialMetricSnapshot
from scripts import label_pairs_rubric as cli
from tests.integration import test_content_intelligence_cli_pg as base

engine = base.engine
db = base.db
count = base.count


def _deps(db, answer=None):
    @contextmanager
    def session(isolation_level=None):
        yield db

    return cli.Deps(
        session=session,
        input=answer or (lambda prompt: prompt.split("'")[1]),
        isatty=lambda: True,
        out=lambda text: None,
    )


def _user(db):
    u = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(u)
    db.flush()
    return u


def _campaign(db, split, **req):
    brand = BrandProfile(
        id=uuid4(),
        user_id=_user(db).id,
        brand_name=f"B {uuid4().hex[:8]}",
        vertical="food",
        ml_split=split,
        ml_split_assigned_at=datetime.now(UTC),
    )
    db.add(brand)
    db.flush()
    camp = Campaign(
        id=uuid4(),
        brand_profile_id=brand.id,
        title="Millet launch",
        target_audience={"gender": "all"},
        creator_categories=["food"],
    )
    db.add(camp)
    db.flush()
    db.add(
        CampaignRequirement(
            campaign_id=camp.id,
            platforms=["INSTAGRAM"],
            content_types=["REEL"],
            languages=["en"],
            geographies=["IN"],
            min_followers=10_000,
            max_rate_inr=Decimal(10_000),
            collaboration_model="PAID",
            **req,
        )
    )
    db.flush()
    return camp


def _creator(db, followers, rate, cats=("food",)):
    p = CreatorProfile(
        id=uuid4(),
        user_id=_user(db).id,
        display_name="C",
        categories=list(cats),
        languages=["en"],
        country_code="IN",
        city="Mumbai",
        is_discoverable=True,
    )
    db.add(p)
    db.flush()
    acc = SocialAccount(
        id=uuid4(),
        profile_id=p.id,
        profile_kind="CREATOR",
        platform=Platform.INSTAGRAM,
        handle=f"h{uuid4().hex[:6]}",
        external_account_id=uuid4().hex,
        data_provenance="CREATOR_PROVIDED",
    )
    db.add(acc)
    db.flush()
    db.add(
        SocialMetricSnapshot(
            social_account_id=acc.id,
            followers=followers,
            engagement_rate=Decimal("0.031"),
            posts_last_30_days=8,
            data_provenance="CREATOR_PROVIDED",
        )
    )
    db.add(
        RateCardItem(
            creator_id=p.id,
            platform=Platform.INSTAGRAM,
            content_type="REEL",
            rate_amount=Decimal(rate),
            effective_from=date(2026, 1, 1),
        )
    )
    db.add(
        CreatorPreference(
            creator_id=p.id,
            accepted_categories=["Food & Beverages"],
            preferred_models=["PAID"],
            min_rate_inr=Decimal(rate),
        )
    )
    db.flush()
    return p


def test_train_pairs_are_labelled_from_the_database_and_written_once(db, tmp_path):
    train = [_campaign(db, "train") for _ in range(2)]
    _campaign(db, "test")
    creators = [_creator(db, 20_000 + i, 8_000) for i in range(8)]
    held_out = _creator(db, 25_000, 7_000)
    _ = [_creator(db, 20_000, 8_000, cats=("tech",)) for _ in range(3)]
    db.commit()
    held = tmp_path / "test_only.txt"
    held.write_text(f"{held_out.id}\n", encoding="utf-8")
    args = [
        "--split",
        "train",
        "--test-only-creators",
        str(held),
        "--output",
        str(tmp_path / "plan.json"),
    ]

    plan = cli.main(["plan", *args], _deps(db))
    assert (
        plan["campaigns"] == 2 and plan["pairs"] == 16
    )  # 5 fit + 3 far each: short groups carry forward only and plan["written"] == 0
    assert (
        plan["label_source"] == "pairs-v3-rubric-train" and plan["test_only_creators_excluded"] == 1
    )
    assert plan["test_only_creators_found_in_db"] == 1
    assert (tmp_path / "plan.json").exists()
    assert count(db, "pair_labels") == 0

    done = cli.main(["apply", *args], _deps(db))
    assert done["applied"] is True and done["written"] == 16
    assert count(db, "pair_labels", "creator_id = :c", c=held_out.id) == 0
    assert (
        count(db, "pair_labels", "campaign_id NOT IN (:a, :b)", a=train[0].id, b=train[1].id) == 0
    )
    row = db.query(PairLabel).first()
    assert row.rater_id == "rubric-v2-engine" and row.rubric_version == "pair-rubric-v2"
    assert row.rationale.startswith("[") and "brand:" in row.rationale
    good = count(db, "pair_labels", "brand_rating >= 2 AND creator_rating >= 2")
    assert good >= 1  # fit food creators on a food campaign are mutually relevant

    again = cli.main(["apply", *args], _deps(db))
    assert again["written"] == 0  # already labelled pairs are skipped; ids are stable
    assert cli.main(["counts"], _deps(db))["pair_labels_by_source"] == {"pairs-v3-rubric-train": 16}
    assert cli.main(["remove", "--split", "train"], _deps(db))["removed"] == 16
    assert {c.id for c in creators}  # keep the fixtures referenced


def test_test_split_and_missing_held_out_file_are_refused(db):
    _campaign(db, "train")
    _creator(db, 20_000, 8_000)
    db.commit()
    assert "human labels" in cli.main(["plan", "--split", "test"], _deps(db))["refused"]
    report = cli.main(["apply", "--split", "train"], _deps(db))
    assert report["applied"] is False and "--splits-file" in report["refused"]
    assert count(db, "pair_labels") == 0


def test_a_held_out_list_from_another_database_is_refused(db, tmp_path):
    _campaign(db, "train")
    _creator(db, 20_000, 8_000)
    db.commit()
    other = tmp_path / "other_db_test_only.txt"
    other.write_text(f"{uuid4()}\n", encoding="utf-8")
    report = cli.main(["apply", "--split", "train", "--test-only-creators", str(other)], _deps(db))
    assert report["applied"] is False and "wrong file or wrong database" in report["refused"]
    assert count(db, "pair_labels") == 0


def test_held_out_creators_can_come_from_the_freeze_splits_file(db, tmp_path):
    import json

    from app.ml.brand_split import sha256_file

    _campaign(db, "train")
    held_out = _creator(db, 25_000, 7_000)
    _ = [_creator(db, 20_000 + i, 8_000) for i in range(6)]
    db.commit()
    doc = {
        "train": {"brand_ids": [], "campaign_ids": []},
        "validation": {"brand_ids": [], "campaign_ids": []},
        "test": {"brand_ids": [], "campaign_ids": []},
        "creators": {"test_only": [{"id": str(held_out.id), "reason": "held out"}], "pool": []},
    }
    path = tmp_path / "splits_v1.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    args = ["--split", "train", "--splits-file", str(path), "--expected-sha256", sha256_file(path)]
    plan = cli.main(["plan", *args], _deps(db))
    assert plan["test_only_creators_excluded"] == 1 and plan["test_only_creators_found_in_db"] == 1
    done = cli.main(["apply", *args], _deps(db))
    assert done["applied"] is True and done["written"] > 0
    assert count(db, "pair_labels", "creator_id = :c", c=held_out.id) == 0
