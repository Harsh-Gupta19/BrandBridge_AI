"""0018_matching_inputs on PostgreSQL: constraints, defaults and the guarded downgrade.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.exc import DBAPIError

from app.models import BrandProfile, Campaign, User
from app.models.campaign_requirement import CampaignRequirement
from app.models.creator_content_cluster import CreatorContentCluster
from app.models.eligibility_exclusion import EligibilityExclusion
from app.models.match_evidence import MatchEvidence
from app.models.match_score import MatchScore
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


def _brand(db, name="Aurum Foods", vertical=None):
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.test", hashed_password="x")
    db.add(user)
    db.flush()
    brand = BrandProfile(
        id=uuid4(), user_id=user.id, brand_name=f"{name} {uuid4().hex[:6]}", vertical=vertical
    )
    db.add(brand)
    db.flush()
    return brand


def _campaign(db, brand):
    campaign = Campaign(id=uuid4(), brand_profile_id=brand.id, title="Millet launch")
    db.add(campaign)
    db.flush()
    return campaign


def _fails(db, sql, match, **params):
    with pytest.raises(DBAPIError, match=match), db.begin_nested():
        db.execute(sa.text(sql), params)


def test_columns_defaults_and_constraints(db):
    brand = _brand(db)
    campaign = _campaign(db, brand)
    req = CampaignRequirement(campaign_id=campaign.id)
    db.add(req)
    db.flush()
    db.refresh(req)
    # Defaults: no terms, stretch on.
    assert req.collaboration_model is None and req.deliverables == [] and req.strict_budget is False

    req.collaboration_model = "PAID"
    req.deliverables = [
        {"content_type": "INSTAGRAM_REEL", "count": 1},
        {"content_type": "INSTAGRAM_STORY", "count": 2},
    ]
    req.strict_budget = True
    db.flush()
    assert count(db, "campaign_requirements", "deliverables @> '[{\"count\": 2}]'") == 1

    _fails(
        db,
        "UPDATE campaign_requirements SET collaboration_model = 'paid' WHERE campaign_id = :c",
        "ck_req_collaboration_model",
        c=campaign.id,
    )
    _fails(
        db,
        "UPDATE campaign_requirements SET deliverables = '{}'::jsonb WHERE campaign_id = :c",
        "ck_req_deliverables_array",
        c=campaign.id,
    )

    # Brand split: same rules as the creator split of 0016.
    _fails(
        db,
        "UPDATE brand_profiles SET ml_split = 'holdout', ml_split_assigned_at = now() "
        "WHERE id = :b",
        "ck_brand_ml_split",
        b=brand.id,
    )
    _fails(
        db,
        "UPDATE brand_profiles SET ml_split = 'train' WHERE id = :b",
        "ck_brand_ml_split_assigned",
        b=brand.id,
    )
    brand.ml_split, brand.ml_split_assigned_at = "validation", datetime.now(UTC)
    db.flush()

    # Vertical: the 12 legacy values and the taxonomy category ids are both valid.
    brand.vertical = "kids"
    db.flush()
    brand.vertical = "kids_and_parenting"
    db.flush()
    _fails(
        db,
        "UPDATE brand_profiles SET vertical = 'parenting' WHERE id = :b",
        "ck_brand_vertical",
        b=brand.id,
    )

    # FAIL vs REVIEW on exclusions; NULL stays allowed for rows written before 0018.
    creator = creator_with_posts(db, ["post"], f"h{uuid4().hex[:6]}")
    for outcome in ("FAIL", "REVIEW", None):
        db.add(
            EligibilityExclusion(
                campaign_id=campaign.id,
                creator_id=creator.id,
                rule_code="BUDGET",
                rule_version="eligibility-v4",
                outcome=outcome,
            )
        )
    db.flush()
    _fails(
        db,
        "UPDATE eligibility_exclusions SET outcome = 'PASS' WHERE campaign_id = :c",
        "ck_excl_outcome",
        c=campaign.id,
    )
    assert (
        count(
            db,
            "pg_indexes",
            "indexname = 'ix_excl_campaign_outcome' AND schemaname = current_schema()",
        )
        == 1
    )

    # Evidence points at its source row; clusters carry engagement.
    score = MatchScore(
        campaign_id=campaign.id,
        creator_id=creator.id,
        direction="BRAND_TO_CREATOR",
        eligibility_status="REVIEW_REQUIRED",
        feature_version="feat-v2",
        model_version="scoring-v1",
        scoring_profile="LAUNCH",
        components={"versions": {"run_id": str(uuid4())}},
    )
    db.add(score)
    db.flush()
    rate_id = uuid4()
    db.add(
        MatchEvidence(
            match_score_id=score.id,
            kind="PRICE",
            label="Reel rate",
            source_table="rate_card_items",
            source_id=rate_id,
        )
    )
    db.add(
        CreatorContentCluster(
            creator_id=creator.id,
            label="food_and_cooking",
            share=0.6,
            embedding=[0.0] * 384,
            label_source="LEGACY",
            engagement={"posts_with_counts": 12, "median_er": 0.041, "lift": 1.3},
        )
    )
    db.flush()
    assert count(db, "match_evidence", "source_id = :r", r=rate_id) == 1
    assert count(db, "creator_content_clusters", "(engagement->>'lift')::numeric = 1.3") == 1

    # No campaign_terms table (match_runs arrived later, in 0020_match_storage_slim).
    for table in ("campaign_terms",):
        assert (
            count(
                db,
                "information_schema.tables",
                "table_name = :t AND table_schema = current_schema()",
                t=table,
            )
            == 0
        )


def test_downgrade_is_refused_while_0018_data_exists_then_round_trips(db):
    brand = _brand(db, vertical="food_and_cooking")
    campaign = _campaign(db, brand)
    db.add(CampaignRequirement(campaign_id=campaign.id, collaboration_model="BARTER"))
    db.commit()

    with pytest.raises(DBAPIError, match="taxonomy vertical ids"), db.begin_nested():
        downgrade_in_transaction(_cfg(db), "0017_rag_documents")
    brand.vertical = "food"
    db.commit()
    with pytest.raises(DBAPIError, match="0018 terms"), db.begin_nested():
        downgrade_in_transaction(_cfg(db), "0017_rag_documents")
    db.execute(sa.text("UPDATE campaign_requirements SET collaboration_model = NULL"))
    brand.ml_split, brand.ml_split_assigned_at = "train", datetime.now(UTC)
    db.commit()
    with pytest.raises(DBAPIError, match="export it"), db.begin_nested():
        downgrade_in_transaction(_cfg(db), "0017_rag_documents")
    db.execute(sa.text("UPDATE brand_profiles SET ml_split = NULL, ml_split_assigned_at = NULL"))
    brand_id = brand.id
    db.commit()
    db.expunge_all()  # the ORM model has the 0018 columns; use plain SQL below 0017

    downgrade_in_transaction(_cfg(db), "0017_rag_documents")
    for table, column in (
        ("brand_profiles", "ml_split"),
        ("campaign_requirements", "deliverables"),
        ("eligibility_exclusions", "outcome"),
        ("match_evidence", "source_id"),
        ("creator_content_clusters", "engagement"),
        ("pair_labels", "ml_split"),
    ):
        assert (
            count(
                db,
                "information_schema.columns",
                "table_name = :t AND column_name = :c AND table_schema = current_schema()",
                t=table,
                c=column,
            )
            == 0
        )
    # The 0013 vertical check is back: a taxonomy id is refused again.
    _fails(
        db,
        "UPDATE brand_profiles SET vertical = 'food_and_cooking' WHERE id = :b",
        "ck_brand_vertical",
        b=brand_id,
    )
    upgrade_in_transaction(_cfg(db))
    assert (
        count(db, "campaign_requirements", "deliverables = '[]'::jsonb AND NOT strict_budget") == 1
    )
