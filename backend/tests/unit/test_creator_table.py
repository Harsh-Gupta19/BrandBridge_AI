"""T5_RULES_VEC: the array path decides R1, R2, R3, R7, R8, R10 and R13 exactly as the per-pair
rules do (every RuleOutcome equal: outcome, reason, snapshot, confidence, evidence), and the
status of every pair is the same; the creator table pickles."""

from __future__ import annotations

import itertools
import pickle
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import numpy as np

from app.services import creator_table
from app.services import eligibility_v4 as v4
from app.services.eligibility_v4 import Account, Block, CreatorFacts, Deal, Rate
from tests.unit import test_eligibility_v4 as fx

CONFIG = fx.CONFIG
START = date(2026, 12, 1)


def cached(k: CreatorFacts) -> v4.CachedCreator:
    return v4.CachedCreator(
        creator_id=k.creator_id, country_code=k.country_code, city=k.city,
        languages=tuple(k.languages), travel_willingness=k.travel_willingness,
        rates=tuple(k.rates), bundles=tuple(k.bundles), accounts=tuple(k.accounts),
        preferred_models=tuple(k.preferred_models),
        excluded_categories=tuple(k.excluded_categories),
        excluded_brand_ids=tuple(k.excluded_brand_ids),
        content_restrictions=tuple(k.content_restrictions), min_rate_inr=k.min_rate_inr,
        max_campaigns_month=k.max_campaigns_month, is_paused=k.is_paused,
        availability=tuple(k.availability), negotiations=tuple(k.negotiations),
        categories=tuple(k.categories), accepted_categories=tuple(k.accepted_categories),
        summary_json=None)


def creators() -> list[CreatorFacts]:
    places = [("IN", "Pune"), ("IN", "Mumbai"), ("IN", "Nagpur"), ("US", "Austin"), (None, None),
              ("IN", "Pune, Maharashtra"), ("", "Somewhere"), ("IN", None)]
    rates = [
        [Rate("INSTAGRAM", "REEL", Decimal(8000), id=uuid4()),
         Rate("INSTAGRAM", "STORY", Decimal(2000), id=uuid4())],
        [Rate("YOUTUBE", "LONG_FORM_VIDEO", Decimal(30000), id=uuid4())],
        [],
        [Rate("INSTAGRAM", "REEL", Decimal(9000), id=uuid4()),
         Rate("INSTAGRAM", "REEL", Decimal(7000), id=uuid4())],
    ]
    accounts = [
        [Account("INSTAGRAM", 30_000, True, uuid4(), uuid4())],
        [Account("INSTAGRAM", 12_000, False, uuid4(), uuid4()),
         Account("YOUTUBE", 12_000, True, uuid4(), uuid4())],
        [],
        [Account("INSTAGRAM", None, False, uuid4(), None),
         Account("INSTAGRAM", 5_000, False, uuid4(), uuid4())],
    ]
    blocks = [
        [],
        [Block(START, START + timedelta(days=30), "AWAY", uuid4())],
        [Block(START, START + timedelta(days=10), "BUSY", uuid4()),
         Block(START + timedelta(days=5), START + timedelta(days=20), "AWAY", uuid4()),
         Block(START + timedelta(days=21), START + timedelta(days=22), "AVAILABLE", uuid4())],
        [Block(START - timedelta(days=40), START - timedelta(days=10), "AWAY", uuid4()),
         Block(START + timedelta(days=12), START + timedelta(days=13), "UNAVAILABLE", uuid4())],
    ]
    models = [["PAID"], [], ["BARTER", "paid"], ["AFFILIATE"]]
    deals = [[], [Deal(uuid4(), "ACTIVE", START, START + timedelta(days=5))],
             [Deal(uuid4(), "ACTIVE", None, None), Deal(uuid4(), "COMPLETED", START, START)]]
    out = []
    for place, r, a, b, m, d, limit, travel in itertools.islice(
            itertools.product(places, rates, accounts, blocks, models, deals, (None, 1, 3),
                              (False, True)), 0, None, 37):
        out.append(fx.creator(country_code=place[0], city=place[1], rates=list(r),
                              accounts=list(a), availability=list(b), preferred_models=list(m),
                              deals=list(d), max_campaigns_month=limit, travel_willingness=travel))
        if len(out) >= 160:
            break
    return out


def campaigns() -> list[v4.CampaignFacts]:
    window = {"starts_on": START, "ends_on": START + timedelta(days=30)}
    return [
        fx.campaign(),
        fx.campaign(geographies=["IN-MH"], platforms=["INSTAGRAM"], content_types=["REEL"],
                    min_followers=20_000, collaboration_model="PAID", **window),
        fx.campaign(geographies=["Pune"], physical_attendance=True, attendance_city="Pune",
                    platforms=["YOUTUBE"], deliverables=[("YOUTUBE_LONG_FORM_VIDEO", 1)],
                    min_followers=10_000, collaboration_model="BARTER", **window),
        fx.campaign(geographies=["US", "India"], platforms=["INSTAGRAM", "YOUTUBE"],
                    deliverables=[("INSTAGRAM_REEL", 2), ("INSTAGRAM_STORY", 3)],
                    min_followers=50_000, starts_on=START, ends_on=START + timedelta(days=9)),
        fx.campaign(geographies=["Mumbai", "Pune"], mandatory_constraints=["Visit our store"],
                    content_types=["STORY"], starts_on=START, ends_on=START),
        fx.campaign(geographies=["Atlantis"], collaboration_model="AFFILIATE"),
    ]


def test_array_rules_equal_the_per_pair_rules_for_every_pair():
    facts = creators()
    cache = v4.CreatorFactsCache(now_iso="2026-11-28T12:00:00+00:00",
                                 creators=tuple(cached(k) for k in facts))
    table = creator_table.build(cache)
    for campaign in campaigns():
        for key, fn in creator_table.ARRAY_RULES.items():
            cfg = CONFIG.rules[key]
            assert fn(table, facts, campaign, cfg) == [
                rule(v4.PairFacts(k, campaign), cfg) for k in facts
                for code, rule in [(key, dict(v4.RULES)[key])]], key
        expected = v4.evaluate_all(facts, campaign, CONFIG, "sha")
        got = creator_table.evaluate_all(table, facts, campaign, CONFIG, "sha")
        assert got.pairs == expected.pairs
        assert got.status_counts() == expected.status_counts()


def test_other_creators_or_order_use_the_per_pair_path_and_the_table_pickles():
    facts = creators()[:20]
    cache = v4.CreatorFactsCache(now_iso="2026-11-28T12:00:00+00:00",
                                 creators=tuple(cached(k) for k in facts))
    table = creator_table.build(cache)
    campaign = campaigns()[1]
    reordered = list(reversed(facts))
    assert creator_table.evaluate_all(table, reordered, campaign, CONFIG, "s").pairs == \
        v4.evaluate_all(reordered, campaign, CONFIG, "s").pairs
    copy = pickle.loads(pickle.dumps(table))
    assert copy.ids == table.ids and np.array_equal(copy.has_key, table.has_key)
    assert np.array_equal(copy.block_offsets, table.block_offsets)
