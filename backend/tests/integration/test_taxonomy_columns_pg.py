"""Taxonomy ids against the real column types and checks (0018_matching_inputs) on PostgreSQL.

The longest taxonomy id is 62 characters. brand_profiles.vertical is VARCHAR(32) with
ck_brand_vertical (legacy values and category ids only); campaign_requirements.category is
VARCHAR(64); the list columns are JSON / JSONB.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from app.core.taxonomy import normalise
from app.models.brand_profile import BrandProfile
from app.models.campaign import Campaign
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_profile import CreatorProfile
from app.schemas.brand import BrandProfileFields
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration.test_rubric_labelling_pg import _campaign, _creator

engine = base.engine
db = base.db

LONGEST = max(normalise.category_ids() + normalise.subcategory_ids(), key=len)
LONGEST_CATEGORY = max(normalise.category_ids(), key=len)


def _columns(db):
    rows = db.execute(sa.text(
        "select table_name, column_name, data_type, character_maximum_length "
        "from information_schema.columns where table_schema = current_schema() and "
        "(table_name, column_name) in (('brand_profiles', 'vertical'), "
        "('campaign_requirements', 'category'), ('campaign_requirements', 'preferred_categories'), "
        "('campaigns', 'creator_categories'), ('creator_profiles', 'categories'))"
    )).all()
    return {(t, c): (kind, size) for t, c, kind, size in rows}


def test_the_columns_are_what_the_taxonomy_code_assumes(db):
    assert (len(LONGEST), len(LONGEST_CATEGORY)) == (62, 27)
    assert _columns(db) == {
        ("brand_profiles", "vertical"): ("character varying", 32),
        ("campaign_requirements", "category"): ("character varying", 64),
        ("campaign_requirements", "preferred_categories"): ("jsonb", None),
        ("campaigns", "creator_categories"): ("json", None),
        ("creator_profiles", "categories"): ("jsonb", None),
    }
    assert BrandProfile.__table__.c.vertical.type.length == 32
    assert CampaignRequirement.__table__.c.category.type.length == 64


def test_the_longest_id_is_stored_where_allowed(db):
    camp = _campaign(db, "train", category=LONGEST, preferred_categories=[LONGEST])
    camp.creator_categories = [LONGEST]
    creator = _creator(db, 20_000, 8_000, cats=(LONGEST,))
    db.flush()
    db.expire_all()
    req = db.scalars(sa.select(CampaignRequirement).filter_by(campaign_id=camp.id)).one()
    assert req.category == LONGEST and req.preferred_categories == [LONGEST]
    assert db.get(Campaign, camp.id).creator_categories == [LONGEST]
    assert db.get(CreatorProfile, creator.id).categories == [LONGEST]


def test_every_category_id_fits_the_brand_vertical(db):
    camp = _campaign(db, "train")
    brand = db.get(BrandProfile, camp.brand_profile_id)
    for category in normalise.category_ids():
        brand.vertical = category
        db.flush()
    assert brand.vertical in normalise.category_ids()


@pytest.mark.parametrize("value", [LONGEST, "health_and_wellness__yoga", "groceries"])
def test_the_brand_vertical_refuses_a_subcategory_and_an_unknown_value(db, value):
    camp = _campaign(db, "train")
    brand = db.get(BrandProfile, camp.brand_profile_id)
    with pytest.raises(DBAPIError), db.begin_nested():  # too long, or ck_brand_vertical
        brand.vertical = value
        db.flush()


def test_the_api_schema_stores_the_parent_category_for_a_subcategory(db):
    camp = _campaign(db, "train")
    brand = db.get(BrandProfile, camp.brand_profile_id)
    brand.vertical = BrandProfileFields(vertical=LONGEST).vertical
    db.flush()
    assert brand.vertical == normalise.normalise_category(LONGEST).category_id == LONGEST_CATEGORY


def test_campaign_category_refuses_more_than_64_characters(db):
    camp = _campaign(db, "train")
    req = db.scalars(sa.select(CampaignRequirement).filter_by(campaign_id=camp.id)).one()
    with pytest.raises(DBAPIError), db.begin_nested():
        req.category = LONGEST + "___"  # 65
        db.flush()
