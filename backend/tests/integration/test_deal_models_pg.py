"""deal_models on PostgreSQL: creators remapped from their posts, campaigns filled where NULL,
re-runs write nothing, a brand's own choice is kept, revert restores exactly.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import json
from contextlib import contextmanager
from decimal import Decimal
from uuid import uuid4

from app.models import BrandProfile, Campaign, User
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_preference import CreatorPreference
from scripts import deal_models as cli
from tests.integration import test_content_intelligence_cli_pg as base

engine = base.engine
db = base.db
count = base.count
creator_with_posts = base.creator_with_posts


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


def _prefs(db, creator, models):
    db.add(CreatorPreference(creator_id=creator.id, preferred_models=models))
    db.commit()


def _campaign(db, brief, budget=None, model=None):
    u = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(u)
    db.flush()
    b = BrandProfile(id=uuid4(), user_id=u.id, brand_name=f"B {uuid4().hex[:6]}")
    db.add(b)
    db.flush()
    c = Campaign(
        id=uuid4(),
        brand_profile_id=b.id,
        title="c",
        raw_brief=brief,
        budget_max=Decimal(budget) if budget else None,
    )
    db.add(c)
    db.flush()
    db.add(CampaignRequirement(campaign_id=c.id, collaboration_model=model))
    db.commit()
    return c


def test_remap_fill_rerun_and_revert(db, tmp_path):
    aff = creator_with_posts(db, ["use my code ANU10"] * 3 + ["hi"] * 7, f"a{uuid4().hex[:6]}")
    gift = creator_with_posts(db, ["#gifted by x", "PR package!", "hello"], f"g{uuid4().hex[:6]}")
    plain = creator_with_posts(db, ["hello"], f"p{uuid4().hex[:6]}")
    _prefs(db, aff, ["PAID", "BARTER_PLUS_FEE"])
    _prefs(db, gift, ["PAID", "BARTER", "BARTER_PLUS_FEE"])
    _prefs(db, plain, ["PAID"])  # untouched
    src = _campaign(db, "We pay a fee", budget=40_000)
    legacy = _campaign(db, "Code GROWTH15 use karna hai", budget=60_000)
    unknown = _campaign(db, "Budget: barter only, no fee.")
    mine = _campaign(db, "We pay", budget=10_000, model="GIFTING")  # a brand's own choice
    sources = tmp_path / "sources.json"
    sources.write_text(
        json.dumps(
            {
                "campaigns": [
                    {"campaign": {"id": str(src.id)}, "_meta": {"compensation_type": "PAID"}},
                    {
                        "campaign": {"id": str(legacy.id)},
                        "_meta": {"compensation_type": "BARTER_PLUS_FEE"},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    args = ["--sources", str(sources)]

    plan = cli.main(["analyze", *args], _deps(db))
    assert plan["creators"]["with_barter_plus_fee"] == 2
    assert plan["creators"]["assigned"] == {"AFFILIATE": 1, "GIFTING": 1}
    assert plan["campaigns"]["to_fill"] == 3 and plan["campaigns"]["already_set_left_alone"] == 1
    assert plan["campaigns"]["by_origin"] == {"source": 1, "remap": 1, "inferred": 1}

    done = cli.main(["apply", *args, "--manifest-dir", str(tmp_path)], _deps(db))
    assert done["applied"] is True and done["written"] == {"creators": 2, "campaigns": 3}
    assert count(db, "creator_preferences", "preferred_models @> '[\"BARTER_PLUS_FEE\"]'") == 0
    assert (
        count(
            db,
            "creator_preferences",
            'creator_id = :c AND preferred_models = \'["PAID", "AFFILIATE"]\'',
            c=aff.id,
        )
        == 1
    )
    assert (
        count(
            db,
            "campaign_requirements",
            "campaign_id = :c AND collaboration_model = 'AFFILIATE'",
            c=legacy.id,
        )
        == 1
    )
    assert (
        count(
            db,
            "campaign_requirements",
            "campaign_id = :c AND collaboration_model = 'BARTER'",
            c=unknown.id,
        )
        == 1
    )
    assert (
        count(
            db,
            "campaign_requirements",
            "campaign_id = :c AND collaboration_model = 'GIFTING'",
            c=mine.id,
        )
        == 1
    )
    shown = cli.main(["show"], _deps(db))
    assert shown["barter_plus_fee_creators"] == 0

    again = cli.main(["apply", *args, "--manifest-dir", str(tmp_path)], _deps(db))
    assert again["applied"] is False  # nothing left to do

    reverted = cli.main(["revert", "--manifest", done["manifest"], "--apply"], _deps(db))
    assert reverted["reverted"] == 5
    assert count(db, "creator_preferences", "preferred_models @> '[\"BARTER_PLUS_FEE\"]'") == 2
    assert count(db, "campaign_requirements", "collaboration_model IS NULL") == 3
