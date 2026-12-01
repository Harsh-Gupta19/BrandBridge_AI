"""Topic 8 E5: with PERF_OPPORTUNITIES_BATCH the creator's Opportunities feed loads the live
campaigns' requirements and brands in one query each (not one per campaign) and is otherwise
identical; the setting is off by default.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import event

from app.core.config import Settings, settings
from app.models.brand_profile import BrandProfile
from app.repositories.brand_repo import BrandRepository
from app.services import discovery
from app.services.discovery import DiscoveryService
from scripts import discovery as cli
from tests.unit import test_discovery as d
from tests.unit import test_discovery_batch as batch

db = d.db


def feed_and_statements(db, user, *, batched: bool, monkeypatch) -> tuple[dict, list[str]]:
    monkeypatch.setattr(settings, "perf_opportunities_batch", batched)
    discovery.clear_live_cache()
    db.expunge_all()  # every lookup goes to the database, as in a fresh request
    seen: list[str] = []

    def count(_conn, _cur, statement, *_rest):  # noqa: ANN001
        seen.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        feed = DiscoveryService(db).opportunities_for_user(user)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return feed.model_dump(mode="json"), seen


def per_campaign(statements: list[str], table: str) -> int:
    return sum(1 for s in statements if s.lstrip().upper().startswith("SELECT")
               and f"FROM {table}" in s)


def test_the_batched_feed_is_identical_with_fewer_statements(db, monkeypatch):
    campaign, other, fits = batch.two_campaigns(db)
    cli.main(["generate-all", "--apply"], batch.deps(db))
    her = d.as_user(db.get(type(fits[0]), fits[0].id).user_id, d.UserRole.CREATOR)

    plain, slow = feed_and_statements(db, her, batched=False, monkeypatch=monkeypatch)
    fast, quick = feed_and_statements(db, her, batched=True, monkeypatch=monkeypatch)

    assert plain["total"] == 2 and plain["recommended"]  # both live campaigns, with cards
    assert fast == plain
    # 2 live campaigns: per table, 2 look-ups became 1 (the rest of the feed reads the same)
    for table in ("campaign_requirements", "brand_profiles"):
        assert per_campaign(slow, table) - per_campaign(quick, table) == 1
    assert len(quick) == len(slow) - 2


def test_get_many_returns_each_brand_once_and_skips_unknown_ids(db):
    campaign, other, fits = batch.two_campaigns(db)
    ids = [campaign.brand_profile_id, other.brand_profile_id]
    repo = BrandRepository(db)
    found = repo.get_many(ids + ids + [uuid4()])
    assert set(found) == set(ids)
    assert all(isinstance(b, BrandProfile) and b.id == i for i, b in found.items())
    assert repo.get_many([]) == {}


@pytest.mark.parametrize("field", ["perf_opportunities_batch"])
def test_the_setting_is_off_by_default(field):
    assert Settings.model_fields[field].default is False
